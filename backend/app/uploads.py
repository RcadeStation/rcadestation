"""Contributor uploads in pieces, and disc games.

Uploads arrive in chunks (Cloudflare and other proxies refuse request bodies
over 100 MB, and a CD is up to 700 MB), are put together in the data volume,
then checked:

  cartridges  as before (api_contrib.add_cartridge): one file, matched to No-Intro.
  discs       every track must match the Redump dump of one disc of the title.
              Accepted: the cue sheet and its .bin tracks (picked together, or
              in a .zip), a .chd (unpacked with chdman and checked track by
              track), or a PSP .iso. CD dumps are stored as CHD: about half
              the size, and streamed by the player (player/discStream.js).
"""
from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import re
import secrets
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import db
from .api_contrib import MAX_UPLOAD, _clean_name, _upload_lock, add_cartridge, check_upload
from .auth import require_user
from .completeness import is_missing, release_dumps
from .config import DATA_DIR
from .storage import get_source
from .systems import BY_ID

router = APIRouter(prefix="/api")
log = logging.getLogger("rcade.uploads")

TMP = Path(DATA_DIR) / "tmp" / "uploads"
CHUNK = 32 << 20            # the browser sends pieces of this size (under proxy limits)
MAX_DISC = 2 << 30          # a PSP UMD is up to 1.8 GB; CDs are under 900 MB
MAX_FILES = 100             # a cue sheet and its tracks
STALE = 6 * 3600            # unfinished uploads are dropped after this
TRACK_EXT = (".bin", ".img", ".iso", ".raw", ".wav")

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


class StartIn(BaseModel):
    title: str
    files: list[dict]       # [{name, size}]


def _job(uid: str, me: dict) -> dict:
    with _jobs_lock:
        j = _jobs.get(uid)
    if not j or j["user_id"] != me["id"]:
        raise HTTPException(404, "No such upload")
    return j


def _sweep():
    now = time.time()
    with _jobs_lock:
        for k, j in list(_jobs.items()):
            if now - j["touched"] > STALE:
                shutil.rmtree(j["dir"], ignore_errors=True)
                del _jobs[k]
    if TMP.exists():
        for d in TMP.iterdir():
            if d.name not in _jobs and now - d.stat().st_mtime > STALE:
                shutil.rmtree(d, ignore_errors=True)


@router.post("/systems/{sid}/uploads")
def start(sid: str, body: StartIn, me=Depends(require_user)):
    s = check_upload(me, sid, body.title)
    files = body.files or []
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, "Pick the game's file (or its cue sheet and tracks).")
    total = sum(int(f.get("size") or 0) for f in files)
    if total > (MAX_DISC if s.disc else MAX_UPLOAD):
        raise HTTPException(413, "That's too big for this system's games.")
    _sweep()
    uid = secrets.token_hex(12)
    d = TMP / uid
    d.mkdir(parents=True, exist_ok=True)
    names, seen = [], set()
    for f in files:
        n = _clean_name(str(f.get("name") or "file"))
        while n.lower() in seen:
            n = "_" + n
        seen.add(n.lower())
        names.append(n)
        (d / n).touch()
    j = {"id": uid, "user_id": me["id"], "sid": sid, "title": body.title, "dir": d, "names": names,
         "sizes": [int(f.get("size") or 0) for f in files], "state": "receiving", "msg": "", "touched": time.time()}
    with _jobs_lock:
        _jobs[uid] = j
    return {"id": uid, "chunk": CHUNK}


@router.put("/uploads/{uid}/{idx}")
async def chunk(uid: str, idx: int, offset: int, request: Request, me=Depends(require_user)):
    j = _job(uid, me)
    if j["state"] != "receiving" or not 0 <= idx < len(j["names"]):
        raise HTTPException(409, "This upload isn't taking files now")
    p = j["dir"] / j["names"][idx]
    if p.stat().st_size != offset:
        raise HTTPException(409, f"Expected offset {p.stat().st_size}")
    got = 0
    with open(p, "ab") as f:
        async for part in request.stream():
            got += len(part)
            if got > CHUNK + (1 << 20) or offset + got > j["sizes"][idx]:
                raise HTTPException(413, "More data than announced")
            f.write(part)
    j["touched"] = time.time()
    return {"size": offset + got}


@router.post("/uploads/{uid}/finish")
def finish(uid: str, me=Depends(require_user)):
    j = _job(uid, me)
    if j["state"] != "receiving":
        return status(uid, me)
    for n, sz in zip(j["names"], j["sizes"]):
        if (j["dir"] / n).stat().st_size != sz:
            raise HTTPException(400, f"{n} didn't arrive completely; try again.")
    j["state"], j["msg"] = "checking", "Checking it against the official records…"
    threading.Thread(target=_process, args=(j, dict(me)), daemon=True, name="upload").start()
    return status(uid, me)


@router.get("/uploads/{uid}")
def status(uid: str, me=Depends(require_user)):
    j = _job(uid, me)
    return {k: j.get(k) for k in ("state", "msg", "game_id", "file_name", "title_added")}


@router.delete("/uploads/{uid}")
def cancel(uid: str, me=Depends(require_user)):
    j = _job(uid, me)
    with _jobs_lock:
        _jobs.pop(uid, None)
    shutil.rmtree(j["dir"], ignore_errors=True)
    return {"ok": True}


# ---------------------------------------------------------------- processing
def _process(j: dict, me: dict):
    try:
        s = BY_ID[j["sid"]]
        if not s.disc:
            p = j["dir"] / j["names"][0]
            r = add_cartridge(j["sid"], j["title"], j["names"][0], p.read_bytes(), me)
            j.update(state="done", msg=f"Added as {r['file_name']}. Thank you!", game_id=r["game_id"], file_name=r["file_name"])
        else:
            _add_disc(j, s, me)
    except HTTPException as e:
        j.update(state="error", msg=str(e.detail))
    except Exception as e:
        log.exception("upload failed")
        j.update(state="error", msg=f"Something went wrong while checking the upload ({e.__class__.__name__}).")
    finally:
        j["touched"] = time.time()
        if j["state"] == "done":
            shutil.rmtree(j["dir"], ignore_errors=True)
        else:
            for f in j["dir"].iterdir():   # keep nothing that didn't verify
                if f.is_file():
                    f.unlink(missing_ok=True)


def _sha1(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        while b := f.read(4 << 20):
            h.update(b)
    return h.hexdigest()


def _chdman(*args, timeout=1800):
    r = subprocess.run(["chdman", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        log.warning("chdman %s: %s", args[0], (r.stderr or r.stdout)[-500:])
        raise HTTPException(422, "That disc image couldn't be read. Upload the original cue sheet and .bin tracks instead.")
    return r


def _unzip(j: dict) -> None:
    """Zips are opened in place: the disc files inside join the upload."""
    for n in list(j["names"]):
        p = j["dir"] / n
        if not n.lower().endswith(".zip"):
            continue
        try:
            with zipfile.ZipFile(p) as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    out = _clean_name(info.filename)
                    if not out.lower().endswith((".cue", ".chd", *TRACK_EXT)):
                        continue
                    with z.open(info) as src, open(j["dir"] / out, "wb") as dst:
                        shutil.copyfileobj(src, dst, 4 << 20)
                    j["names"].append(out)
        except zipfile.BadZipFile:
            raise HTTPException(422, f"{n} isn't a readable zip file.")
        p.unlink()
        j["names"].remove(n)


def _tracks(j: dict, s) -> tuple[list[Path], Path | None, Path | None]:
    """(track files, cue sheet, chd) of the upload, after opening zips and CHDs."""
    _unzip(j)
    d = j["dir"]
    chd = next((d / n for n in j["names"] if n.lower().endswith(".chd")), None)
    if chd:
        j["msg"] = "Unpacking the CHD to check each track…"
        out = d / "x"
        out.mkdir(exist_ok=True)
        if s.id == "psp":
            _chdman("extractdvd", "-i", str(chd), "-o", str(out / "disc.iso"), "-f")
        else:
            _chdman("extractcd", "-i", str(chd), "-o", str(out / "disc.cue"), "-ob", str(out / "disc (Track %t).bin"), "-sb", "-f")
        tracks = sorted((p for p in out.iterdir() if p.suffix.lower() in TRACK_EXT), key=lambda p: _track_no(p.name))
        return tracks, None, chd
    cue = next((d / n for n in j["names"] if n.lower().endswith(".cue")), None)
    tracks = [d / n for n in j["names"] if n.lower().endswith(TRACK_EXT)]
    return tracks, cue, None


def _track_no(name: str) -> int:
    m = re.search(r"track\s*0*(\d+)", name, re.I) or re.search(r"(\d+)\D*$", name)
    return int(m.group(1)) if m else 0


def _present_stems(sid: str) -> set[str]:
    """Lower-case stems of every disc file the library has for a system."""
    import json
    out = set()
    for r in db.q("SELECT file_name, extra_files FROM games WHERE system_id=?", (sid,)):
        names = [r["file_name"]]
        try:
            ex = json.loads(r["extra_files"] or "{}")
            names += [posixpath.basename(x if isinstance(x, str) else x[0]) for x in (ex.get("files") or [])]
            names += [posixpath.basename(x) for x in (ex.get("multi") or [])]
        except Exception:
            pass
        out |= {n.rsplit(".", 1)[0].lower() for n in names if n}
    return out


SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


def _make_cue(j: dict, tracks: list[Path], data: list) -> Path:
    """No cue sheet came with the upload. A single-track disc (Redump names its
    file without "(Track N)") gets one written here, so a lone .bin is enough;
    a disc with CD-audio tracks needs the real one, or its music would be lost."""
    multi = any(re.search(r"\(Track \d+\)", n, re.I) for n, _, _ in data)
    if multi or len(tracks) != 1:
        raise HTTPException(422, f"{j['title']} has music tracks as well as the game data, so it needs its cue sheet: "
                                 "pick the .cue and every .bin file together (Ctrl-click or Shift-click them), "
                                 "or put them in one .zip.")
    p = tracks[0]
    with p.open("rb") as f:
        head = f.read(16)
    size = p.stat().st_size
    if head[:12] == SYNC and size % 2352 == 0:
        mode = "MODE2/2352" if head[15] == 2 else "MODE1/2352"
    elif size % 2048 == 0:
        mode = "MODE1/2048"
    else:
        raise HTTPException(422, "That disc image has an unusual layout: upload it with its .cue file.")
    cue = p.with_name("generated.cue")
    cue.write_text(f'FILE "{p.name}" BINARY\n  TRACK 01 {mode}\n    INDEX 01 00:00:00\n')
    return cue


def _add_disc(j: dict, s, me: dict):
    tracks, cue, chd = _tracks(j, s)
    if not tracks:
        raise HTTPException(422, "No disc tracks found. Upload the cue sheet together with its .bin files, "
                                 "a .zip holding them, or a .chd.")
    j["msg"] = "Checking each track against Redump's records…"
    got = {_sha1(p): p for p in tracks}
    dumps = release_dumps(s.id, j["title"])
    if not dumps:
        raise HTTPException(400, "There's no checksum on record for this title, so an upload can't be verified.")
    match = None
    for name, roms in dumps:
        data = [(n, sz, h) for n, sz, h in roms if n.lower().endswith(TRACK_EXT)]
        # every track on record must match exactly. (The Redump lists in
        # libretro-database record a disc's data track, which holds the game;
        # CD audio tracks without a record are taken as they are.)
        if data and all(h in got for _, _, h in data):
            match = (name, data)
            break
    if not match:
        partial = any(sum(h in got for _, _, h in roms) for _, roms in dumps)
        raise HTTPException(422, (f"Some tracks match {j['title']}, but not a whole disc: include every .bin track of the disc."
                                  if partial else
                                  f"That isn't a known good dump of {j['title']}. Upload an unmodified dump: it is "
                                  "checked track by track against Redump's records."))
    name, data = match
    stem = _clean_name(name)
    if stem.lower() in _present_stems(s.id):
        raise HTTPException(409, f"{name} is already in the library.")

    # the file to store
    work = j["dir"] / "out"
    work.mkdir(exist_ok=True)
    if s.id == "psp":
        out = got[data[0][2]]
        final = f"{stem}.iso"
    elif chd:
        out, final = chd, f"{stem}.chd"
    else:
        if not cue:
            cue = _make_cue(j, tracks, data)
        j["msg"] = "Converting to CHD (smaller, and quicker to start)…"
        by_name = {p.name.lower(): p for p in tracks}
        dat_name = {h: n for n, _, h in data}
        for k, p in enumerate(tracks):         # tracks with no record: named after the disc
            h = next(x for x, v in got.items() if v == p)
            dat_name.setdefault(h, f"{stem} (Track {_track_no(p.name) or k + 1:02d}).bin")
        lines = []
        for line in cue.read_text(errors="replace").splitlines():
            m = re.match(r'\s*FILE\s+"?(.+?)"?\s+(\w+)\s*$', line, re.I)
            if m:
                src = by_name.get(posixpath.basename(m.group(1).replace("\\", "/")).lower())
                if not src:
                    raise HTTPException(422, f"The cue sheet names {m.group(1)}, which wasn't uploaded.")
                h = next(k for k, v in got.items() if v == src)
                dest = work / _clean_name(dat_name[h])
                if not dest.exists():
                    os.link(src, dest)
                line = f'FILE "{dest.name}" {m.group(2)}'
            lines.append(line)
        (work / "disc.cue").write_text("\n".join(lines) + "\n")
        out, final = work / "disc.chd", f"{stem}.chd"
        _chdman("createcd", "-i", str(work / "disc.cue"), "-o", str(out), "-f")

    gid = _store(j, s, me, out, final, stem, name)
    saved = sum(p.stat().st_size for p in tracks) - out.stat().st_size
    j.update(state="done", game_id=gid, file_name=final,
             msg=f"Added as {final}" + (f" (converted to CHD, {saved / 1048576:.0f} MB smaller)" if saved > (8 << 20) and not chd else "")
             + ". Thank you!")
    _after(s, gid)


def _after(s, gid: int | None) -> None:
    """Box art, description and duplicate grouping for a new game, in the background."""
    if not gid:
        return

    def run():
        try:
            from .scanner import dedupe
            from .scraper import scrape_system
            scrape_system(s.id, [gid])
            dedupe([s.id])
        except Exception as e:
            log.warning("after-upload scrape failed: %s", e)
    threading.Thread(target=run, daemon=True).start()


def _store(j: dict, s, me: dict, out: Path, final: str, stem: str, name: str) -> int | None:
    """Save a verified upload to the system's library folder, list it the way a
    scan would, and record who added it. Returns the game id."""
    from .libfolders import library_folder
    try:
        folder = library_folder(s)      # makes one for a system that has no folder yet
    except RuntimeError:
        raise HTTPException(400, f"There's nowhere to save {s.name} games: add a writable library folder in Settings.")
    src = get_source(db.q1("SELECT * FROM sources WHERE id=?", (folder["source_id"],)))
    rel = posixpath.join(folder["path"], final) if folder["path"] else final
    j["msg"] = "Saving it to the library…"
    with _upload_lock:
        if stem.lower() in _present_stems(s.id):
            raise HTTPException(409, f"{name} was just added by someone else.")
        try:
            with open(out, "rb") as f:
                src.write_new(rel, f)
        except Exception as e:
            if isinstance(e, FileExistsError) or getattr(e, "errno", None) == 17:
                raise HTTPException(409, f"{final} is already in the library folder (a rescan will list it).")
            log.warning("upload write failed: %s", e)
            raise HTTPException(500, "Couldn't save the file to the library.")
        # list it the way a scan would: discs of one game are grouped into one entry
        from .scanner import scan_folder
        scan = db.q1("SELECT MAX(seen_scan) m FROM games WHERE folder_id=?", (folder["id"],))
        try:
            scan_folder(folder, (scan and scan["m"]) or 0)
        except Exception as e:      # (the file is saved: the next scan lists it)
            log.warning("listing %s after an upload failed: %s", folder["path"] or "/", e)
        g = db.q1("SELECT id, title FROM games WHERE folder_id=? AND (rel_path=? OR extra_files LIKE ?) ORDER BY id DESC LIMIT 1",
                  (folder["id"], final if not folder["path"] else final, f'%{final.replace("%", "")}%'))
        gid = g["id"] if g else None
        now = int(time.time())
        db.run("INSERT INTO uploads(user_id, game_id, system_id, title, file_name, size, sha1, created_at) VALUES(?,?,?,?,?,?,?,?)",
               (me["id"], gid, s.id, j["title"], final, out.stat().st_size, _sha1(out) if out.stat().st_size < (1 << 30) else "", now))
    log.info("%s added %s (%s) to %s", me["username"], final, j["title"], s.id)
    return gid
