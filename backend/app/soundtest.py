"""Sound Test: the soundtracks of games in the library, as the original sound-chip music.

Each game's music sits in DATA_DIR/soundtest/<game id>/: chip-music files (VGM/VGZ, NSF/NSFe,
SPC, GBS, HES, KSS, AY, SAP), the pack's own text file (credits) and index.json, which this
module writes once when music arrives: one entry per track with the title, composer and
length read from the files' own tags. Pages read index.json; nothing is scanned at browse time.

Music belongs to a game in the library (a folder whose game is gone is ignored, and swept), or is
an album of its own: a soundtrack uploaded for a game the server doesn't have (soundtest_albums).
An album is game -id everywhere in Sound Test: its folder is soundtest/-id.
Packs come from the music archives that agreed to it (see the Sound Test notes); while that is
being asked, packs downloaded by hand for owned games are added with:

    python -m app.soundtest add <game id> <pack.zip or folder> [--source vgmrips] [--url <pack page>]
"""
from __future__ import annotations

import gzip
import json
import logging
import re
import shutil
import sqlite3
import struct
import sys
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response

from . import db
from .auth import require_user
from .config import DATA_DIR, MEDIA_DIR

log = logging.getLogger("rcade.soundtest")
router = APIRouter(prefix="/api/soundtest")

ROOT = DATA_DIR / "soundtest"
MUSIC_EXT = {".vgm", ".vgz", ".nsf", ".nsfe", ".spc", ".gbs", ".hes", ".kss", ".ay", ".sap", ".mp3"}
# (recorded audio: a disc's CD audio tracks, ripped by ripcd.py; played by the browser itself)
STREAM_EXT = {".mp3"}
TEXT_EXT = {".txt", ".m3u", ".nfo"}
MAX_FILE = 16 * 1024 * 1024
INDEX_VERSION = 2


# ------------------------------------------------------------------ tag readers
def _c(b: bytes) -> str:
    """A fixed-size C string field (Latin-1 in old headers, sometimes Shift-JIS/UTF-8)."""
    b = b.split(b"\0", 1)[0].strip()
    for enc in ("utf-8", "shift_jis", "latin-1"):
        try:
            return b.decode(enc).strip()
        except UnicodeDecodeError:
            pass
    return ""


# VGM header: clock field offset -> chip.
VGM_CHIPS = {0x0C: "SN76489", 0x10: "YM2413", 0x2C: "YM2612", 0x30: "YM2151", 0x38: "SegaPCM", 0x40: "RF5C68",
             0x44: "YM2203", 0x48: "YM2608", 0x4C: "YM2610", 0x50: "YM3812", 0x54: "YM3526", 0x58: "Y8950",
             0x5C: "YMF262", 0x60: "YMF278B", 0x64: "YMF271", 0x68: "YMZ280B", 0x6C: "RF5C164", 0x70: "PWM",
             0x74: "AY8910", 0x80: "GB DMG", 0x84: "NES APU", 0x88: "MultiPCM", 0x8C: "uPD7759", 0x90: "OKIM6258",
             0x98: "OKIM6295", 0x9C: "K051649", 0xA0: "K054539", 0xA4: "HuC6280", 0xA8: "C140", 0xAC: "K053260",
             0xB0: "Pokey", 0xB4: "QSound", 0xB8: "SCSP", 0xC0: "WonderSwan", 0xC4: "VSU", 0xC8: "SAA1099",
             0xCC: "ES5503", 0xD0: "ES5506", 0xD8: "X1-010", 0xDC: "C352", 0xE0: "GA20"}
# libgme's (SN76489, YM2413, YM2612) plus those in Sound Test's own VGM engine (soundtest/vgm)
PLAYABLE_CHIPS = {"SN76489", "YM2413", "YM2612", "YM2151", "SegaPCM", "YM2203", "YM2608", "YM2610",
                  "YM3812", "YM3526", "Y8950", "YMF262", "AY8910", "RF5C68", "RF5C164", "PWM", "OKIM6258",
                  "OKIM6295", "K051649", "K053260", "YMZ280B", "GA20", "GB DMG", "NES APU", "HuC6280", "Pokey",
                  "WonderSwan", "X1-010", "C140", "SAA1099", "VSU", "C352", "K054539", "MultiPCM", "uPD7759",
                  "ES5503", "YMF271", "YMF278B"}


# the chips of formats that name none in their header
EXT_CHIPS = {".spc": ["SPC700"], ".nsf": ["NES APU"], ".nsfe": ["NES APU"], ".gbs": ["GB DMG"], ".hes": ["HuC6280"],
             ".kss": ["AY8910"], ".ay": ["AY8910"], ".sap": ["Pokey"], ".mp3": ["CD Audio"]}


def track_chips(t: dict) -> list[str]:
    return t.get("chips") or EXT_CHIPS.get(Path(t.get("file", "")).suffix.lower(), [])


def vgm_chips(data: bytes) -> list[str]:
    ver, = struct.unpack_from("<I", data, 8)
    end = 0x40
    if ver >= 0x150 and len(data) >= 0x38:
        rel, = struct.unpack_from("<I", data, 0x34)
        end = 0x34 + rel if rel else 0x40
    chips = []
    for off, name in VGM_CHIPS.items():
        if off + 4 <= min(end, len(data)) and struct.unpack_from("<I", data, off)[0] & 0x3FFFFFFF:
            chips.append(name)
    return chips


def _vgm(data: bytes) -> list[dict]:
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    if data[:4] != b"Vgm ":
        return []
    total, = struct.unpack_from("<I", data, 0x18)
    loop_off, loop_n = struct.unpack_from("<II", data, 0x1C)
    gd3_rel, = struct.unpack_from("<I", data, 0x14)
    t = {"length": round(total / 44.1), "loop": round(loop_n / 44.1) if loop_off else 0}
    chips = vgm_chips(data)
    t["chips"] = chips
    missing = [c for c in chips if c not in PLAYABLE_CHIPS]
    if missing:
        t["unplayable"] = missing
    if gd3_rel:
        g = 0x14 + gd3_rel
        if data[g:g + 4] == b"Gd3 ":
            size, = struct.unpack_from("<I", data, g + 8)
            fields = data[g + 12:g + 12 + size].decode("utf-16-le", "replace").split("\0")
            # en/jp pairs: track, game, system, author, then date, ripper, notes
            f = (fields + [""] * 11)[:11]
            t.update(song=f[0] or f[1], song_jp=f[1], game=f[2] or f[3], system=f[4] or f[5],
                     author=f[6] or f[7], author_jp=f[7], date=f[8], ripper=f[9])
    return [t]


def _spc(data: bytes) -> list[dict]:
    if not data.startswith(b"SNES-SPC700 Sound File Data"):
        return []
    t = {}
    if data[0x23] == 0x1A:  # ID666 present (text form, which nearly every set uses)
        t.update(song=_c(data[0x2E:0x4E]), game=_c(data[0x4E:0x6E]), ripper=_c(data[0x6E:0x7E]),
                 author=_c(data[0xB1:0xD1]))
        secs = _c(data[0xA9:0xAC])
        fade = _c(data[0xAC:0xB1])
        if secs.isdigit():
            t["length"] = int(secs) * 1000 + (int(fade) if fade.isdigit() else 0)
    t["system"] = "Super Nintendo"
    return [t]


def _nsf(data: bytes) -> list[dict]:
    if data[:5] != b"NESM\x1a":
        return []
    n, first = data[6], data[7]
    game, author, copy = _c(data[0x0E:0x2E]), _c(data[0x2E:0x4E]), _c(data[0x4E:0x6E])
    return [{"track": i, "song": f"Track {i + 1}", "game": game, "author": author, "copyright": copy,
             "system": "NES", "first": i == first - 1} for i in range(n)]


def _nsfe(data: bytes) -> list[dict]:
    if data[:4] != b"NSFE":
        return []
    pos, info, labels, times, plst = 4, None, [], [], None
    auth = ["", "", "", ""]
    while pos + 8 <= len(data):
        size, cid = struct.unpack_from("<I4s", data, pos)
        body = data[pos + 8:pos + 8 + size]
        pos += 8 + size
        if cid == b"INFO":
            info = body
        elif cid == b"auth":
            auth = (body.split(b"\0") + [b""] * 4)[:4]
            auth = [_c(a) for a in auth]
        elif cid == b"tlbl":
            labels = [_c(x) for x in body.split(b"\0")]
        elif cid == b"time":
            times = [struct.unpack_from("<i", body, i)[0] for i in range(0, len(body) - 3, 4)]
        elif cid == b"plst":
            plst = list(body)
        elif cid == b"NEND":
            break
    if not info or len(info) < 9:
        return []
    n = info[8]
    order = plst if plst else list(range(n))
    out = []
    for i in order:
        if i >= n:
            continue
        t = {"track": i, "song": labels[i] if i < len(labels) and labels[i] else f"Track {i + 1}",
             "game": auth[0], "author": auth[1], "copyright": auth[2], "ripper": auth[3], "system": "NES"}
        if i < len(times) and times[i] > 0:
            t["length"] = times[i]
        out.append(t)
    return out


def _gbs(data: bytes) -> list[dict]:
    if data[:3] != b"GBS":
        return []
    n = data[4]
    game, author, copy = _c(data[0x10:0x30]), _c(data[0x30:0x50]), _c(data[0x50:0x70])
    return [{"track": i, "song": f"Track {i + 1}", "game": game, "author": author, "copyright": copy,
             "system": "Game Boy"} for i in range(n)]


def _other(data: bytes, ext: str) -> list[dict]:
    # HES/KSS/AY/SAP: track counts need the emulator; the player lists their tracks itself.
    return [{"track": -1, "system": {".hes": "PC Engine", ".kss": "MSX", ".ay": "ZX Spectrum",
                                     ".sap": "Atari 8-bit"}.get(ext, "")}]


def read_tags(path: Path) -> list[dict]:
    data = path.read_bytes()
    ext = path.suffix.lower()
    try:
        if ext in (".vgm", ".vgz"):
            return _vgm(data)
        if ext == ".spc":
            return _spc(data)
        if ext == ".nsf":
            return _nsf(data)
        if ext == ".nsfe":
            return _nsfe(data)
        if ext == ".gbs":
            return _gbs(data)
        if ext in STREAM_EXT:
            return [{"track": 0}]
        return _other(data, ext)
    except Exception as e:  # a broken tag never hides the file
        log.warning("tags of %s: %s", path, e)
        return [{}]


def _natural(s: str):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s)]


def build_index(folder: Path) -> dict:
    """index.json for one game's folder: tracks in the pack's own order (its .m3u if it has one)."""
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in MUSIC_EXT), key=lambda p: _natural(p.name))
    for m3u in folder.glob("*.m3u"):
        names = [ln.strip().split("::")[0] for ln in m3u.read_text("latin-1", "replace").splitlines()
                 if ln.strip() and not ln.startswith("#")]
        rank = {n: i for i, n in enumerate(names)}
        files.sort(key=lambda p: rank.get(p.name, 10_000))
        break
    mp = folder / "pack.json"
    meta = json.loads(mp.read_text()) if mp.exists() else {}
    if meta.get("order"):           # a ripped soundtrack put in its album's order
        rank = {n: i for i, n in enumerate(meta["order"])}
        files.sort(key=lambda p: rank.get(p.name, 10_000))
    tracks = []
    for p in files:
        for t in read_tags(p) or [{}]:
            t = {k: v for k, v in t.items() if v not in ("", None)}
            t["file"] = p.name
            t.setdefault("track", 0)
            if not t.get("song"):
                t["song"] = re.sub(r"^\d+\s*[-.]?\s*", "", p.stem) or p.stem
            tracks.append(t)
    rip_len = {t["file"]: t.get("length_s") for t in (meta.get("rip") or {}).get("tracks", [])}
    for t in tracks:   # (recorded audio: its length as ripped)
        if not t.get("length") and rip_len.get(t["file"]):
            t["length"] = round(rip_len[t["file"]] * 1000)
    for t in tracks:   # names a curator gave (ripped soundtracks start as "Track 1"...)
        if t["file"] in (meta.get("titles") or {}):
            t["song"] = meta["titles"][t["file"]]
    # tracks set aside as not music (a disc's cutscene voices, its rain and hoofbeats): kept, not played
    aside_why = meta.get("aside") or {}
    aside = [{**t, "why": aside_why[t["file"]]} for t in tracks if t["file"] in aside_why]
    tracks = [t for t in tracks if t["file"] not in aside_why]
    credits = ""
    for txt in sorted(folder.glob("*.txt")):
        credits = txt.read_text("utf-8", "replace")[:20_000]
        break
    authors = []
    for t in tracks:
        for a in re.split(r"\s*[,;&/]\s*", t.get("author", "")):
            if a and a not in authors:
                authors.append(a)
    idx = {"v": INDEX_VERSION, "tracks": tracks, "aside": aside, "composers": authors, "credits": credits, "pack": meta,
           "built": int(time.time())}
    (folder / "index.json").write_text(json.dumps(idx, ensure_ascii=False))
    return idx


def _folder(gid: int) -> Path:
    return ROOT / str(int(gid))


def _gid(p: Path) -> int | None:
    """The game id a music folder belongs to (an album's is negative)."""
    n = p.name
    return int(n) if (n.isdigit() or (n.startswith("-") and n[1:].isdigit())) and p.is_dir() else None


ALBUM_COLS = "id, system_id, title, cover, NULL snap, year, NULL genre, developer, NULL publisher, NULL series"


def _albums(ids: list[int]) -> list[dict]:
    """Album rows shaped like game rows (id negative)."""
    aids = [-i for i in ids if i < 0]
    if not aids:
        return []
    rows = db.q(f"SELECT {ALBUM_COLS} FROM soundtest_albums WHERE id IN ({','.join('?' * len(aids))})", aids)
    return [{**r, "id": -r["id"], "album": True} for r in rows]


def index_for(gid: int) -> dict | None:
    f = _folder(gid)
    ip = f / "index.json"
    if not ip.exists():
        return None
    idx = json.loads(ip.read_text())
    if idx.get("v") != INDEX_VERSION:
        idx = build_index(f)
    return idx


# ------------------------------------------------------------------ API
def _visible_game(gid: int) -> dict:
    if gid < 0:
        a = _albums([gid])
        if not a:
            raise HTTPException(404, "No such album")
        return a[0]
    from .api_library import _game
    return _game(gid)


@router.get("/library")
def library(user=Depends(require_user)):
    """Games that have a soundtrack, newest music first."""
    from .api_library import _enabled
    if not ROOT.exists():
        return {"games": []}
    ids = [g for p in ROOT.iterdir() if (g := _gid(p)) is not None and (p / "index.json").exists()]
    if not ids:
        return {"games": []}
    en = _enabled()
    pos = [i for i in ids if i > 0]
    rows = db.q(f"SELECT id, system_id, title, cover, snap, year, genre, developer FROM games WHERE id IN ({','.join('?' * len(pos))})", pos) if pos else []
    rows += _albums(ids)
    out = []
    for g in rows:
        if g["system_id"] not in en and not g.get("album"):
            continue
        idx = index_for(g["id"]) or {}
        chips = []
        for t in idx.get("tracks", []):
            chips += [c for c in track_chips(t) if c not in chips]
        out.append({**g, "tracks": len(idx.get("tracks", [])), "chips": chips,
                    "unplayable": sum(1 for t in idx.get("tracks", []) if t.get("unplayable")), "composers": idx.get("composers", [])[:4],
                    "added": idx.get("built", 0), "source": (idx.get("pack") or {}).get("source", "")})
    out.sort(key=lambda g: g["title"].lower())
    return {"games": out}


@router.get("/games/{gid}")
def game(gid: int, user=Depends(require_user)):
    g = _visible_game(gid)
    idx = index_for(gid)
    if not idx:
        raise HTTPException(404, "No soundtrack for this game yet")
    return {"game": {**{k: g[k] for k in ("id", "system_id", "title", "cover", "snap", "year", "genre", "developer", "publisher")},
                     "album": bool(g.get("album"))},
            **idx}


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip(" .")[:100] or "Track"


@router.get("/games/{gid}/album")
def album(gid: int, user=Depends(require_user)):
    """The soundtrack as its own files (VGM, SPC, NSF...), in track order and named after the tracks,
    with a playlist and its credits: a zip to keep or play in any chip-music player."""
    g = _visible_game(gid)
    idx = index_for(gid)
    if not idx:
        raise HTTPException(404, "No soundtrack for this game yet")
    f = _folder(gid)
    game = _safe(g["title"])
    import io
    buf = io.BytesIO()
    names, m3u = {}, ["#EXTM3U", f"#PLAYLIST:{g['title']}"]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:      # (VGZ and SPC barely compress)
        for i, t in enumerate(idx.get("tracks", []), 1):
            p = f / t["file"]
            if t["file"] not in names:
                if not p.is_file():
                    continue
                # one file per song: named after it; a file holding many (NSF, GBS) keeps the game's name
                many = sum(1 for x in idx["tracks"] if x["file"] == t["file"]) > 1
                nm = f"{game}{p.suffix.lower()}" if many else f"{len(names) + 1:02d} {_safe(t.get('song') or p.stem)}{p.suffix.lower()}"
                names[t["file"]] = nm
                z.write(p, f"{game}/{nm}")
            m3u.append(f"#EXTINF:{round((t.get('length') or 0) / 1000)},{t.get('song') or ''}")
            m3u.append(names[t["file"]] + (f"::{p.suffix[1:].upper()},{t.get('track', 0)}" if names[t["file"]].startswith(game + ".") else ""))
        z.writestr(f"{game}/{game}.m3u", "\n".join(m3u) + "\n")
        pack = idx.get("pack") or {}
        about = [g["title"], ""]
        if pack.get("rip"):
            about.append(f"Ripped from the game by RcadeStation's Sound Test ({pack['rip'].get('board', '')}): "
                         "the sound chip's own commands, not recorded audio. Play with any VGM / SPC player.")
            r = pack["rip"]
            when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(r.get("ripped") or pack.get("added") or 0))
            about.append(f"Ripped by {pack.get('by') or 'a curator'} on {when}, from {r.get('file') or r.get('set', '')}"
                         + (f" (RcadeStation {r['ripper']}, MAME {r.get('mame', '')})" if r.get("ripper") else ""))
            if r.get("rom"):
                about.append(f"ROM: CRC32 {r['rom']['crc32']}, SHA-1 {r['rom']['sha1']}")
        if pack.get("url"):
            about.append(f"Pack: {pack['url']}")
        if idx.get("composers"):
            about.append("Music: " + ", ".join(idx["composers"]))
        nm = pack.get("names") or {}
        if nm.get("status") == "approved" and nm.get("source"):
            about.append(f"Track names: suggested from {nm.get('release', '')} on {nm['source']}"
                         + (f" ({nm['url']})" if nm.get("url") else "") + (f", {nm['licence']}" if nm.get("licence") else ""))
        if idx.get("credits"):
            about += ["", idx["credits"]]
        z.writestr(f"{game}/About this soundtrack.txt", "\n".join(about) + "\n")
    from urllib.parse import quote
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(game)}.zip",
                             "Cache-Control": "private, no-store"})


@router.get("/games/{gid}/files/{name}")
def file(gid: int, name: str, user=Depends(require_user)):
    _visible_game(gid)
    f = _folder(gid)
    p = f / name
    if "/" in name or "\\" in name or p.suffix.lower() not in MUSIC_EXT or not p.is_file():
        raise HTTPException(404, "No such track")
    return FileResponse(p, headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ playlists, favorites, plays
from pydantic import BaseModel  # noqa: E402


class Item(BaseModel):
    gid: int
    file: str
    track: int = 0


class ListIn(BaseModel):
    name: str = ""
    items: list[Item] | None = None


def _clean_items(items: list[Item]) -> list[dict]:
    return [{"gid": i.gid, "file": i.file[:200], "track": i.track} for i in items[:2000]]


def _lists(uid: int) -> list[dict]:
    rows = db.q("SELECT id, name, kind, items, updated FROM soundtest_lists WHERE user_id=? ORDER BY kind='fav' DESC, updated DESC", (uid,))
    for r in rows:
        r["items"] = json.loads(r["items"])
    if not any(r["kind"] == "fav" for r in rows):
        now = int(time.time())
        try:
            cur = db.run("INSERT INTO soundtest_lists (user_id, name, kind, items, created, updated) VALUES (?, 'Favorites', 'fav', '[]', ?, ?)", (uid, now, now))
        except sqlite3.IntegrityError:   # service accounts (boot test) aren't real users: nothing is kept
            return [{"id": 0, "name": "Favorites", "kind": "fav", "items": [], "updated": now}]
        rows.insert(0, {"id": cur.lastrowid, "name": "Favorites", "kind": "fav", "items": [], "updated": now})
    return rows


@router.get("/lists")
def get_lists(user=Depends(require_user)):
    return {"lists": _lists(user["id"])}


@router.post("/lists")
def new_list(body: ListIn, user=Depends(require_user)):
    name = (body.name or "").strip()[:60] or "New playlist"
    if db.q1("SELECT COUNT(*) n FROM soundtest_lists WHERE user_id=?", (user["id"],))["n"] >= 200:
        raise HTTPException(400, "That's a lot of playlists: delete one first.")
    now = int(time.time())
    items = _clean_items(body.items or [])
    cur = db.run("INSERT INTO soundtest_lists (user_id, name, kind, items, created, updated) VALUES (?, ?, 'list', ?, ?, ?)",
                 (user["id"], name, json.dumps(items), now, now))
    return {"id": cur.lastrowid, "name": name, "kind": "list", "items": items, "updated": now}


@router.put("/lists/{lid}")
def put_list(lid: int, body: ListIn, user=Depends(require_user)):
    r = db.q1("SELECT * FROM soundtest_lists WHERE id=? AND user_id=?", (lid, user["id"]))
    if not r:
        raise HTTPException(404, "No such playlist")
    name = r["name"] if r["kind"] == "fav" or not body.name.strip() else body.name.strip()[:60]
    items = _clean_items(body.items) if body.items is not None else json.loads(r["items"])
    db.run("UPDATE soundtest_lists SET name=?, items=?, updated=? WHERE id=?", (name, json.dumps(items), int(time.time()), lid))
    return {"id": lid, "name": name, "kind": r["kind"], "items": items}


@router.delete("/lists/{lid}")
def del_list(lid: int, user=Depends(require_user)):
    db.run("DELETE FROM soundtest_lists WHERE id=? AND user_id=? AND kind!='fav'", (lid, user["id"]))
    return {"ok": True}


class PlayIn(BaseModel):
    gid: int
    file: str
    track: int = 0
    skipped: bool = False


@router.post("/plays")
def post_play(body: PlayIn, user=Depends(require_user)):
    if not (_folder(body.gid) / "index.json").exists():
        raise HTTPException(404, "No such track")
    try:
        _record_play(user["id"], body)
    except sqlite3.IntegrityError:   # service accounts aren't real users
        pass
    return {"ok": True}


def _record_play(uid: int, body: "PlayIn"):
    db.run("""INSERT INTO soundtest_plays (user_id, game_id, file, track, plays, skips, last) VALUES (?, ?, ?, ?, ?, ?, ?)
              ON CONFLICT (user_id, game_id, file, track) DO UPDATE SET plays=plays+excluded.plays, skips=skips+excluded.skips, last=excluded.last""",
           (uid, body.gid, body.file[:200], body.track, 0 if body.skipped else 1, 1 if body.skipped else 0, int(time.time())))


@router.get("/discover")
def discover(user=Depends(require_user)):
    """Signals for the Discover tab: your most-played tracks and games, and what the whole
    server plays most (counts only, never who)."""
    mine = db.q("SELECT game_id gid, file, track, plays, skips FROM soundtest_plays WHERE user_id=? ORDER BY plays DESC, last DESC LIMIT 60", (user["id"],))
    server = db.q("SELECT game_id gid, file, track, SUM(plays) plays, COUNT(DISTINCT user_id) people FROM soundtest_plays"
                  " GROUP BY game_id, file, track HAVING plays > 0 ORDER BY people DESC, plays DESC LIMIT 60")
    recent = db.q("SELECT game_id gid, MAX(last) last FROM soundtest_plays WHERE user_id=? GROUP BY game_id ORDER BY last DESC LIMIT 16", (user["id"],))
    return {"mine": mine, "server": server, "recent": recent}


# ------------------------------------------------------------------ search and radio
_cache: dict[int, tuple[float, dict]] = {}


def _all() -> list[tuple[dict, dict]]:
    """(game row, index) for every soundtrack of a visible game; indexes cached by mtime."""
    from .api_library import _enabled
    if not ROOT.exists():
        return []
    ids = {}
    for p in ROOT.iterdir():
        ip = p / "index.json"
        if (g := _gid(p)) is not None and ip.exists():
            ids[g] = ip.stat().st_mtime
    if not ids:
        return []
    en = _enabled()
    pos = [i for i in ids if i > 0]
    rows = db.q(f"SELECT id, system_id, title, cover, year, genre, developer, series FROM games WHERE id IN ({','.join('?' * len(pos))})", pos) if pos else []
    rows += _albums(list(ids))
    out = []
    for g in rows:
        if g["system_id"] not in en and not g.get("album"):
            continue
        hit = _cache.get(g["id"])
        if not hit or hit[0] != ids[g["id"]]:
            idx = index_for(g["id"]) or {"tracks": [], "composers": []}
            hit = _cache[g["id"]] = (ids[g["id"]], idx)
        out.append((g, hit[1]))
    return out


def _track(g: dict, t: dict) -> dict:
    return {"unplayable": t.get("unplayable"), "gid": g["id"], "file": t["file"], "track": t.get("track", 0), "song": t.get("song", ""), "game": g["title"],
            "system": g["system_id"], "author": t.get("author", ""), "length": t.get("length", 0), "cover": g.get("cover")}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


@router.get("/search")
def search(q: str = "", user=Depends(require_user)):
    words = _norm(q).split()
    if not words:
        return {"tracks": [], "games": []}
    tracks, games = [], []
    for g, idx in _all():
        gtext = _norm(f"{g['title']} {g['system_id']} {' '.join(idx.get('composers', []))}")
        if all(w in gtext for w in words):
            games.append({"id": g["id"], "title": g["title"], "system_id": g["system_id"], "cover": g["cover"], "tracks": len(idx["tracks"])})
        for t in idx["tracks"]:
            text = _norm(f"{t.get('song', '')} {t.get('song_jp', '')} {t.get('author', '')} {g['title']}")
            if all(w in text for w in words):
                # tracks whose own title matches rank first
                own = all(w in _norm(t.get("song", "")) for w in words)
                tracks.append((0 if own else 1, _track(g, t)))
    tracks.sort(key=lambda x: (x[0], x[1]["game"].lower()))
    games.sort(key=lambda x: x["title"].lower())
    return {"tracks": [t for _, t in tracks[:200]], "games": games[:60]}


_ROMAN = r"(?:\s+(?:[ivx]+|\d+))+$"


def series_key(g: dict) -> str:
    """'Castlevania' for Castlevania II: Simon's Quest, Super Castlevania IV, Castlevania: Bloodlines."""
    if g.get("series"):
        return _norm(g["series"])
    t = _norm(re.split(r"\s*[:\-–(\[]\s*", g["title"])[0])
    t = re.sub(_ROMAN, "", t)
    short = re.sub(r"^(?:super|new|the|neo|ultra)\s+", "", t)
    return (short if len(short) >= 6 else t).strip()   # Super Castlevania IV -> castlevania, Mega Man X stays


def _radio_name(key: str) -> str:
    small = {"the", "of", "and", "a", "an", "in", "on", "to"}
    words = key.split()
    return " ".join(w if i and w in small else w.upper() if re.fullmatch(r"[ivx]+", w) else w.capitalize()
                    for i, w in enumerate(words)) or "Sound Test"


@router.get("/radio")
def radio(gid: int, n: int = 40, exclude: str = "", user=Depends(require_user)):
    """A station built around one game: its own tracks, its series, its composers, then music
    like it (same developer, genre, system). Endless: the player asks again with what it has
    played in `exclude` ("gid|file|track" joined by commas)."""
    import random
    seed = None
    pool = _all()
    for g, idx in pool:
        if g["id"] == gid:
            seed = (g, idx)
    if not seed:
        raise HTTPException(404, "No soundtrack for this game yet")
    sg, sidx = seed
    key = series_key(sg)
    comps = set(sidx.get("composers", []))
    skip = set(x for x in exclude.split(",") if x)
    disliked = {(r["game_id"], r["file"], r["track"]) for r in db.q(
        "SELECT game_id, file, track FROM soundtest_plays WHERE user_id=? AND skips >= 2 AND skips > plays", (user["id"],))}
    weighted = []
    for g, idx in pool:
        same_series = g["id"] == gid or (key and (key in _norm(g["title"]) or series_key(g) == key))
        w = 6.0 if g["id"] == gid else 4.0 if same_series else 0.0
        if comps & set(idx.get("composers", [])):
            w = max(w, 2.5)
        if not w:
            w = (1.2 if g.get("developer") and g["developer"] == sg.get("developer") else 0) \
                + (0.6 if g.get("genre") and g["genre"] == sg.get("genre") else 0) \
                + (0.3 if g["system_id"] == sg["system_id"] else 0) + 0.08
        for t in idx["tracks"]:
            if t.get("unplayable"):
                continue
            k = f"{g['id']}|{t['file']}|{t.get('track', 0)}"
            if k in skip or (g["id"], t["file"], t.get("track", 0)) in disliked:
                continue
            weighted.append((random.random() ** (1.0 / w), g, t))
    weighted.sort(key=lambda x: -x[0])
    picked = weighted[:max(1, min(n, 100))]
    # spread a game's tracks out instead of playing them back to back
    out, last = [], None
    rest = [_track(g, t) for _, g, t in picked]
    while rest:
        i = next((j for j, t in enumerate(rest) if t["gid"] != last), 0)
        t = rest.pop(i)
        out.append(t)
        last = t["gid"]
    return {"name": f"{_radio_name(key)} Radio", "seed": gid, "tracks": out}


# ------------------------------------------------------------------ curators and admins add music
from fastapi import Form, UploadFile  # noqa: E402
import tempfile  # noqa: E402

MAX_UPLOAD = 300 * 1024 * 1024


def _can_manage(u: dict) -> bool:
    return bool(u.get("is_admin")) or (u.get("rank") or "") == "curator"


async def _save_uploads(files: list[UploadFile], td: Path) -> list[Path]:
    paths, size = [], 0
    for i, f in enumerate(files[:MAX_FILES]):
        name = Path(f.filename or f"file{i}").name or f"file{i}"
        p = td / f"{i:03d}_{name}"
        with p.open("wb") as out:
            while chunk := await f.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "That's more than 300 MB: is it really one soundtrack?")
                out.write(chunk)
        # keep the real name for loose files (the index shows it)
        real = td / name if not (td / name).exists() else p
        p.rename(real)
        paths.append(real)
    return paths


@router.post("/games/{gid}/pack")
async def upload_pack(gid: int, files: list[UploadFile], source: str = Form(""), url: str = Form(""), user=Depends(require_user)):
    if not _can_manage(user):
        raise HTTPException(403, "Only curators and admins can add soundtracks")
    _visible_game(gid)
    if url and not re.match(r"^https?://", url):
        raise HTTPException(400, "The pack page should be a web address (https://…)")
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as td:
        paths = await _save_uploads(files, Path(td))
        try:
            r = add_pack(gid, paths, source, url, user.get("username", ""))
        except PackError as e:
            raise HTTPException(400, str(e))
    log.info("soundtrack for %s added by %s (%s tracks)", gid, user.get("username"), r["tracks"])
    return r


@router.post("/albums")
async def upload_album(files: list[UploadFile], title: str = Form(""), system_id: str = Form(""), source: str = Form(""),
                       url: str = Form(""), user=Depends(require_user)):
    """A soundtrack for a game this server doesn't have (a vgmrips pack, say): an album of its own."""
    if not _can_manage(user):
        raise HTTPException(403, "Only curators and admins can add soundtracks")
    if url and not re.match(r"^https?://", url):
        raise HTTPException(400, "The pack page should be a web address (https://…)")
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as td:
        paths = await _save_uploads(files, Path(td))
        try:
            r = add_album(paths, title, system_id, source, url, user.get("username", ""))
        except PackError as e:
            raise HTTPException(400, str(e))
    log.info("album %s added by %s (%s tracks)", r["game"], user.get("username"), r["tracks"])
    return r


@router.delete("/games/{gid}/pack")
def delete_pack(gid: int, user=Depends(require_user)):
    if not _can_manage(user):
        raise HTTPException(403, "Only curators and admins can remove soundtracks")
    shutil.rmtree(_folder(gid), ignore_errors=True)
    _cache.pop(gid, None)
    if gid < 0:
        a = db.q1("SELECT cover FROM soundtest_albums WHERE id=?", (-gid,))
        if a and a["cover"]:
            (MEDIA_DIR / a["cover"]).unlink(missing_ok=True)
        db.run("DELETE FROM soundtest_albums WHERE id=?", (-gid,))
    return {"ok": True}


# ------------------------------------------------------------------ adding a pack
class PackError(Exception):
    pass


MAX_TOTAL = 256 * 1024 * 1024   # everything a pack unpacks to
MAX_FILES = 600


def add_pack(gid: int, src: Path | list[Path], source: str = "", url: str = "", by: str = "") -> dict:
    """Put a game's soundtrack in place (replacing what it had): a zip, a folder, a file, or a
    list of those. Only music, playlists and text are kept."""
    g = db.q1("SELECT id, title FROM games WHERE id=?", (gid,)) if gid > 0 else \
        db.q1("SELECT -id id, title FROM soundtest_albums WHERE id=?", (-gid,))
    if not g:
        raise PackError(f"No game {gid} in the library")
    images: list[tuple[str, bytes]] = []
    dest = _folder(gid)
    tmp = dest.with_name(dest.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    n = 0
    total = 0

    def take(name: str, data: bytes):
        nonlocal n, total
        base = Path(name).name
        ext = Path(base).suffix.lower()
        if gid < 0 and ext in IMAGE_EXT and len(data) <= MAX_FILE and base and not base.startswith("."):
            images.append((base, data))             # an album's cover (a game has its own)
        elif ext in MUSIC_EXT | TEXT_EXT and len(data) <= MAX_FILE and base and not base.startswith("."):
            total += len(data)
            if total > MAX_TOTAL or n >= MAX_FILES:
                raise PackError("That pack is too big for one soundtrack")
            (tmp / base).write_bytes(data)
            n += ext in MUSIC_EXT

    try:
        for one in (src if isinstance(src, list) else [src]):
            if one.is_dir():
                for p in one.rglob("*"):
                    if p.is_file():
                        take(p.name, p.read_bytes())
            elif zipfile.is_zipfile(one):
                with zipfile.ZipFile(one) as z:
                    for i in z.infolist():
                        if not i.is_dir() and i.file_size <= MAX_FILE:
                            take(i.filename, z.read(i))
            else:
                take(one.name, one.read_bytes())
    except PackError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except zipfile.BadZipFile:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PackError("That zip file is damaged")
    if not n:
        shutil.rmtree(tmp)
        raise PackError("No music files found (VGM, VGZ, NSF, NSFe, SPC, GBS, HES, KSS, AY or SAP)")
    (tmp / "pack.json").write_text(json.dumps({"source": source[:40], "url": url[:300], "by": by, "added": int(time.time())}))
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    idx = build_index(dest)
    if gid < 0 and images:
        _album_cover(-gid, images)
    return {"game": g["title"], "files": n, "tracks": len(idx["tracks"]), "gid": gid}


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def _album_cover(aid: int, images: list[tuple[str, bytes]]):
    """The pack's cover picture becomes the album's (the one named like a cover, else the biggest)."""
    pick = next((im for im in images if re.search(r"cover|front|folder|box", im[0], re.I)), None) \
        or max(images, key=lambda im: len(im[1]))
    import io
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(pick[1]))
        im.thumbnail((800, 800))
        rel = f"soundtest-albums/{aid}.webp"
        out = MEDIA_DIR / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(out, "WEBP", quality=88)
    except Exception as e:     # a picture Pillow can't read: the album just has no cover
        log.info("album %s cover not used: %s", aid, e)
        return
    db.run("UPDATE soundtest_albums SET cover=? WHERE id=?", (rel, aid))


# GD3 system names (as vgmrips writes them) -> our system ids
_GD3_SYSTEMS = [
    (r"mega ?drive|genesis", "md"), (r"mega[- ]?cd|sega cd", "segacd"), (r"32x", "32x"),
    (r"master system|mark ?iii", "sms"), (r"game gear", "gg"), (r"sg-?1000", "sg1000"),
    (r"super (nintendo|famicom)|snes", "snes"), (r"famicom disk", "fds"), (r"famicom|nes\b|nintendo entertainment", "nes"),
    (r"game boy color", "gbc"), (r"game boy advance", "gba"), (r"game boy", "gb"),
    (r"pc engine|turbografx|pc-engine", "pce"), (r"neo ?geo pocket", "ngpc"), (r"msx", "msx"),
    (r"x68000", "x68000"), (r"pc-?98", "pc98"), (r"sharp|fm towns", "arcade"),
    (r"arcade|neo ?geo|cps|system \d|naomi|model ?\d", "arcade"), (r"saturn", "saturn"),
    (r"playstation", "psx"), (r"amstrad|cpc", "cpc"), (r"spectrum", "zxs"), (r"commodore 64|c64", "c64"),
]


def gd3_system(name: str) -> str:
    for pat, sid in _GD3_SYSTEMS:
        if re.search(pat, name or "", re.I):
            return sid
    return ""


def add_album(src: list[Path], title: str = "", system_id: str = "", source: str = "", url: str = "", by: str = "") -> dict:
    """A soundtrack for a game the library doesn't have: an album of its own. Its name, system,
    year and maker come from the files' own tags unless given."""
    tags: dict = {}
    for one in src:                              # the first tagged track names the album
        try:
            if zipfile.is_zipfile(one):
                with zipfile.ZipFile(one) as z:
                    for i in z.infolist():
                        if Path(i.filename).suffix.lower() in {".vgm", ".vgz"} and i.file_size <= MAX_FILE:
                            t = (_vgm(z.read(i)) or [{}])[0]
                            if t.get("game"):
                                tags = t
                                break
            elif one.suffix.lower() in {".vgm", ".vgz"}:
                t = (_vgm(one.read_bytes()) or [{}])[0]
                tags = t if t.get("game") else tags
        except Exception:
            pass
        if tags:
            break
    title = (title or tags.get("game") or "").strip()[:200]
    if not title:
        raise PackError("Give the album a name: its files don't say which game it's from")
    system_id = (system_id or gd3_system(tags.get("system", ""))).strip()[:20]
    year = None
    if m := re.search(r"(19|20)\d\d", tags.get("date", "") or ""):
        year = int(m.group(0))
    aid = db.run("INSERT INTO soundtest_albums (title, system_id, year, developer, added_by, added) VALUES (?, ?, ?, ?, ?, ?)",
                 (title, system_id, year, None, by, int(time.time()))).lastrowid
    try:
        return add_pack(-aid, src, source, url, by)
    except Exception:
        db.run("DELETE FROM soundtest_albums WHERE id=?", (aid,))
        raise


def update_pack_meta(gid: int, changes: dict) -> dict:
    """Merge changes into a soundtrack's pack.json and rebuild its index."""
    folder = _folder(gid)
    mp = folder / "pack.json"
    meta = json.loads(mp.read_text()) if mp.exists() else {}
    meta.update(changes)
    mp.write_text(json.dumps(meta, ensure_ascii=False))
    _cache.pop(gid, None)
    return build_index(folder)


def sweep():
    """Drop music whose game left the library."""
    if not ROOT.exists():
        return
    for p in ROOT.iterdir():
        g = _gid(p)
        if g is None:
            continue
        gone = not db.q1("SELECT 1 FROM games WHERE id=?", (g,)) if g > 0 else \
            not db.q1("SELECT 1 FROM soundtest_albums WHERE id=?", (-g,))
        if gone:
            shutil.rmtree(p, ignore_errors=True)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(prog="python -m app.soundtest")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="add a pack (zip, folder or single file) to a game")
    a.add_argument("gid", type=int)
    a.add_argument("src", type=Path)
    a.add_argument("--source", default="")
    a.add_argument("--url", default="")
    r = sub.add_parser("reindex")
    sub.add_parser("sweep")
    args = ap.parse_args()
    if args.cmd == "add":
        try:
            print(json.dumps(add_pack(args.gid, args.src, args.source, args.url, "admin (command line)")))
        except PackError as e:
            raise SystemExit(str(e))
    elif args.cmd == "reindex":
        for p in ROOT.iterdir():
            if _gid(p) is not None:
                build_index(p)
    else:
        sweep()
    sys.exit(0)
