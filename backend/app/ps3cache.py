"""Shared PS3 caches: what RPCS3 compiles for a game, kept on the server for everyone else.

RPCS3 spends minutes on a game's first start compiling its code (PPU modules: the game's own
and the firmware's libraries) and recording its shaders. The desktop app hands what a session
made to the server, and the next player of that game gets it before it starts:

- compiled code (`...-<cpu>.obj.gz`) is for one CPU type (LLVM's name: znver3, alderlake...),
  so it's kept per CPU (DATA_DIR/ps3cache/<cpu>/...), and only offered to that CPU;
- RPCS3's recorded shader programs (shaders_cache/raw/*.fp, *.vp) work on any PC (.../any/...);
- the firmware's libraries (top-level ppu-*-lib*.sprx folders) are the same for every game.

Compiled code runs as it is on the player's PC, so only admins and curators (people the admin
trusts) can add to it; everyone can download. Paths keep RPCS3's own layout under its cache folder.
"""
from __future__ import annotations

import io
import logging
import re
import tempfile
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from . import db
from .auth import require_user
from .config import DATA_DIR

log = logging.getLogger("rcade.ps3cache")
router = APIRouter(prefix="/api/desktop/ps3cache")
ROOT = DATA_DIR / "ps3cache"
MAX_UPLOAD = 1024 * 1024 * 1024
MAX_FILE = 128 * 1024 * 1024
_PART = re.compile(r"^[A-Za-z0-9._+-]{1,120}$")
_CPU = re.compile(r"^[a-z0-9_.-]{2,32}$")




def _trusted(u: dict) -> bool:
    return bool(u.get("is_admin")) or (u.get("rank") or "") == "curator"


def kind(path: str, cpu: str) -> tuple[int | None, str] | None:
    """(game: 0 for the firmware's, None for the game's own; kept under cpu) for a cache file
    worth sharing, else None. Anything that isn't compiled code or a recorded shader is left out."""
    parts = path.split("/")
    if len(parts) < 2 or len(parts) > 8 or not all(_PART.match(p) and p not in (".", "..") for p in parts):
        return None
    name = parts[-1]
    if name.endswith((".obj.gz", ".obj")):
        if not re.search(rf"-{re.escape(cpu)}\.obj(\.gz)?$", name):
            return None                              # (built for another CPU than it says)
        firmware = parts[0].startswith("ppu-") and len(parts) == 2
        return (0 if firmware else None, cpu)
    if len(parts) >= 3 and parts[-2] == "raw" and parts[-3] == "shaders_cache" and name.endswith((".fp", ".vp")):
        return (None, "any")
    return None


@router.get("/{gid}")
def manifest(gid: int, cpu: str = "", user=Depends(require_user)):
    """What the server has for this game on this CPU (and the firmware's, and the shaders)."""
    cpus = ["any"] + ([cpu] if _CPU.match(cpu or "") else [])
    rows = db.q(f"SELECT cpu, path, size FROM ps3cache_files WHERE game_id IN (0, ?) AND cpu IN ({','.join('?' * len(cpus))})",
                (gid, *cpus))
    return {"can_share": _trusted(user), "files": [{"cpu": r["cpu"], "path": r["path"], "size": r["size"]} for r in rows]}


class Fetch(BaseModel):
    cpu: str = ""
    paths: list[str]


@router.post("/{gid}/fetch")
def fetch(gid: int, body: Fetch, user=Depends(require_user)):
    """The asked-for files as one zip (stored: they're compressed already)."""
    want = set(body.paths[:20000])
    cpus = ["any"] + ([body.cpu] if _CPU.match(body.cpu or "") else [])
    rows = db.q(f"SELECT cpu, path FROM ps3cache_files WHERE game_id IN (0, ?) AND cpu IN ({','.join('?' * len(cpus))})",
                (gid, *cpus))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for r in rows:
            if r["path"] in want:
                p = ROOT / r["cpu"] / r["path"]
                if p.is_file():
                    z.write(p, r["path"])
    return Response(buf.getvalue(), media_type="application/zip", headers={"Cache-Control": "private, no-store"})


@router.post("/{gid}")
async def share(gid: int, cpu: str, file: UploadFile, user=Depends(require_user)):
    """A session's new cache files (a zip, paths under RPCS3's cache folder), from a trusted player."""
    if not _trusted(user):
        raise HTTPException(403, "Only admins and curators share PS3 caches")
    if not _CPU.match(cpu or ""):
        raise HTTPException(400, "Which CPU were these made for?")
    if gid <= 0 or not db.q1("SELECT 1 FROM games WHERE id=? AND system_id='ps3'", (gid,)):
        raise HTTPException(404, "No such PS3 game")
    with tempfile.TemporaryFile(dir=DATA_DIR) as tmp:
        size = 0
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise HTTPException(413, "That's more than 1 GB of cache")
            tmp.write(chunk)
        tmp.seek(0)
        try:
            z = zipfile.ZipFile(tmp)
        except zipfile.BadZipFile:
            raise HTTPException(400, "That zip file is damaged")
        added, now = 0, int(time.time())
        for i in z.infolist():
            if i.is_dir() or i.file_size > MAX_FILE:
                continue
            k = kind(i.filename, cpu)
            if not k:
                continue
            game, where = k
            if db.q1("SELECT 1 FROM ps3cache_files WHERE cpu=? AND path=?", (where, i.filename)):
                continue                             # (same name: same content, RPCS3 names them by hash)
            dest = ROOT / where / i.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")
            part.write_bytes(z.read(i))
            part.replace(dest)
            db.run("INSERT OR IGNORE INTO ps3cache_files (game_id, cpu, path, size, by, added) VALUES (?, ?, ?, ?, ?, ?)",
                   (gid if game is None else game, where, i.filename, i.file_size, user.get("username", ""), now))
            added += 1
    log.info("ps3 cache for game %s (%s): %s new files from %s", gid, cpu, added, user.get("username"))
    return {"added": added}
