"""Handheld console borders, fetched on request from libretro.

The console pictures carry the makers' logos, so RcadeStation doesn't ship them.
An admin can press "Download console borders" (Settings › Systems): the server
fetches them straight from libretro's GitHub repos, the same pictures RetroArch
hands out, pinned to one commit and checked against their SHA-256, into
data/media/overlays/handheld/. Files already there (an admin's own) are kept.
"""
from __future__ import annotations

import hashlib
import io
import threading
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from PIL import Image

from .auth import require_admin
from .config import MEDIA_DIR

DIR = MEDIA_DIR / "overlays" / "handheld"

SLANG = "https://raw.githubusercontent.com/libretro/slang-shaders/04d615b86b236e391a12306cb5feefc68d408e3c/handheld/console-border/resources/"
NOSH = ("https://raw.githubusercontent.com/libretro/overlay-borders/9aceca2dd514c589a57d40086557b804851aafcf/"
        "16x9%20Collections/Nosh01%201440%20Plain/")
SLANG_REPO = "libretro/slang-shaders"
NOSH_REPO = "libretro/overlay-borders (Nosh01 1440 Plain, MIT)"

# (file saved, systems, source url, sha256 of the download, save as WebP)
FILES = [
    ("dmg-border-square-4x.png", "Game Boy", SLANG + "dmg-border-square-4x.png",
     "4f67240cdc4ad5839ee4765cb9f934a4695322765a6e156c4e60b48c2bcf276d", False),
    ("color-border-square-4x.png", "Game Boy Color", SLANG + "color-border-square-4x.png",
     "c0cbbaf96b43dc5a60fe57b69d95048c2c5fb8985cc7298858ec2596b863f034", False),
    ("gba-border-square-4x.png", "Game Boy Advance", SLANG + "gba-border-square-4x.png",
     "65578af7042b46c22aec33e67b4c546659a2151d2e19545d9f6bf4a5a057f448", False),
    ("gg-border-square-4x.png", "Game Gear", SLANG + "gg-border-square-4x.png",
     "9e8bebe975ee5f449a78be1a1ff774e5dd398eb725e17a61c037a3919a3cce6a", False),
    ("ngpc-border-square-4x.png", "Neo Geo Pocket / Color", SLANG + "ngpc-border-square-4x.png",
     "8127808b9903296e2e2d20ed05df46dab486a12c75be6f959b9b828da8522ed4", False),
    ("psp border.png", "PSP", SLANG + "psp%20border.png",
     "68f0cab93c76747b2181c1dadc8860289aa444ffa03195cd28e06bc4b9ad7b07", False),
    ("Bandai-WonderSwan-Horizontal-Bezel-16x9-2560x1440.webp", "WonderSwan",
     NOSH + "Bandai-WonderSwan-Horizontal-Bezel-16x9-2560x1440.png",
     "e8c5c8d88911ca5fe4d01d1b31e5aa04f5c8db0a4f75c941887729f3aab813da", True),
    ("Bandai-WonderSwan-Vertical-Bezel-16x9-2560x1440.webp", "WonderSwan (upright)",
     NOSH + "Bandai-WonderSwan-Vertical-Bezel-16x9-2560x1440.png",
     "a559259dca44075b9000de371f27e7161d572cf8f6ea22e41a79cced78e2dba3", True),
    ("Bandai-WonderSwan-Color-Horizontal-Bezel-16x9-2560x1440.webp", "WonderSwan Color",
     NOSH + "Bandai-WonderSwan-Color-Horizontal-Bezel-16x9-2560x1440.png",
     "779390d94ffd9f64886afbdbbf8b4bd7277f0f26abb95e7deb61d5b2315567a4", True),
    ("Bandai-WonderSwan-Color-Vertical-Bezel-16x9-2560x1440.webp", "WonderSwan Color (upright)",
     NOSH + "Bandai-WonderSwan-Color-Vertical-Bezel-16x9-2560x1440.png",
     "2c3f1ad90259f92b7d0d9d17e04e67c1767eb181c39b411ca46acaeb56e64b8d", True),
    ("Atari-Lynx-Horizontal-Bezel-16x9-2560x1440.webp", "Lynx",
     NOSH + "Atari-Lynx-Horizontal-Bezel-16x9-2560x1440.png",
     "d76ab163c2c41df936453567deb4882b3c2ece1a35dbd34485dd3ce42181f4d4", True),
    ("Nintendo-Virtual-Boy-Bezel-16x9-2560x1440.webp", "Virtual Boy",
     NOSH + "Nintendo-Virtual-Boy-Bezel-16x9-2560x1440.png",
     "67a10b5a51af0f9f3da1395246b342dcdb7ee19074f6a034969b97008e2f3c43", True),
]

_job = {"running": False, "done": 0, "total": 0, "errors": [], "finished_at": None}
_lock = threading.Lock()


def status() -> dict:
    files = [{"file": f, "systems": s, "from": SLANG_REPO if u.startswith(SLANG) else NOSH_REPO,
              "present": (DIR / f).is_file()} for f, s, u, _h, _w in FILES]
    return {"files": files, "have": sum(x["present"] for x in files), "total": len(files),
            "job": dict(_job, errors=list(_job["errors"]))}


def _fetch_all(force: bool):
    DIR.mkdir(parents=True, exist_ok=True)
    todo = [x for x in FILES if force or not (DIR / x[0]).is_file()]
    _job.update(total=len(todo), done=0, errors=[], finished_at=None)
    with httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "RcadeStation"}) as http:
        for name, _sys, url, sha, webp in todo:
            try:
                r = http.get(url)
                r.raise_for_status()
                data = r.content
                if hashlib.sha256(data).hexdigest() != sha:
                    raise ValueError("checksum doesn't match the pinned file")
                if webp:
                    buf = io.BytesIO()
                    Image.open(io.BytesIO(data)).save(buf, "WEBP", quality=90, method=6)
                    data = buf.getvalue()
                else:
                    Image.open(io.BytesIO(data)).verify()
                tmp = DIR / (name + ".part")
                tmp.write_bytes(data)
                tmp.replace(DIR / name)
            except Exception as ex:  # noqa: BLE001 - reported per file to the admin
                _job["errors"].append(f"{name}: {ex}")
            _job["done"] += 1


def _run(force: bool):
    try:
        _fetch_all(force)
    finally:
        _job.update(running=False, finished_at=int(time.time()))


admin = APIRouter(prefix="/api/admin/borders", dependencies=[Depends(require_admin)])


@admin.get("")
def get_status():
    return status()


@admin.post("/download")
def download(force: bool = False):
    with _lock:
        if _job["running"]:
            raise HTTPException(409, "Already downloading")
        _job["running"] = True
    threading.Thread(target=_run, args=(force,), daemon=True).start()
    return status()
