"""Faster game loading for the desktop app.

The direct route at home: a server reached through a tunnel or proxy (Cloudflare, say) sends
every game byte out to the internet and back, even to a PC in the same house. The app asks
here for the server's own addresses on the local network (the ones people have opened it at
directly, e.g. http://192.168.1.20:8686, or RCADE_LAN_URL), checks one answers as this same
server (its instance id), and then fetches games straight from it.

Boot lists: which parts of a game's files the game read while it started, in the order it
read them, reported by the app when a game ends. The next player's app fetches those parts
first, many at once, instead of one by one as the game asks for them (each a round trip to
the server, which is what makes a streamed game load slowly over the internet).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import db
from .auth import require_user
from .config import DATA_DIR

router = APIRouter(prefix="/api")

READMAP_DIR = DATA_DIR / "readmaps"
MAX_CHUNKS = 4096          # 1 MB pieces a file's boot list keeps (4 GB)
_lock = threading.Lock()
_seen: set[str] = set()     # LAN origins noted this run (the settings hold them across runs)


def instance_id() -> str:
    i = db.get_setting("instance_id")
    if not i:
        i = secrets.token_urlsafe(12)
        db.set_setting("instance_id", i)
    return i


def _private_host(host: str) -> bool:
    h = host.rsplit(":", 1)[0].strip("[]") if host.count(":") <= 1 or host.startswith("[") else host
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_private and not ip.is_loopback
    except ValueError:
        # (a name on the local network: nas.local; not bare names, which other containers use)
        return h.endswith(".local") or h.endswith(".lan")


def note_origin(request: Request) -> None:
    """Called for each request (main.py): an address on the local network someone opened
    the server at directly (no proxy in between) is remembered as a direct route."""
    h = request.headers
    if h.get("cf-connecting-ip") or h.get("x-forwarded-for") or h.get("x-forwarded-host"):
        return
    host = h.get("host") or ""
    if not host or not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,80}", host) or not _private_host(host):
        return
    origin = f"{request.url.scheme}://{host}"
    if origin in _seen:
        return
    _seen.add(origin)
    with _lock:
        known = [o for o in db.get_setting("lan_origins", []) if o != origin]
        db.set_setting("lan_origins", [origin] + known[:3])


@router.get("/desktop/lan-id")
def lan_id():
    """What the app checks a local address with: is it this server?"""
    return {"id": instance_id()}


@router.get("/desktop/lan")
def lan(user=Depends(require_user)):
    """This server's addresses on its local network, for the app's direct route."""
    urls = [u.strip().rstrip("/") for u in os.environ.get("RCADE_LAN_URL", "").split(",") if u.strip()]
    urls += [o for o in db.get_setting("lan_origins", []) if o not in urls]
    return {"id": instance_id(), "urls": urls[:4]}


_KEY = re.compile(r"[A-Za-z0-9._~%/\-\[\]() ,+!']{1,300}")


def _readmap_path(gid: int):
    return READMAP_DIR / f"{gid}.json"


def _load(gid: int) -> dict:
    try:
        return json.loads(_readmap_path(gid).read_text())
    except (OSError, ValueError):
        return {}


@router.get("/games/{gid}/readmap")
def get_readmap(gid: int, user=Depends(require_user)):
    """The game's boot list: for each of its files, the 1 MB pieces read while it started."""
    return {"files": _load(gid)}


class ReadMap(BaseModel):
    file: str
    chunks: list[int]


@router.post("/games/{gid}/readmap")
def post_readmap(gid: int, body: ReadMap, user=Depends(require_user)):
    """The app's report when a game ends: what it read while starting, in order. Merged
    into the list there (new pieces after the known ones), so different starts add up."""
    if not db.q1("SELECT 1 FROM games WHERE id=?", (gid,)):
        raise HTTPException(404, "No such game")
    if not _KEY.fullmatch(body.file):
        raise HTTPException(400, "Bad file name")
    new = [c for c in body.chunks[:MAX_CHUNKS] if isinstance(c, int) and 0 <= c < (1 << 24)]
    with _lock:
        m = _load(gid)
        have = m.get(body.file, [])
        seen = set(have)
        for c in new:
            if c not in seen:
                have.append(c)
                seen.add(c)
        m[body.file] = have[:MAX_CHUNKS]
        if len(m) > 64:   # (a folder game's few big files; never thousands)
            return {"ok": False}
        READMAP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _readmap_path(gid).with_suffix(".tmp")
        tmp.write_text(json.dumps(m, separators=(",", ":")))
        tmp.replace(_readmap_path(gid))
    return {"ok": True, "chunks": len(m[body.file])}
