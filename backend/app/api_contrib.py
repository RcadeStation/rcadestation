"""Contributors: people trusted to add missing games to the library.

Ranks (users.rank):
  contributor  may upload a dump of a game from a system's missing-games list
  curator      the same, and may make other people contributors (or undo it)
Admins can do both and are the only ones who make curators.

An upload is accepted only when it is byte-for-byte a known good dump of
that exact release: its SHA-1 must match the No-Intro entry for the title.
That keeps out wrong games, bad or hacked dumps and anything else. The file
is saved under its official name in the system's library folder and appears
in the library straight away.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import posixpath
import re
import threading
import time
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import db
from .auth import require_user
from .completeness import is_missing, release_files
from .names import display_title, game_title, region_of, sort_key
from .storage import get_source
from .systems import BY_ID, base_id, by_system

router = APIRouter(prefix="/api")
log = logging.getLogger("rcade.contrib")

RANKS = ("", "contributor", "curator")
MAX_UPLOAD = 128 << 20        # the largest cartridges (N64) are 64 MB; zips are smaller
_upload_lock = threading.Lock()


def can_upload(u: dict) -> bool:
    return bool(u["is_admin"]) or (u.get("rank") or "") in ("contributor", "curator")


def can_grant(u: dict) -> bool:
    return bool(u["is_admin"]) or (u.get("rank") or "") == "curator"


# ---------------------------------------------------------------- ranks
@router.get("/contributors")
def people(me=Depends(require_user)):
    if not can_grant(me):
        raise HTTPException(403, "Curators and admins only")
    rows = db.q("SELECT id, username, avatar, is_admin, COALESCE(rank, '') rank FROM users ORDER BY username COLLATE NOCASE")
    counts = {r["user_id"]: r["n"] for r in db.q("SELECT user_id, COUNT(*) n FROM uploads GROUP BY user_id")}
    for r in rows:
        r["uploads"] = counts.get(r["id"], 0)
    return rows


class RankBody(BaseModel):
    rank: str


@router.put("/users/{uid}/rank")
async def set_rank(uid: int, body: RankBody, me=Depends(require_user)):
    rank = body.rank.strip().lower()
    row = db.q1("SELECT is_admin FROM users WHERE id=?", (uid,))
    if not row:
        raise HTTPException(404, "No such user")
    if rank == "admin" or (rank in RANKS and row["is_admin"]):
        # making (or unmaking) an admin: admins only, and never yourself
        if not me["is_admin"]:
            raise HTTPException(403, "Only an admin can change that")
        if uid == me["id"]:
            raise HTTPException(400, "You can't change your own admin rights")
        if rank == "admin":
            db.run("UPDATE users SET is_admin=1, rank='' WHERE id=?", (uid,))
        else:
            db.run("UPDATE users SET is_admin=0, rank=? WHERE id=?", (rank, uid))
        from .lobby import hub
        hub.presence_changed()
        return people(me)
    if rank not in RANKS:
        raise HTTPException(400, "Unknown rank")
    target = db.q1("SELECT id, is_admin, COALESCE(rank, '') rank FROM users WHERE id=?", (uid,))
    if not target:
        raise HTTPException(404, "No such user")
    if not me["is_admin"]:
        # curators: contributor on/off for ordinary members, never themselves
        if not can_grant(me):
            raise HTTPException(403, "Curators and admins only")
        if uid == me["id"] or target["is_admin"] or target["rank"] == "curator" or rank == "curator":
            raise HTTPException(403, "Only an admin can change that")
    db.run("UPDATE users SET rank=? WHERE id=?", (rank, uid))
    from .lobby import hub
    hub.presence_changed()   # everyone's player list regroups
    return people(me)


def _demo_rows(sid: str) -> list[dict]:
    """Placeholder builders (setting "demo_builders") that fill the boards until
    real people upload. They are not accounts: they never sign in and appear
    nowhere else. Shape: {"people": {"<key>": {name, avatar, rank}},
    "boards": {"<system>": [{who, games, bytes, first_at, last_at, titles}]}}.
    Remove a person from "people" (or the whole setting) to knock them off."""
    demo = db.get_setting("demo_builders") or {}
    people = demo.get("people") or {}
    out = []
    for i, b in enumerate((demo.get("boards") or {}).get(sid) or []):
        p = people.get(b.get("who"))
        if not p:
            continue
        out.append({"id": f"demo-{b['who']}", "username": p["name"], "avatar": p.get("avatar"), "is_admin": 0,
                    "rank": p.get("rank", "contributor"), "games": b["games"], "files": b["games"],
                    "bytes": b.get("bytes", 0), "first_at": b.get("first_at", 0), "last_at": b.get("last_at", 0),
                    "titles": b.get("titles", []), "demo": True})
    return out


@router.get("/systems/{sid}/contributors")
def system_contributors(sid: str, me=Depends(require_user)):
    """Who added games to this system's library, with their place on the board.

    Places go by games added (a multi-disc game counts once); people with the
    same number share a place, listed by bytes then who started first.
    Demo builders (see _demo_rows) are ranked alongside real people. Uploads by deleted
    accounts are left out."""
    if sid not in BY_ID:
        raise HTTPException(404, "Unknown system")
    rows = db.q("SELECT u.id, u.username, u.avatar, u.is_admin, COALESCE(u.rank, '') rank,"
                " COUNT(DISTINCT p.title) games, COUNT(*) files, SUM(p.size) bytes,"
                " MIN(p.created_at) first_at, MAX(p.created_at) last_at"
                " FROM uploads p JOIN users u ON u.id = p.user_id WHERE p.system_id=?"
                " GROUP BY u.id", (sid,))
    for r in rows:
        r["titles"] = [t["title"] for t in db.q(
            "SELECT title, MAX(created_at) at FROM uploads WHERE system_id=? AND user_id=?"
            " GROUP BY title ORDER BY at DESC LIMIT 200", (sid, r["id"]))]
    rows += _demo_rows(sid)
    rows.sort(key=lambda r: (-r["games"], -(r["bytes"] or 0), r["first_at"]))
    place, prev = 0, None
    for i, r in enumerate(rows):
        if r["games"] != prev:
            place, prev = i + 1, r["games"]
        r["place"] = place
    return {"people": rows,
            "games": sum(r["games"] for r in rows),
            "bytes": sum(r["bytes"] or 0 for r in rows)}


# ---------------------------------------------------------------- uploads
def _clean_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", posixpath.basename(name)).strip(" .") or "game"


# Systems whose dumps carry a small header in front of the game data: (size,
# signature check). Headers vary between dumping tools, so a dump also counts
# when the game data after its header matches No-Intro's headerless record.
HEADERS = {
    "nes": (16, lambda b: b[:4] == b"NES\x1a"),
    "fds": (16, lambda b: b[:4] == b"FDS\x1a"),
    "a7800": (128, lambda b: b[1:10] == b"ATARI7800"),
    "lynx": (64, lambda b: b[:4] == b"LYNX"),
}


def _match(data: bytes, filename: str, files: list[tuple[str, int, str]], sid: str, exts: set[str]):
    """(file name, bytes) for the dump in the upload (or inside a zip) that is a
    known good dump of the release; None if nothing matches."""
    by_sha = {h: n for n, _, h in files}
    sizes = {sz for _, sz, _ in files}
    hdr = by_system(HEADERS, sid)       # (a Famicom dump carries the NES header)
    runnable = lambda n: "." + n.rsplit(".", 1)[-1].lower() in exts

    def check(b: bytes):
        n = by_sha.get(hashlib.sha1(b).hexdigest())
        if n and runnable(n):
            return n, b
        if hdr and len(b) > hdr[0] and hdr[1](b):
            n = by_sha.get(hashlib.sha1(b[hdr[0]:]).hexdigest())
            if n:   # the game data is exact; keep the uploader's header, under the official name
                stem = n.rsplit(".", 1)[0]
                ext = next((m.rsplit(".", 1)[-1] for m in by_sha.values() if m.rsplit(".", 1)[0] == stem and runnable(m)), base_id(sid))
                return f"{stem}.{ext}", b
        if n:
            return "headerless", n
        return None

    candidates = [data]
    if filename.lower().endswith(".zip") or data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.is_dir() or info.file_size > MAX_UPLOAD:
                        continue
                    if hdr is None and info.file_size not in sizes:
                        continue
                    candidates.append(z.read(info))
        except zipfile.BadZipFile:
            pass
    headerless = None
    for b in candidates:
        r = check(b)
        if r and r[0] == "headerless":
            headerless = r[1]
        elif r:
            return r
    if headerless:
        return ("headerless", headerless)
    return None


@router.post("/systems/{sid}/upload")
async def upload(sid: str, request: Request, title: str, filename: str = "", me=Depends(require_user)):
    check_upload(me, sid, title)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD:
            raise HTTPException(413, "That file is too big for a cartridge game.")
    return add_cartridge(sid, title, filename, bytes(body), me)


def check_upload(me: dict, sid: str, title: str):
    """Refuse early: wrong rank, unknown system, or a title that isn't missing."""
    from .completeness import release_dumps
    if not can_upload(me):
        raise HTTPException(403, "Only contributors can add games")
    s = BY_ID.get(sid)
    if not s or not s.available:
        raise HTTPException(404, "No such system")
    if not is_missing(sid, title):
        # a multi-disc game can still be missing one of its discs
        if not (s.disc and any("(Disc " in n for n, _ in release_dumps(sid, title))):
            raise HTTPException(409, f"{title} is already in the library (or isn't on the release list).")
    return s


def add_cartridge(sid: str, title: str, filename: str, data: bytes, me: dict) -> dict:
    s = BY_ID[sid]
    files = release_files(sid, title)
    if not files:
        raise HTTPException(400, "There's no checksum on record for this title, so an upload can't be verified.")
    exts = {"." + e.lower() for e in s.exts}
    hit = _match(data, filename, files, sid, exts)
    if hit and hit[0] == "headerless":
        raise HTTPException(422, f"That's a headerless dump of {title}, which the emulator can't run. "
                                 "Upload the version with its header.")
    if not hit:
        usable = sorted({n.rsplit(".", 1)[-1] for n, _, _ in files if "." in n and "." + n.rsplit(".", 1)[-1].lower() in exts})
        raise HTTPException(422, f"That file isn't a known good dump of {title}. Upload an unmodified dump "
                                 f"(a .{' / .'.join(usable)} file, or a .zip holding one); it is checked against No-Intro's records.")
    rom_name, rom = hit
    rom_name = _clean_name(rom_name)

    from .libfolders import library_folder
    try:
        folder = library_folder(s)      # makes one for a system that has no folder yet
    except RuntimeError:
        raise HTTPException(400, f"There's nowhere to save {s.name} games: add a writable library folder in Settings.")
    src = get_source(db.q1("SELECT * FROM sources WHERE id=?", (folder["source_id"],)))
    rel = posixpath.join(folder["path"], rom_name) if folder["path"] else rom_name

    with _upload_lock:
        if not is_missing(sid, title):
            raise HTTPException(409, f"{title} was just added by someone else.")
        try:
            src.write_new(rel, rom)
        except Exception as e:
            if not (isinstance(e, FileExistsError) or getattr(e, "errno", None) == 17):
                log.warning("upload write failed: %s", e)
                raise HTTPException(500, "Couldn't save the file to the library.")
            raise HTTPException(409, f"{rom_name} is already in the library folder (a rescan will list it).")
        stem = rom_name.rsplit(".", 1)[0]
        name = game_title(stem)
        scan = db.q1("SELECT MAX(seen_scan) m FROM games WHERE folder_id=?", (folder["id"],))
        now = int(time.time())
        gid = db.run("INSERT INTO games(folder_id, system_id, rel_path, extra_files, file_name, size, mtime, title,"
                     " sort_title, region, seen_scan, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (folder["id"], sid, rom_name, json.dumps({"files": [], "multi": None}), rom_name, len(rom), now,
                      name, sort_key(name), region_of(stem), (scan and scan["m"]) or 0, now)).lastrowid
        db.run("INSERT INTO uploads(user_id, game_id, system_id, title, file_name, size, sha1, created_at) VALUES(?,?,?,?,?,?,?,?)",
               (me["id"], gid, sid, title, rom_name, len(rom), hashlib.sha1(rom).hexdigest(), now))
    log.info("%s added %s (%s) to %s", me["username"], rom_name, title, sid)

    def finish():   # box art, description, duplicate grouping
        try:
            from .scanner import dedupe
            from .scraper import scrape_system
            scrape_system(sid, [gid])
            dedupe([sid])
        except Exception as e:
            log.warning("after-upload scrape failed: %s", e)
    threading.Thread(target=finish, daemon=True).start()
    return {"game_id": gid, "file_name": rom_name, "title": name}
