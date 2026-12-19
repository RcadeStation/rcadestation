"""RetroAchievements, read-only, through the public Web API.

Uses the player's own username + Web API key (retroachievements.org → Settings
→ Keys). This works without RetroAchievements approving RcadeStation as an
emulator. It is only used to *show* achievement sets and the player's progress.
Unlocking achievements while playing needs RetroAchievements' client approval
and an rcheevos runtime, which is a separate piece of work.

Games are identified the same way RetroAchievements does it: a hash of the
ROM (the rcheevos "rhash" rules) matched against the console's hash list.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import posixpath
import re
import time
import zipfile

import httpx

from . import db
from .config import CACHE_DIR
from .systems import base_id, by_system

log = logging.getLogger("rcade.ra")
API = "https://retroachievements.org/API/"
MEDIA = "https://media.retroachievements.org"
UA = "RcadeStation/0.1 (+https://github.com/rcadestation/rcadestation)"

# RetroAchievements console ids
CONSOLE = {
    "md": 1, "n64": 2, "snes": 3, "gb": 4, "gba": 5, "gbc": 6, "nes": 7, "pce": 8, "tg16": 8, "sgx": 8,
    "segacd": 9, "32x": 10, "sms": 11, "psx": 12, "lynx": 13, "ngp": 14, "ngpc": 14, "gg": 15,
    "jaguar": 17, "nds": 18, "a2600": 25, "arcade": 27, "vb": 28, "sg1000": 33, "saturn": 39,
    "psp": 41, "3do": 43, "coleco": 44, "pcfx": 49, "a5200": 50, "a7800": 51, "ws": 53, "wsc": 53,
    "pcecd": 76, "tgcd": 76, "fds": 81,
}
# Systems whose hash is a plain function of the cartridge file (disc systems need
# filesystem-aware hashing, which isn't implemented yet).
CART_HASH = {"md", "n64", "snes", "gb", "gba", "gbc", "nes", "pce", "tg16", "sgx", "32x", "sms", "lynx", "ngp", "ngpc",
             "gg", "jaguar", "a2600", "vb", "sg1000", "coleco", "a5200", "a7800", "ws", "wsc", "fds", "arcade"}
MAX_HASH = 64 * 1024 * 1024


def console_id(system_id: str) -> int | None:
    """RetroAchievements console of a system (the Super Famicom's is the SNES's)."""
    return by_system(CONSOLE, system_id)


def cart_hash(system_id: str) -> bool:
    return base_id(system_id) in CART_HASH

_http: httpx.Client | None = None


def http() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": UA})
    return _http


class RAError(Exception):
    pass


def api(endpoint: str, user: str, key: str, **params) -> object:
    r = http().get(API + endpoint, params={"z": user, "y": key, **params})
    if r.status_code in (401, 403):
        raise RAError("RetroAchievements rejected the username or Web API key")
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- account
def creds(user_id: int) -> tuple[str, str] | None:
    r = db.q1("SELECT ra_username, ra_api_key FROM users WHERE id=?", (user_id,))
    if r and r["ra_username"] and r["ra_api_key"]:
        return r["ra_username"], r["ra_api_key"]
    return None


def profile(user: str, key: str) -> dict:
    p = api("API_GetUserProfile.php", user, key, u=user)
    if not isinstance(p, dict) or not p.get("User"):
        raise RAError("Couldn't load that RetroAchievements profile")
    return {
        "user": p.get("User"),
        "avatar": f"/api/ra/media{p['UserPic']}" if p.get("UserPic") else None,
        "points": p.get("TotalPoints"),
        "softcore_points": p.get("TotalSoftcorePoints"),
        "true_points": p.get("TotalTruePoints"),
        "motto": p.get("Motto") or "",
        "member_since": p.get("MemberSince"),
    }


# ---------------------------------------------------------------- hashing
def _swap16(b: bytes) -> bytes:
    a = bytearray(b)
    a[0::2], a[1::2] = b[1::2], b[0::2]
    return bytes(a)


def _swap32(b: bytes) -> bytes:
    a = bytearray(len(b))
    a[0::4], a[1::4], a[2::4], a[3::4] = b[3::4], b[2::4], b[1::4], b[0::4]
    return bytes(a)


def rom_hash(system_id: str, data: bytes, file_name: str) -> str | None:
    """MD5 as RetroAchievements computes it for cartridge systems."""
    system_id = base_id(system_id)      # (a Famicom cartridge is hashed as a NES one)
    if system_id == "arcade":
        return hashlib.md5(file_name.rsplit(".", 1)[0].encode()).hexdigest()
    if system_id == "nes" and data[:4] == b"NES\x1a":
        data = data[16:]
    elif system_id == "fds" and data[:4] == b"FDS\x1a":
        data = data[16:]
    elif system_id == "snes" and len(data) % 8192 == 512:
        data = data[512:]
    elif system_id == "lynx" and data[:5] == b"LYNX\x00":
        data = data[64:]
    elif system_id == "a7800" and data[1:10] == b"ATARI7800":
        data = data[128:]
    elif system_id in ("pce", "tg16", "sgx") and len(data) % 131072 == 512:
        data = data[512:]
    elif system_id == "n64":
        if data[:4] == b"\x37\x80\x40\x12":      # .v64 byte-swapped
            data = _swap16(data)
        elif data[:4] == b"\x40\x12\x37\x80":    # .n64 little-endian
            data = _swap32(data)
    return hashlib.md5(data).hexdigest()


def hash_game(g: dict, src, full_rel: str) -> str | None:
    if not cart_hash(g["system_id"]):
        return None
    if g["system_id"] == "arcade":
        return rom_hash("arcade", b"", g["file_name"])
    if g["size"] > MAX_HASH:
        return None
    with src.open(full_rel) as f:
        data = f.read(MAX_HASH + 1)
    if g["file_name"].lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            if not names:
                return None
            data = z.read(max(names, key=lambda n: z.getinfo(n).file_size))
    elif g["file_name"].lower().endswith(".7z"):
        return None
    return rom_hash(g["system_id"], data, g["file_name"])


# ---------------------------------------------------------------- matching
def _cache_path(name: str):
    return CACHE_DIR / ("ra-" + re.sub(r"[^A-Za-z0-9_.-]+", "_", name) + ".json")


def hash_index(console_id: int, user: str, key: str) -> dict[str, dict]:
    """{md5: {id, title, icon, achievements}} for one console (cached a week)."""
    p = _cache_path(f"hashes-{console_id}")
    if p.exists() and time.time() - p.stat().st_mtime < 7 * 86400:
        return json.loads(p.read_text())
    games = api("API_GetGameList.php", user, key, i=console_id, h=1, f=1)
    out = {}
    for g in games or []:
        info = {"id": g.get("ID"), "title": g.get("Title"), "icon": g.get("ImageIcon"),
                "achievements": g.get("NumAchievements")}
        for h in g.get("Hashes") or []:
            out[h.lower()] = info
    p.write_text(json.dumps(out))
    return out


def game_progress(ra_game_id: int, user: str, key: str) -> dict:
    p = _cache_path(f"progress-{user}-{ra_game_id}")
    if p.exists() and time.time() - p.stat().st_mtime < 300:
        return json.loads(p.read_text())
    d = api("API_GetGameInfoAndUserProgress.php", user, key, g=ra_game_id, u=user, a=1)
    ach = []
    for a in (d.get("Achievements") or {}).values():
        ach.append({
            "id": a.get("ID"), "title": a.get("Title"), "description": a.get("Description"),
            "points": a.get("Points"), "true_ratio": a.get("TrueRatio"), "type": a.get("type"),
            "badge": f"/api/ra/media/Badge/{a.get('BadgeName')}.png",
            "badge_locked": f"/api/ra/media/Badge/{a.get('BadgeName')}_lock.png",
            "earned": a.get("DateEarned"), "earned_hardcore": a.get("DateEarnedHardcore"),
            "order": a.get("DisplayOrder") or 0,
        })
    ach.sort(key=lambda a: (a["order"], a["id"] or 0))
    out = {
        "game_id": ra_game_id, "title": d.get("Title"), "console": d.get("ConsoleName"),
        "icon": f"/api/ra/media{d['ImageIcon']}" if d.get("ImageIcon") else None,
        "total": d.get("NumAchievements") or len(ach),
        "earned": d.get("NumAwardedToUser") or 0,
        "earned_hardcore": d.get("NumAwardedToUserHardcore") or 0,
        "points_total": sum(a["points"] or 0 for a in ach),
        "points_earned": sum(a["points"] or 0 for a in ach if a["earned"] or a["earned_hardcore"]),
        "completion": d.get("UserCompletion"), "completion_hardcore": d.get("UserCompletionHardcore"),
        "achievements": ach,
    }
    p.write_text(json.dumps(out))
    return out


def fetch_media(path: str) -> tuple[bytes, str] | None:
    """Badge/icon images, cached on disk (the site's cross-origin isolation
    means the browser can't load them from retroachievements.org directly)."""
    if not re.fullmatch(r"/(Badge|Images|UserPic)/[A-Za-z0-9_.-]+\.png", path):
        return None
    p = CACHE_DIR / "ra-media" / path.strip("/").replace("/", "_")
    if p.exists():
        return p.read_bytes(), "image/png"
    r = http().get(MEDIA + path)
    if r.status_code != 200:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(r.content)
    return r.content, r.headers.get("content-type", "image/png")
