"""Library browsing, per-user data, and everything the player needs."""
from __future__ import annotations

import hashlib
import logging
import json
import posixpath
import shutil
import tarfile
import threading
import urllib.request
import re
import time

from starlette.concurrency import run_in_threadpool
import urllib.parse
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .cores import NATIVE_SYNC_TODO, certified, lockstep_game, lockstep_system, rollback_core, rollback_game, version as cores_version, link_family, state_portable, state_shared
from .completeness import completeness
from . import bios, db, psp, ra, saves, trees, zipstream
from .auth import require_user
from .config import DATA_DIR, USER_DIR
from .storage import LocalSource, get_source
from .systems import BY_ID, SYSTEMS, base_id
from .completeness import SKIP as COMPLETENESS_SKIP

router = APIRouter(prefix="/api")
log = logging.getLogger("rcade.library")

LIST_COLS = ("g.id, g.system_id, g.title, g.sort_title, g.cover, g.snap, g.year, g.genre, g.players, g.region, "
             "g.developer, g.publisher, g.board, g.series, g.famous, g.aka")


DEFAULT_STUN = ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"]


def ice_servers() -> list[dict]:
    """WebRTC connection helpers for multiplayer: STUN finds a direct route,
    TURN relays when a direct route is impossible."""
    cfg = db.get_setting("ice", {}) or {}
    stun = [u.strip() for u in (cfg.get("stun") or "\n".join(DEFAULT_STUN)).splitlines() if u.strip()]
    out = [{"urls": stun}] if stun else []
    if cfg.get("turn_url"):
        out.append({"urls": [u.strip() for u in cfg["turn_url"].split(",") if u.strip()],
                    "username": cfg.get("turn_user", ""), "credential": cfg.get("turn_pass", "")})
    return out


def _hide_dups() -> bool:
    return db.get_setting("hide_duplicates", True)


def _enabled() -> list[str]:
    # A system that was enabled and later shelved (available=False) stays hidden.
    return [i for i in db.get_setting("enabled_systems", []) or [] if i in BY_ID and BY_ID[i].available]


def show_all() -> bool:
    return db.get_setting("show_all_systems", True) is not False


def _listed() -> list[str]:
    """Systems in the sidebar: those with games, and (unless an admin turned it
    off) every other playable one, empty, so people can see what's missing
    and contribute it."""
    en = _enabled()
    if not show_all():
        return en
    # a system an admin switched off (it has folders) stays hidden; never-set-up ones are listed
    mapped = {r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM folders")}
    return en + [s.id for s in SYSTEMS if s.available and s.id not in en and s.id not in mapped]


def _game(gid: int) -> dict:
    g = db.q1("SELECT * FROM games WHERE id=?", (gid,))
    if not g or g["system_id"] not in _enabled():
        raise HTTPException(404, "Game not found")
    return g


# ---------------------------------------------------------------- browse
_ar_cache: dict[str, tuple[tuple, float]] = {}


def _cover_aspects() -> dict[str, float]:
    """Typical cover shape (width / height) per system: the median of its
    covers, so cards can take the shape of the art instead of a fixed portrait
    box. Image headers are only re-read for systems whose covers changed."""
    from statistics import median
    from PIL import Image
    from .config import MEDIA_DIR
    out = {}
    for r in db.q("SELECT system_id, COUNT(*) n, MAX(cover) m, SUM(LENGTH(cover)) l FROM games"
                  " WHERE cover IS NOT NULL AND dup_of IS NULL GROUP BY system_id"):
        sid, sig = r["system_id"], (r["n"], r["m"], r["l"])
        hit = _ar_cache.get(sid)
        if not hit or hit[0] != sig:
            ars = []
            for c in db.q("SELECT cover FROM games WHERE system_id=? AND cover IS NOT NULL AND dup_of IS NULL", (sid,)):
                try:
                    with Image.open(MEDIA_DIR / c["cover"].split("?")[0]) as im:
                        if im.height:
                            ars.append(im.width / im.height)
                except Exception:
                    pass
            hit = _ar_cache[sid] = (sig, round(median(ars), 3) if ars else 0.75)
        out[sid] = hit[1]
    return out


@router.get("/systems")
def systems(user=Depends(require_user)):
    en = _enabled()
    dup = " WHERE dup_of IS NULL" if _hide_dups() else ""
    counts = {r["system_id"]: r["n"] for r in db.q(f"SELECT system_id, COUNT(*) n FROM games{dup} GROUP BY system_id")}
    ars = _cover_aspects()
    out = []
    for sid in _listed():
        s = BY_ID.get(sid)
        if s and (counts.get(sid) or show_all()):
            out.append({"id": s.id, "name": s.name, "short": s.short, "maker": s.maker, "year": s.year,
                        "games": counts.get(sid, 0) if sid in en else 0,
                        "variant_of": s.variant_of,              # Japan's own version of this system (Super Famicom: "snes")
                        "release_list": sid not in COMPLETENESS_SKIP,   # has an official list: "% complete" and See missing
                        "threads": s.threads, "simd": s.simd, "experimental": s.experimental, "disc": s.disc,
                        # tested, patched core installed: rollback multiplayer + hardcore-safe settings
                        "certified": certified(s.core, s.id),
                        # online in lockstep in the desktop app (cores.LOCKSTEP): a star of its own
                        "lockstep": lockstep_system(s.id),
                        "link": link_family(s.id),              # which link cable its games plug into ("gb", "gba"), if any
                        "bios_missing": bios.missing_required(s.id),
                        # plays only in the desktop app, with this native emulator
                        "desktop": s.desktop, "note": s.note if s.desktop else "",
                        "cover_ar": ars.get(sid, 0.75)})
    # systems being worked on: listed grayed out with the reason, never playable
    for s in SYSTEMS:
        if s.shelved:
            out.append({"id": s.id, "name": s.name, "short": s.short, "maker": s.maker, "year": s.year,
                        "games": counts.get(s.id, 0), "shelved": True, "note": s.note, "threads": s.threads, "simd": s.simd,
                        "experimental": False, "disc": s.disc, "certified": False, "bios_missing": [],
                        "variant_of": s.variant_of, "cover_ar": ars.get(s.id, 0.75)})
    # by maker and age; Japan's own machine right after its western one (Super Famicom under Super Nintendo)
    out.sort(key=lambda s: (s["maker"].lower(), BY_ID[base_id(s["id"])].year, BY_ID[base_id(s["id"])].name, s["id"] != base_id(s["id"])))
    return out


@router.get("/systems/{sid}/completeness")
def system_completeness(sid: str, missing: bool = False, user=Depends(require_user)):
    """How much of the system's official home-region library is here, and
    (with missing=true) which titles aren't. (Japan's own machines: Japan's own releases.)"""
    c = completeness(sid, with_missing=missing)
    if c is None:
        raise HTTPException(404, "No release list for this system.")
    return c


@router.get("/games")
def games(user=Depends(require_user), system: str | None = None, q: str | None = None,
          favorites: bool = False, region: str | None = None, limit: int = 5000, offset: int = 0):
    en = _enabled()
    if not en:
        return []
    where = [f"g.system_id IN ({','.join('?' * len(en))})"]
    args: list = list(en)
    if system:
        where.append("g.system_id=?")
        args.append(system)
    if _hide_dups() and not favorites:
        where.append("g.dup_of IS NULL")
    if region:                                   # "Japan": the Japanese games page
        where.append("g.region LIKE ?")
        args.append(f"%{region}%")
    if q:
        for word in q.split()[:6]:     # (in its title or a name it had elsewhere: Wonder Boy finds Dragon's Curse)
            where.append("(g.title LIKE ? OR g.aka LIKE ?)")
            args += [f"%{word}%", f"%{word}%"]
    join = "LEFT JOIN favorites f ON f.game_id=g.id AND f.user_id=?"
    if favorites:
        join = "JOIN favorites f ON f.game_id=g.id AND f.user_id=?"
    args = [user["id"]] + args
    # g.size and how many people have played each game: the library's Details view
    rows = db.q(f"SELECT {LIST_COLS}, g.size, f.game_id IS NOT NULL fav, p.last_played, p.seconds, COALESCE(c.n, 0) played_by FROM games g {join}"
                f" LEFT JOIN play_stats p ON p.game_id=g.id AND p.user_id={int(user['id'])}"
                f" LEFT JOIN (SELECT game_id, COUNT(*) n FROM play_stats GROUP BY game_id) c ON c.game_id=g.id"
                f" WHERE {' AND '.join(where)} ORDER BY g.sort_title LIMIT ? OFFSET ?",
                (*args, min(limit, 20000), offset))
    return rows


@router.get("/home")
def home(user=Depends(require_user), shuffle: int = 0, desktop: bool = False):
    """Everything the home page shows. Picks are seeded by user and day, so they
    stay put for the day; `shuffle` gives another featured game. `desktop`: the
    page runs in the desktop app, so desktop-only systems join the shelves."""
    en = _enabled()
    if not en:
        return {"recent": [], "favorites": [], "stats": {}, "featured": None, "rows": []}
    uid = int(user["id"])
    ph = ",".join("?" * len(en))
    today = int(time.time()) // 86400
    seed = (uid * 7919 + today * 104729 + shuffle * 15485863) % 2147483647
    # deterministic shuffle: mix the seed in before multiplying, so each user/day gets a different order
    order = f"ORDER BY ((g.id + {seed}) * 1103515245 + 12345) % 2147483647"
    base = f"g.system_id IN ({ph})" + (" AND g.dup_of IS NULL" if _hide_dups() else "")
    # experimental systems stay out of the featured game and discovery shelves (desktop-only ones outside the app)
    exp = [sid for sid in en if BY_ID.get(sid) and (BY_ID[sid].experimental or (BY_ID[sid].desktop and not desktop))]
    if exp:
        base += " AND g.system_id NOT IN (" + ",".join(f"'{sid}'" for sid in exp) + ")"
    played = (f"g.id NOT IN (SELECT game_id FROM play_stats WHERE user_id={uid})"
              f" AND g.id NOT IN (SELECT game_id FROM game_marks WHERE user_id={uid})")

    recent = db.q(f"SELECT {LIST_COLS}, p.last_played, p.seconds, 1 fav_unknown FROM play_stats p JOIN games g ON g.id=p.game_id"
                  f" WHERE p.user_id=? AND g.system_id IN ({ph}) ORDER BY p.last_played DESC LIMIT 20", (uid, *en))
    favs = db.q(f"SELECT {LIST_COLS}, 1 fav FROM favorites f JOIN games g ON g.id=f.game_id"
                f" WHERE f.user_id=? AND g.system_id IN ({ph}) ORDER BY f.added_at DESC LIMIT 40", (uid, *en))

    # featured: an unplayed game with art and a description, preferably in a
    # genre this person plays most (relax if none), with a line on why it's here
    # games marked "played before" / "childhood favorite" count as an hour / three hours of play
    top = [r["genre"] for r in db.q(
        "SELECT genre, SUM(s) s FROM ("
        " SELECT g.genre, p.seconds s FROM play_stats p JOIN games g ON g.id=p.game_id WHERE p.user_id=?"
        " UNION ALL SELECT g.genre, CASE m.kind WHEN 'loved' THEN 10800 ELSE 3600 END FROM game_marks m JOIN games g ON g.id=m.game_id WHERE m.user_id=?"
        ") WHERE genre IS NOT NULL GROUP BY genre ORDER BY s DESC LIMIT 3", (uid, uid))]
    featured = None
    conds = [f"g.snap IS NOT NULL AND g.cover IS NOT NULL AND g.description IS NOT NULL AND {played}",
             f"g.snap IS NOT NULL AND g.cover IS NOT NULL AND {played}", "g.cover IS NOT NULL"]
    if top:
        gq = "g.genre IN (" + ",".join("?" * len(top)) + ")"
        conds.insert(0, f"g.snap IS NOT NULL AND g.cover IS NOT NULL AND g.description IS NOT NULL AND {played} AND {gq}")
    for cond in conds:
        args = tuple(en) + (tuple(top) if "g.genre IN" in cond else ())
        featured = db.q1(f"SELECT {LIST_COLS}, g.description FROM games g WHERE {base} AND {cond} {order} LIMIT 1", args)
        if featured:
            break
    if featured:
        featured["system"] = BY_ID[featured["system_id"]].name if featured["system_id"] in BY_ID else ""
        featured["reason"] = _why(uid, featured, top)
        from . import gameinfo
        info = gameinfo.cached_info_for([featured["id"]]).get(featured["id"])
        note = gameinfo.origin_note(featured, info)
        if note:
            featured["fact"] = f"Did you know? {note}, and came to {featured['system'] or 'this system'} later."
    # discovery rows (the page shows two, rotating daily)
    rows = []
    year = time.gmtime().tm_year
    for age in sorted((25, 30, 35, 40), key=lambda a: (a + today) % 4):
        games_ = db.q(f"SELECT {LIST_COLS} FROM games g WHERE {base} AND g.year=? AND g.cover IS NOT NULL {order} LIMIT 24",
                      (*en, str(year - age)))
        if len(games_) >= 6:
            rows.append({"id": "anniversary", "title": f"Turning {age} this year", "subtitle": f"Released in {year - age}", "games": games_})
            break
    if top:
        gq = " OR ".join("g.genre=?" for _ in top)
        games_ = db.q(f"SELECT {LIST_COLS} FROM games g WHERE {base} AND ({gq}) AND {played} AND g.cover IS NOT NULL {order} LIMIT 24",
                      (*en, *top))
        if len(games_) >= 6:
            rows.append({"id": "genre_picks", "title": "More of what you play", "subtitle": "Unplayed, in genres you enjoy", "games": games_})
    games_ = db.q(f"SELECT {LIST_COLS} FROM games g WHERE {base} AND g.added_at > ? ORDER BY g.added_at DESC LIMIT 24",
                  (*en, int(time.time()) - 30 * 86400))
    if len(games_) >= 4:
        rows.append({"id": "new", "title": "New in your library", "subtitle": "Added in the last 30 days", "games": games_})
    if "arcade" in en:
        games_ = db.q(f"SELECT {LIST_COLS} FROM games g WHERE g.system_id='arcade'"
                      f"{' AND g.dup_of IS NULL' if _hide_dups() else ''} AND g.cover IS NOT NULL {order} LIMIT 24")
        if len(games_) >= 6:
            rows.append({"id": "quick", "title": "Quick pick-up-and-play", "subtitle": "Arcade games: drop a coin, no saves needed", "games": games_})
    rows += _story_rows(base, en, order, played)
    if len(rows) > 3:                     # rotate which three appear
        k = today % len(rows)
        rows = [rows[(k + i) % len(rows)] for i in range(3)]
    # Hidden gems: always on the shelf, and its first tab (not one of the rotating three)
    gems = _hidden_gems(uid, en, seed)
    if len(gems) >= 6:
        rows.insert(0, {"id": "gems", "title": "Hidden gems",
                        "subtitle": "Rated highly on IGDB, played by few: new picks every day", "games": gems})
    # Japanese games, playable in English with live translation: always on the shelf while a
    # translator is set up (not one of the rotating three)
    from . import translate
    if translate.config()["provider"] != "off":
        games_ = db.q(f"SELECT {LIST_COLS} FROM games g WHERE {base} AND g.region LIKE '%Japan%' AND g.cover IS NOT NULL {order} LIMIT 24", en)
        if len(games_) >= 4:
            rows.append({"id": "japan", "title": "Japanese games in English", "subtitle": "Live translation (beta)",
                         "games": games_, "link": "/japanese"})

    # stats
    total = db.q1("SELECT COALESCE(SUM(seconds),0) s, COUNT(*) n FROM play_stats WHERE user_id=?", (uid,))
    log = {r["day"]: r["seconds"] for r in db.q("SELECT day, seconds FROM play_log WHERE user_id=? AND day>?", (uid, today - 7))}
    days = [{"day": d, "seconds": log.get(d, 0)} for d in range(today - 6, today + 1)]
    topsys = db.q1(f"SELECT g.system_id, SUM(p.seconds) s FROM play_stats p JOIN games g ON g.id=p.game_id"
                   f" WHERE p.user_id=? GROUP BY g.system_id ORDER BY s DESC LIMIT 1", (uid,))
    stats = {"seconds": total["s"], "games_played": total["n"], "week": sum(d["seconds"] for d in days), "days": days,
             "favorites": db.q1("SELECT COUNT(*) n FROM favorites WHERE user_id=?", (uid,))["n"],
             "top_system": (BY_ID[topsys["system_id"]].short if topsys and topsys["s"] and topsys["system_id"] in BY_ID else None)}
    return {"recent": recent, "favorites": favs, "stats": stats, "featured": featured, "rows": rows,
            "activity": _activity(en), "sessions": _sessions(en)}


def _story_rows(base: str, en: list[str], order: str, played: str) -> list[dict]:
    """Shelves from the IGDB cache (filled in the background): ports nobody
    knew about and arcade games that came home."""
    from . import gameinfo
    cand = db.q(f"SELECT {LIST_COLS} FROM games g JOIN beat_times b ON b.game_id=g.id JOIN igdb_games i ON i.igdb_id=b.igdb_id"
                f" WHERE {base} AND g.cover IS NOT NULL {order} LIMIT 600", tuple(en))
    info = gameinfo.cached_info_for([c["id"] for c in cand])
    ports, home = [], []
    for c in cand:
        i = info.get(c["id"])
        if not i:
            continue
        o = i.get("origin")
        if c["system_id"] == "arcade":
            pass   # arcade games are the originals
        elif o and gameinfo.on_system(o["id"], "arcade") and gameinfo.origin_note(c, i):
            home.append(c)
        elif o and gameinfo.origin_note(c, i):
            ports.append({**c, "note": gameinfo.origin_note(c, i)})
    out = []
    if len(ports) >= 6:
        out.append({"id": "ports", "title": "Ports you might not know existed", "subtitle": "Games that started life on another system", "games": ports[:24]})
    if len(home) >= 6:
        out.append({"id": "arcade_home", "title": "Arcade games that came home", "subtitle": "Coin-op hits, ported to the consoles", "games": home[:24]})
    return out


# Hidden gems: games IGDB players rate highly but few have rated (a sign few
# played them), from the whole IGDB cache. The pool is worked out at most once
# an hour; each person gets their own order each day.
GEM_RATING, GEM_COUNT = 78, (3, 40)   # rating out of 100; how many IGDB ratings
_gem_pool: dict = {"at": 0.0, "ids": []}


def _gem_ids() -> list[int]:
    if time.time() - _gem_pool["at"] > 3600:
        best: dict[int, tuple] = {}    # one game per IGDB entry (regional copies share one)
        for r in db.q("SELECT b.game_id, b.igdb_id, i.data FROM beat_times b JOIN igdb_games i ON i.igdb_id=b.igdb_id"):
            try:
                d = json.loads(r["data"])
            except (TypeError, ValueError):
                continue
            rating, n = d.get("rating") or 0, d.get("rating_count") or 0
            if rating >= GEM_RATING and GEM_COUNT[0] <= n <= GEM_COUNT[1]:
                best.setdefault(r["igdb_id"], (r["game_id"],))
        _gem_pool.update(at=time.time(), ids=[v[0] for v in best.values()])
    return _gem_pool["ids"]


def _hidden_gems(uid: int, en: list[str], seed: int, limit: int = 24) -> list[dict]:
    ids = _gem_ids()
    if not ids:
        return []
    ph = ",".join("?" * len(en))
    hide = " AND g.dup_of IS NULL" if _hide_dups() else ""
    exp = [sid for sid in en if BY_ID.get(sid) and BY_ID[sid].experimental]
    if exp:
        hide += " AND g.system_id NOT IN (" + ",".join(f"'{sid}'" for sid in exp) + ")"
    rows = db.q(f"SELECT {LIST_COLS} FROM games g JOIN json_each(?) t ON t.value=g.id"
                f" WHERE g.system_id IN ({ph}){hide} AND g.cover IS NOT NULL"
                f" AND g.id NOT IN (SELECT game_id FROM play_stats WHERE user_id={uid})"
                f" AND g.id NOT IN (SELECT game_id FROM game_marks WHERE user_id={uid})"
                f" AND (SELECT COUNT(*) FROM play_stats p WHERE p.game_id=g.id) <= 2"
                f" ORDER BY ((g.id + {seed}) * 1103515245 + 12345) % 2147483647 LIMIT 400", (json.dumps(ids), *en))
    out, per = [], {}
    for g in rows:                     # at most 3 a system, so one big library doesn't fill the row
        if per.get(g["system_id"], 0) < 3:
            per[g["system_id"]] = per.get(g["system_id"], 0) + 1
            out.append(g)
            if len(out) >= limit:
                break
    return out


def _why(uid: int, g: dict, top: list[str]) -> str:
    """One line on why today's pick suits this person, from what they play."""
    dev = (g.get("developer") or "").strip()
    if dev:
        made = db.q1("SELECT g.title FROM play_stats p JOIN games g ON g.id=p.game_id WHERE p.user_id=? AND g.developer=?"
                     " AND g.id<>? ORDER BY p.seconds DESC LIMIT 1", (uid, dev, g["id"]))
        if made:
            return f"From {dev}, the team behind {made['title']}, which you've played."
    if g.get("genre") and g["genre"] in top:
        return f"You play a lot of {g['genre'].lower()} games, and you haven't tried this one yet."
    sys_secs = db.q1("SELECT SUM(p.seconds) s, COUNT(*) n FROM play_stats p JOIN games x ON x.id=p.game_id"
                     " WHERE p.user_id=? AND x.system_id=?", (uid, g["system_id"]))
    name = g.get("system") or "this system"
    if sys_secs and sys_secs["n"]:
        return f"Another {name} game for you: you've played {sys_secs['n']} on it so far."
    try:
        age = time.gmtime().tm_year - int(str(g.get("year") or "")[:4])
        if age > 0 and age % 5 == 0:
            return f"It turns {age} this year."
    except ValueError:
        pass
    total = db.q1("SELECT COUNT(*) n FROM play_stats WHERE user_id=?", (uid,))["n"]
    return f"Something different: you haven't played any {name} games yet." if total else "A good place to start."


def _people() -> dict[int, dict]:
    """Every user's public face, with whether they share their play history."""
    from .lobby import privacy
    out = {}
    for u in db.q("SELECT id, username, avatar, prefs FROM users"):
        out[u["id"]] = {"id": u["id"], "name": u["username"], "avatar": u["avatar"],
                        "shares": privacy(u["prefs"]).get("showActivity", True) is not False}
    return out


def _activity(en: list[str]) -> list[dict]:
    """What people have been playing lately (those who share it)."""
    people = _people()
    ph = ",".join("?" * len(en))
    rows = db.q(f"SELECT p.user_id, p.last_played, p.seconds, g.id, g.title, g.cover, g.system_id FROM play_stats p"
                f" JOIN games g ON g.id=p.game_id WHERE g.system_id IN ({ph}) AND p.last_played IS NOT NULL"
                f" AND p.seconds >= 60 ORDER BY p.last_played DESC LIMIT 80", tuple(en))
    out = []
    for r in rows:
        who = people.get(r["user_id"])
        if not who or not who["shares"]:
            continue
        out.append({"user": {k: who[k] for k in ("id", "name", "avatar")}, "at": r["last_played"], "seconds": r["seconds"],
                    "game": {"id": r["id"], "title": r["title"], "cover": r["cover"], "system_id": r["system_id"],
                             "system": BY_ID[r["system_id"]].short if r["system_id"] in BY_ID else ""}})
        if len(out) >= 12:
            break
    return out


def _sessions(en: list[str]) -> list[dict]:
    """Recent multiplayer sessions; players who don't share their history show as "a player"."""
    from .lobby import live_sessions
    people, live = _people(), live_sessions()
    ph = ",".join("?" * len(en))
    rows = db.q(f"SELECT s.*, g.title, g.cover, g.system_id FROM mp_sessions s JOIN games g ON g.id=s.game_id"
                f" WHERE g.system_id IN ({ph}) AND (s.ended_at IS NULL OR s.ended_at - s.started_at >= 60 OR s.id IN"
                f" ({','.join(str(i) for i in live) or '0'})) ORDER BY s.started_at DESC LIMIT 8", tuple(en))
    out = []
    for r in rows:
        players = []
        for i in json.loads(r["players"] or "[]"):
            p = people.get(i)
            players.append({k: p[k] for k in ("id", "name", "avatar")} if p and p["shares"] else {"id": None, "name": "a player", "avatar": None})
        is_live = r["id"] in live
        out.append({"id": r["id"], "started": r["started_at"], "ended": None if is_live else r["ended_at"], "live": is_live,
                    "rollback": bool(r["sync"]), "players": players,
                    "game": {"id": r["game_id"], "title": r["title"], "cover": r["cover"], "system_id": r["system_id"],
                             "system": BY_ID[r["system_id"]].short if r["system_id"] in BY_ID else ""}})
    return out


@router.get("/games/{gid}")
def game(gid: int, user=Depends(require_user)):
    g = _game(gid)
    s = BY_ID[g["system_id"]]
    stats = db.q1("SELECT seconds, launches, last_played FROM play_stats WHERE user_id=? AND game_id=?", (user["id"], gid))
    fav = db.q1("SELECT 1 FROM favorites WHERE user_id=? AND game_id=?", (user["id"], gid))
    extra = json.loads(g["extra_files"] or "{}")
    return {
        **{k: g[k] for k in ("id", "system_id", "title", "file_name", "size", "region", "matched_name", "cover",
                             "snap", "title_img", "genre", "year", "developer", "publisher", "players", "description")},
        "aka": [n for n in (g["aka"] or "").split("\n") if n],     # the names it had elsewhere (Wikidata)
        "discs": len(extra.get("multi") or []) or None,
        "system": {"id": s.id, "name": s.name, "short": s.short, "core": s.core, "desktop": s.desktop, "threads": s.threads, "simd": s.simd},
        "fav": bool(fav),
        "stats": stats or {"seconds": 0, "launches": 0, "last_played": None},
        "states": _states(user["id"], gid),
        "has_save": bool(db.q1("SELECT 1 FROM saves WHERE user_id=? AND game_id=?", (user["id"], gid))),
        "bios_missing": bios.missing_required(s.id),
    }


# ---------------------------------------------------------------- the story around a game

def _sys_name(sid: str | None) -> str:
    return BY_ID[sid].name if sid in BY_ID else ""


@router.get("/games/{gid}/info")
def game_info(gid: int, user=Depends(require_user)):
    """Where else the game came out, other versions here, where it started,
    Wikipedia facts and port notes, player memories and this player's mark."""
    from . import gameinfo
    g = _game(gid)
    en = set(_enabled())
    k = gameinfo.key(g["title"])
    versions = [v for v in gameinfo.library_by_key().get(k, []) if v["id"] != gid and v["system_id"] in en]
    for v in versions:
        v["system"] = _sys_name(v["system_id"])
    info = gameinfo.igdb_info(g)
    platforms = []
    if info:
        for p in info["platforms"]:
            here = [v["id"] for v in versions if gameinfo.on_system(p["id"], v["system_id"])]
            platforms.append({"name": p["name"], "abbr": p["abbr"], "year": p["year"], "this": gameinfo.on_system(p["id"], g["system_id"]),
                              "game_id": here[0] if here else None})
    wiki = gameinfo.wiki_info(info and info.get("wiki"))
    if wiki and wiki.get("ports"):
        s = BY_ID[g["system_id"]]
        names = [n.lower() for n in (s.name, s.short) if n]
        wiki = {**wiki, "ports": sorted(wiki["ports"], key=lambda p: not any(n in p["heading"].lower() or n in p["text"].lower() for n in names))}
    mark = db.q1("SELECT kind FROM game_marks WHERE user_id=? AND game_id=?", (user["id"], gid))
    mems = db.q("SELECT m.id, m.user_id, m.text, m.created_at, m.game_id, u.username, u.avatar FROM memories m"
                " JOIN users u ON u.id=m.user_id WHERE m.game_key=? ORDER BY m.created_at DESC LIMIT 50", (k,))
    can_mod = bool(user["is_admin"]) or user.get("rank") == "curator"
    return {
        "platforms": platforms, "versions": versions,
        "origin": gameinfo.origin_note(g, info),
        "igdb_url": f"https://www.igdb.com/games/{info['slug']}" if info and info.get("slug") else None,
        "wiki": wiki, "mark": mark["kind"] if mark else None,
        "memories": [{**m, "mine": m["user_id"] == user["id"], "can_delete": m["user_id"] == user["id"] or can_mod,
                      "other_version": m["game_id"] != gid} for m in mems],
    }


class MarkIn(BaseModel):
    kind: str | None = None     # 'played' | 'loved' | None (clear)


@router.put("/games/{gid}/mark")
def set_mark(gid: int, body: MarkIn, user=Depends(require_user)):
    _game(gid)
    if body.kind in ("played", "loved"):
        db.run("INSERT OR REPLACE INTO game_marks(user_id, game_id, kind, created_at) VALUES(?,?,?,?)",
               (user["id"], gid, body.kind, int(time.time())))
    else:
        db.run("DELETE FROM game_marks WHERE user_id=? AND game_id=?", (user["id"], gid))
    return {"mark": body.kind if body.kind in ("played", "loved") else None}


class MemoryIn(BaseModel):
    text: str


@router.post("/games/{gid}/memories")
def add_memory(gid: int, body: MemoryIn, user=Depends(require_user)):
    from . import gameinfo
    g = _game(gid)
    text = " ".join(body.text.split())[:500]
    if len(text) < 3:
        raise HTTPException(400, "Write a little more")
    if db.q1("SELECT COUNT(*) n FROM memories WHERE user_id=? AND created_at>?", (user["id"], int(time.time()) - 3600))["n"] >= 20:
        raise HTTPException(429, "That's a lot of memories for one hour: try again later")
    db.run("INSERT INTO memories(user_id, game_id, game_key, text, created_at) VALUES(?,?,?,?,?)",
           (user["id"], gid, gameinfo.key(g["title"]), text, int(time.time())))
    return game_info(gid, user)["memories"]


@router.delete("/memories/{mid}")
def del_memory(mid: int, user=Depends(require_user)):
    m = db.q1("SELECT user_id FROM memories WHERE id=?", (mid,))
    if not m:
        raise HTTPException(404, "Not found")
    if m["user_id"] != user["id"] and not user["is_admin"] and user.get("rank") != "curator":
        raise HTTPException(403, "Not yours to delete")
    db.run("DELETE FROM memories WHERE id=?", (mid,))
    return {"ok": True}


@router.post("/games/{gid}/favorite")
def fav_add(gid: int, user=Depends(require_user)):
    _game(gid)
    db.run("INSERT OR IGNORE INTO favorites(user_id, game_id, added_at) VALUES(?,?,?)", (user["id"], gid, int(time.time())))
    return {"fav": True}


@router.delete("/games/{gid}/favorite")
def fav_del(gid: int, user=Depends(require_user)):
    db.run("DELETE FROM favorites WHERE user_id=? AND game_id=?", (user["id"], gid))
    return {"fav": False}


# ---------------------------------------------------------------- rom delivery
def _files_of(g: dict) -> list[str]:
    extra = json.loads(g["extra_files"] or "{}")
    return [g["rel_path"]] + list(extra.get("files") or [])


def _folder_src(g: dict):
    f = db.q1("SELECT * FROM folders WHERE id=?", (g["folder_id"],))
    src_row = db.q1("SELECT * FROM sources WHERE id=?", (f["source_id"],))
    return f, get_source(src_row)


# ---- multi-file games -------------------------------------------------------
# Inside the emulator every file gets a short, safe name (cores choke on long
# names full of brackets and commas inside playlists), and cue sheets and
# playlists are rewritten on the fly to point at those names.

TEXT_MAIN = {"cue", "m3u", "ccd", "toc"}
_CUE_FILE = re.compile(r'^(\s*FILE\s+)(?:"([^"]+)"|(\S+))(.*)$', re.I)


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _layout(g: dict) -> dict:
    """{main: name the emulator boots, kind: generated|text|single,
        extern: [(dest, rel)], names: {basename.lower(): dest}}"""
    extra = json.loads(g["extra_files"] or "{}")
    files = list(extra.get("files") or [])
    multi = extra.get("multi")
    main_ext = _ext(g["rel_path"])
    gid = g["id"]
    if multi and main_ext != "m3u":
        kind, main = "generated", f"{gid}.m3u"
        rels = [g["rel_path"]] + files
    elif main_ext == "pkg" and files:
        # a PS3 package's licence (.rap): RPCS3 finds it by its own name (the content id)
        return {"main": g["file_name"], "kind": "single", "names": {},
                "extern": [(posixpath.basename(r), r) for r in files]}
    elif g["system_id"] == "switch" and files:
        # a Switch game's updates and DLC: Eden reads them from the game's folder, by what is
        # inside them (their own names are kept, they're what the player recognises)
        return {"main": g["file_name"], "kind": "single", "names": {},
                "extern": [(posixpath.basename(r), r) for r in files]}
    elif main_ext in TEXT_MAIN and files:
        kind, main = "text", f"{gid}.{main_ext}"
        rels = files
    else:
        return {"main": g["file_name"], "kind": "single", "extern": [], "names": {}}
    extern, names = [], {}
    for i, rel in enumerate(rels):
        e = _ext(rel)
        # a .ccd needs its .img/.sub to share its name
        dest = f"{gid}.{e}" if main_ext == "ccd" and e in ("img", "sub") else f"f{i}.{e}"
        extern.append((dest, rel))
        names[posixpath.basename(rel).lower()] = dest
    return {"main": main, "kind": kind, "extern": extern, "names": names, "multi": multi}


def _rewrite(text: str, ext: str, names: dict) -> str:
    out = []
    for line in text.splitlines():
        if ext == "cue":
            m = _CUE_FILE.match(line)
            if m:
                ref = (m.group(2) or m.group(3)).replace("\\", "/")
                new = names.get(posixpath.basename(ref).lower())
                if new:
                    line = f'{m.group(1)}"{new}"{m.group(4)}'
        elif ext == "m3u" and line.strip() and not line.startswith("#"):
            new = names.get(posixpath.basename(line.strip().replace("\\", "/")).lower())
            if new:
                line = new
        out.append(line)
    return "\n".join(out) + "\n"


def _rom_name(g: dict) -> str:
    return _layout(g)["main"]


def _external_files(g: dict) -> dict[str, str]:
    """Files fetched alongside the booted file, keyed by their path in the emulator."""
    lay = _layout(g)
    return {f"/{dest}": f"/api/games/{g['id']}/file/{i}/{urllib.parse.quote(dest)}"
            for i, (dest, _rel) in enumerate(lay["extern"])}


def _full(folder: dict, rel: str) -> str:
    return posixpath.join(folder["path"], rel) if folder["path"] else rel


def _stream_file(src, rel: str, request: Request, part: tuple[int, int] | None = None):
    """A file, with byte ranges. `part`: (offset, size) of a piece of it, served as a file of its own."""
    headers = {"Cache-Control": "private, max-age=0", "Cross-Origin-Resource-Policy": "same-origin"}
    if isinstance(src, LocalSource) and part is None:
        return FileResponse(src.local_path(rel), headers=headers, media_type="application/octet-stream")
    base, size = part if part else (0, src.size(rel))
    headers["Accept-Ranges"] = "bytes"
    if request.method == "HEAD":
        return Response(headers={**headers, "Content-Length": str(size)})
    # byte ranges: disc games are streamed a piece at a time (player/discStream.js)
    start, end = 0, size - 1
    m = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("range", "").strip())
    if m:
        start = int(m[1])
        end = min(int(m[2]) if m[2] else size - 1, size - 1)
        if start >= size or end < start:
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})

    def gen():
        with src.open(rel) as f:
            if start or base:
                f.seek(base + start)
            left = end - start + 1
            while left > 0 and (chunk := f.read(min(1 << 20, left))):
                left -= len(chunk)
                yield chunk
    if m:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(gen(), status_code=206 if m else 200, media_type="application/octet-stream",
                             headers={**headers, "Content-Length": str(end - start + 1)})


def _text(body: str) -> Response:
    return Response(body.encode(), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/games/{gid}/rom/{name}")
def rom(gid: int, name: str, request: Request, user=Depends(require_user)):
    g = _game(gid)
    folder, src = _folder_src(g)
    lay = _layout(g)
    if lay["kind"] == "generated":
        return _text("".join(lay["names"][posixpath.basename(p).lower()] + "\n" for p in lay["multi"]))
    if lay["kind"] == "text":
        raw = src.read_text(_full(folder, g["rel_path"]))
        return _text(_rewrite(raw, _ext(g["rel_path"]), lay["names"]))
    return _stream_file(src, _full(folder, g["rel_path"]), request)


@router.get("/games/{gid}/file/{idx}/{name}")
def game_file(gid: int, idx: int, name: str, request: Request, user=Depends(require_user)):
    g = _game(gid)
    lay = _layout(g)
    if not 0 <= idx < len(lay["extern"]):
        raise HTTPException(404)
    folder, src = _folder_src(g)
    dest, rel = lay["extern"][idx]
    if _ext(rel) in ("cue", "m3u"):  # discs of a playlist can be cue sheets too
        return _text(_rewrite(src.read_text(_full(folder, rel)), _ext(rel), lay["names"]))
    return _stream_file(src, _full(folder, rel), request)


def _switch_title_id(g: dict) -> str | None:
    """A Switch game's title id (16 hex digits), from its name or its ticket."""
    from . import scanner
    from .storage import Entry
    m = scanner.SWITCH_TID_RE.search(g["file_name"])
    if m:
        return f"{int(m.group(1), 16) & ~0x1FFF:016X}"
    try:
        folder, src = _folder_src(g)
        path = _full(folder, g["rel_path"])
        tid = scanner._switch_tid(src, Entry(name=g["file_name"], path=path, size=g["size"], mtime=g["mtime"], is_dir=False))
    except Exception:
        return None
    return f"{tid & ~0x1FFF:016X}" if tid else None


# ---- folder games (trees.py): the desktop app gets the folder as one tar stream
def _tree_root(g: dict, part: str) -> tuple[object, str, list]:
    """(source, the folder's path in it, its files as the scan listed them)."""
    extra = json.loads(g["extra_files"] or "{}")
    rel = extra.get("tree") if part == "game" else extra.get("update") if part == "update" else None
    if rel is None:
        raise HTTPException(404, "Not a folder game")
    folder, src = _folder_src(g)
    root = _full(folder, rel) if rel else folder["path"]
    if part == "game" and extra.get("pkg"):     # a PS3 package: its files decrypted as they are read
        from . import pkgtree
        src = pkgtree.Source(src, root, extra["pkg"])
    return src, root, trees.game_list(folder["id"], rel, src, root)


@router.get("/games/{gid}/tree/{part}")
def tree_files(gid: int, part: str, user=Depends(require_user)):
    """The files of a folder game (part "game") or of its update ("update"): [[path, size]...]."""
    _src, _root, files = _tree_root(_game(gid), part)
    # (a game inside a plain ISO also knows where each file sits in it: not the app's business)
    return {"files": [[f[0], f[1]] for f in files], "size": sum(f[1] for f in files)}


@router.get("/games/{gid}/tar/{part}")
def tree_tar(gid: int, part: str, start: int = 0, user=Depends(require_user)):
    """Those files as a tar, from file number `start` (an interrupted download goes on from there)."""
    src, root, files = _tree_root(_game(gid), part)
    files = files[max(0, start):]
    size = sum(len(trees.tar_entry_header(f[0], f[1])) + f[1] + (-f[1] % 512) for f in files) + 1024
    return StreamingResponse(trees.tar_stream(src, root, files), media_type="application/x-tar",
                             headers={"Content-Length": str(size), "Cache-Control": "no-store"})


@router.get("/games/{gid}/treefile/{part}/{idx}")
def tree_file(gid: int, part: str, idx: int, request: Request, user=Depends(require_user)):
    """One file of a folder game (number `idx` in its /tree list), with byte ranges: the
    desktop app streams a folder game file by file as the emulator reads it."""
    src, root, files = _tree_root(_game(gid), part)
    if not 0 <= idx < len(files):
        raise HTTPException(404)
    f = files[idx]
    if len(f) > 2:          # a file inside a plain ISO (isotree.py): its bytes there
        return _stream_file(src, root, request, part=(f[2], f[1]))
    return _stream_file(src, posixpath.join(root, f[0]) if root else f[0], request)


router.add_api_route("/games/{gid}/treefile/{part}/{idx}", tree_file, methods=["HEAD"], include_in_schema=False)
router.add_api_route("/games/{gid}/file/{idx}/{name}", game_file, methods=["HEAD"], include_in_schema=False)
router.add_api_route("/games/{gid}/rom/{name}", rom, methods=["HEAD"], include_in_schema=False)


@router.get("/bios/{system_id}.zip")
def bios_zip(system_id: str, request: Request, user=Depends(require_user)):
    if system_id not in BY_ID:
        raise HTTPException(404)
    files = bios.files_for(system_id)
    if not files:
        raise HTTPException(404, "No BIOS files for this system")
    members = [zipstream.Member(name, p.read_bytes()) for name, p in files]
    size = zipstream.total_size(members)
    headers = {"Content-Length": str(size), "Cache-Control": "private, max-age=0"}
    if request.method == "HEAD":
        return Response(headers=headers)
    return StreamingResponse(zipstream.stream(members), media_type="application/zip", headers=headers)


router.add_api_route("/bios/{system_id}.zip", bios_zip, methods=["HEAD"], include_in_schema=False)


# ---------------------------------------------------------------- play session
@router.get("/games/{gid}/presence")
def presence(gid: int, user=Depends(require_user)):
    """What the desktop app shows friends on Discord while this game runs: its name, its
    system, and a public picture of its box (libretro's: never this server's address)."""
    g = _game(gid)
    from .scraper import public_cover
    s = BY_ID[g["system_id"]]
    # the member list's line: "Alundra on Sony PlayStation" (the game first: a long one cuts the system off)
    name = re.sub(r"\s*\(.*?\)", "", s.name).strip()
    if s.maker in ("Arcade", "PC") or name.lower().startswith(s.maker.lower()) or s.maker.lower() in name.lower():
        full = name
    else:
        full = f"{s.maker} {name}"
    line = f"{g['title']} in the arcade" if s.maker == "Arcade" else f"{g['title']} on {full}"
    more = " · ".join(str(x) for x in (g.get("genre"), g.get("year")) if x)
    return {"title": line, "system": more or "via RcadeStation", "cover": public_cover(gid), "game": g["title"], "on": full}


@router.get("/games/{gid}/play")
def play(gid: int, installed: bool = False, lobby: str | None = None, user=Depends(require_user)):
    g = _game(gid)
    s = BY_ID[g["system_id"]]
    prefs = json.loads(user["prefs"] or "{}")
    has_bios = bool(bios.files_for(s.id))
    name = _rom_name(g)
    return {
        "game": {"id": g["id"], "title": g["title"], "system_id": s.id, "cover": g["cover"], "snap": g["snap"], "genre": g["genre"],
                 "region": g["region"],
                 "fav": bool(db.q1("SELECT 1 FROM favorites WHERE user_id=? AND game_id=?", (user["id"], gid)))},
        "system": {"id": s.id, "name": s.name, "short": s.short, "disc": s.disc, "variant_of": s.variant_of},
        "core": s.core,
        "desktop": s.desktop,          # native emulator the desktop app runs ("" = the browser player's core)
        "engine_core": s.engine_core,  # (a desktop system the app's engine runs: its core)
        "threads": s.threads,
        "simd": s.simd,
        "rollback": rollback_game(g["id"]),
        "lockstep": lockstep_game(g["id"]),       # online in lockstep, in the app's engine (cores.LOCKSTEP)
        "state_portable": state_portable(s.core),   # the app's and the browser's states are the same
        "state_shared": state_shared(s.core),       # ... or at least load in each other (save states)
        "native_sync": s.core not in NATIVE_SYNC_TODO,   # online, the app's engine stays in step (else: the browser's core)
        "ejs_path": _ejs_path(user, s.core, installed),
        "rom_url": f"/api/games/{gid}/rom/{urllib.parse.quote(name)}",
        "rom_name": name,
        "external_files": _external_files(g),
        "tree": _tree_info(g),
        "title_id": _switch_title_id(g) if s.id == "switch" else None,   # (where Eden keeps its save)
        "ice_servers": ice_servers(),
        "user_id": user["id"],
        "user_name": user["username"],
        "bios_url": f"/api/bios/{s.id}.zip" if has_bios else None,
        "bios_missing": bios.missing_required(s.id),
        "prefs": prefs,
        "states": _states(user["id"], gid),
        "has_save": bool(db.q1("SELECT 1 FROM saves WHERE user_id=? AND game_id=?", (user["id"], gid))),
        "psp_disc_id": _psp_disc_id(g) if s.id == "psp" else None,
        "host_core_options": _host_core_options(lobby, user["id"], s.id),
    }


def _tree_info(g: dict) -> dict | None:
    """A folder game: the file the emulator boots inside its folder, and its update's folder if any."""
    extra = json.loads(g["extra_files"] or "{}")
    if extra.get("tree") is None:
        return None
    root = extra["tree"]
    if extra.get("pkg"):                  # a PS3 package, as the folder RPCS3 installs it to (pkgtree.py)
        return {"main": f"{extra['iso']}/USRDIR/EBOOT.BIN", "name": posixpath.splitext(posixpath.basename(root))[0] or str(g["id"]),
                "update": False, "serial": extra.get("serial")}
    if extra.get("iso") is not None:      # the folder inside a plain ISO (isotree.py)
        return {"main": "PS3_GAME/USRDIR/EBOOT.BIN", "name": posixpath.splitext(posixpath.basename(root))[0] or str(g["id"]),
                "update": False, "serial": extra.get("serial")}
    return {"main": posixpath.relpath(g["rel_path"], root) if root else g["rel_path"],
            "name": posixpath.basename(root) or str(g["id"]), "update": extra.get("update") is not None,
            "serial": extra.get("serial")}


def _host_core_options(lobby: str | None, uid: int, system_id: str) -> dict | None:
    """A guest in a sync game boots with the host's core options for the system.
    Sent once the game runs, some options (N64's frame rate, CPU timing) only
    apply when the core starts: the guest kept its own, and the two machines
    differed from the first frame (constant repairs, stutter, sound dropouts)."""
    if not lobby:
        return None
    from .lobby import hub
    lb = hub.lobbies.get(lobby)
    if not lb or lb.get("mode") == "link" or uid == lb["host_id"] or uid not in lb["players"]:
        return None
    r = db.q1("SELECT prefs FROM users WHERE id=?", (lb["host_id"],))
    try:
        p = json.loads((r and r["prefs"]) or "{}")
    except ValueError:
        return {}
    return dict(((p.get("systems") or {}).get(system_id) or {}).get("coreOptions") or {})


def _ejs_path(user: dict, core: str, installed: bool = False) -> str:
    """Where the player loads EmulatorJS and the core from. During a core-update
    test the boot test browser gets the candidate build instead (coreupdate.py)."""
    if user.get("boottest") and not installed:
        from . import coreupdate
        if core in coreupdate.under_test():
            return f"/ejsv/{coreupdate.candidate_version(core)}/data/"
    return f"/ejsv/{cores_version()}/data/"


def _psp_disc_id(g: dict) -> str | None:
    """The disc ID that names a PSP game's memory-stick save folders."""
    folder, src = _folder_src(g)
    rel = _full(folder, g["rel_path"])
    return psp.disc_id(src, rel, (g["id"], g["rel_path"], g["size"], g["mtime"]))


class Playtime(BaseModel):
    seconds: int = 0
    launch: bool = False
    # the desktop app's emulators: still playing (launch, heartbeats) or closed. (Apps before
    # 0.2.0-alpha.11 don't say: their heartbeats count as playing, which lapses when they stop.)
    playing: bool | None = None


@router.post("/games/{gid}/playtime")
async def playtime(gid: int, body: Playtime, user=Depends(require_user)):
    from .lobby import hub
    hub.app_playing(user["id"], gid, True if body.playing is None else body.playing)
    return await run_in_threadpool(_playtime, gid, body, user)


def _playtime(gid: int, body: Playtime, user):
    _game(gid)
    secs = max(0, min(body.seconds, 600))  # heartbeats are small; cap abuse
    now = int(time.time())
    db.run("INSERT INTO play_stats(user_id, game_id, seconds, launches, last_played) VALUES(?,?,?,?,?)"
           " ON CONFLICT(user_id, game_id) DO UPDATE SET seconds=seconds+excluded.seconds,"
           " launches=launches+excluded.launches, last_played=excluded.last_played",
           (user["id"], gid, secs, int(body.launch), now))
    if secs:
        db.run("INSERT INTO play_log(user_id, day, seconds) VALUES(?,?,?)"
               " ON CONFLICT(user_id, day) DO UPDATE SET seconds=seconds+excluded.seconds", (user["id"], now // 86400, secs))
    return {"ok": True}


# ---------------------------------------------------------------- saves (battery RAM)
def _udir(uid: int, gid: int):
    d = USER_DIR / str(uid) / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _device(request: Request) -> tuple[str | None, str | None]:
    """The browser a save came from (a random id kept in its localStorage) and its label."""
    did = (request.headers.get("x-device-id") or "")[:64] or None
    name = urllib.parse.unquote(request.headers.get("x-device-name") or "")[:80] or None
    return did, name


@router.get("/games/{gid}/save")
def get_save(gid: int, user=Depends(require_user)):
    row = saves.current(user["id"], gid)
    p = saves.current_file(user["id"], gid)
    if not row or not p:
        raise HTTPException(404, "No save")
    return FileResponse(p, media_type="application/octet-stream",
                        headers={"X-Save-Name": urllib.parse.quote(row["file_name"]), "X-Save-Sha1": row["sha1"],
                                 "X-Save-Rtc": str(row["rtc"] or ""), "Cache-Control": "no-store"})


@router.put("/games/{gid}/save")
async def put_save(gid: int, request: Request, user=Depends(require_user)):
    _game(gid)
    data = await request.body()
    if not data or len(data) > saves.MAX_SIZE:
        raise HTTPException(400, "Bad save size")
    name = urllib.parse.unquote(request.headers.get("x-save-name", "save.srm"))[:255]
    base = (request.headers.get("x-save-base") or "")[:40] or None
    return saves.put(user["id"], gid, data, name, base, *_device(request), saves.rtc_value(request.headers.get("x-save-rtc")))


@router.get("/games/{gid}/save/head")
def save_head(gid: int, request: Request, user=Depends(require_user)):
    """Cheap check a running player makes: did another device save since?"""
    return saves.head(user["id"], gid, _device(request)[0]) or {}


@router.get("/games/{gid}/save/history")
def save_history(gid: int, user=Depends(require_user)):
    _game(gid)
    return saves.history(user["id"], gid)


@router.get("/games/{gid}/save/history/{vid}")
def save_version(gid: int, vid: int, user=Depends(require_user)):
    found = saves.version(user["id"], gid, vid)
    if not found:
        raise HTTPException(404, "That save is no longer kept")
    v, p = found
    stamp = time.strftime("%Y-%m-%d %H%M", time.localtime(v["created_at"]))
    stem, dot, ext = v["file_name"].rpartition(".")
    fname = f"{stem or ext} ({stamp}){dot}{ext if stem else ''}"
    return FileResponse(p, media_type="application/octet-stream", filename=fname, headers={"Cache-Control": "no-store"})


@router.post("/games/{gid}/save/history/{vid}/restore")
def save_restore(gid: int, vid: int, request: Request, user=Depends(require_user)):
    _game(gid)
    out = saves.restore(user["id"], gid, vid, *_device(request))
    if out is None:
        raise HTTPException(404, "That save is no longer kept")
    return out


@router.post("/games/{gid}/save/resolve")
def save_resolve(gid: int, user=Depends(require_user)):
    """Keep the current save after a conflict; the other copy ages out normally."""
    saves.resolve(user["id"], gid)
    return saves.history(user["id"], gid)


# ---------------------------------------------------------------- save states
def _states(uid: int, gid: int) -> list[dict]:
    return db.q("SELECT slot, core, size, created_at, engine FROM states WHERE user_id=? AND game_id=? ORDER BY slot", (uid, gid))


@router.get("/games/{gid}/states")
def list_states(gid: int, user=Depends(require_user)):
    return _states(user["id"], gid)


@router.get("/games/{gid}/states/{slot}")
def get_state(gid: int, slot: int, user=Depends(require_user)):
    p = _udir(user["id"], gid) / f"state{slot}.bin"
    if not p.exists():
        raise HTTPException(404, "Empty slot")
    return FileResponse(p, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.get("/games/{gid}/states/{slot}/shot")
def get_state_shot(gid: int, slot: int, user=Depends(require_user)):
    p = _udir(user["id"], gid) / f"state{slot}.png"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.put("/games/{gid}/states/{slot}")
async def put_state(gid: int, slot: int, request: Request, user=Depends(require_user)):
    g = _game(gid)
    if not 0 <= slot <= 9:
        raise HTTPException(400, "Slot must be 0-9")
    data = await request.body()
    if not data or len(data) > 256 * 1024 * 1024:
        raise HTTPException(400, "Bad state size")
    d = _udir(user["id"], gid)
    (d / f"state{slot}.bin").write_bytes(data)
    # which engine made it: the desktop app's native core says so (only matters where the two
    # engines' states differ, cores.STATE_PORTABLE)
    engine = "native" if request.headers.get("X-State-Engine") == "native" else None
    db.run("INSERT INTO states(user_id, game_id, slot, core, size, created_at, engine) VALUES(?,?,?,?,?,?,?)"
           " ON CONFLICT(user_id, game_id, slot) DO UPDATE SET core=excluded.core, size=excluded.size,"
           " created_at=excluded.created_at, engine=excluded.engine",
           (user["id"], gid, slot, BY_ID[g["system_id"]].core, len(data), int(time.time()), engine))
    return _states(user["id"], gid)


@router.put("/games/{gid}/states/{slot}/shot")
async def put_state_shot(gid: int, slot: int, request: Request, user=Depends(require_user)):
    _game(gid)
    if not 0 <= slot <= 9:
        raise HTTPException(400, "Slot must be 0-9")
    data = await request.body()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(400, "Screenshot too large")
    (_udir(user["id"], gid) / f"state{slot}.png").write_bytes(data)
    return {"ok": True}


@router.delete("/games/{gid}/states/{slot}")
def del_state(gid: int, slot: int, user=Depends(require_user)):
    d = _udir(user["id"], gid)
    for ext in ("bin", "png"):
        (d / f"state{slot}.{ext}").unlink(missing_ok=True)
    db.run("DELETE FROM states WHERE user_id=? AND game_id=? AND slot=?", (user["id"], gid, slot))
    return _states(user["id"], gid)


# ---------------------------------------------------------------- me
# ---------------------------------------------------------------- desktop app
@router.post("/desktop/token")
def desktop_token(request: Request, user=Depends(require_user)):
    """The desktop app's own sign-in, asked for by this site running in the app
    (signed in with its cookie, never with another app token)."""
    from .auth import COOKIE, desktop_token as mint
    if not request.cookies.get(COOKIE):
        raise HTTPException(403, "Sign in on the site first")
    return {"token": mint(user["id"]), "user": user["username"]}


@router.get("/desktop/hello")
def desktop_hello(user=Depends(require_user)):
    """What the desktop app checks its token with: who it is, and the systems here."""
    # pages: what this server's pages offer the app (guide_menu: player/DesktopMenu.svelte,
    # the Guide menu over a game in an emulator program of the app's)
    return {"user": user["username"], "desktop_systems": {s.id: s.desktop for s in SYSTEMS if s.desktop},
            "pages": {"guide_menu": True}}


# The desktop app's downloads. A copy kept on this server (data/desktop/) is served from
# here, so a server can hand out the app without anyone visiting GitHub; otherwise the
# link goes straight to the file in the latest GitHub release.
DESKTOP_DIR = DATA_DIR / "desktop"
# The app isn't offered for download until a solid, stable version is ready
# (frontend/src/lib/desktop.js DESKTOP_AVAILABLE): no list, no files.
DESKTOP_DOWNLOADS = True
RELEASES = "https://github.com/RcadeStation/rcadestation/releases"
DESKTOP_FILES = [   # (os, kind, how a local copy's name ends, its name in a release)
    ("windows", "installer", "-setup.exe", "RcadeStation-Setup-windows-x64.exe"),
    ("windows", "portable", "-windows-x64.zip", "RcadeStation-windows-x64.zip"),
    ("linux", "appimage", ".appimage", "RcadeStation-linux-x86_64.AppImage"),
    ("linux", "deb", ".deb", "RcadeStation-linux-amd64.deb"),
    ("linux", "rpm", ".rpm", "RcadeStation-linux-x86_64.rpm"),
]
_VER = re.compile(r"(\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?)")


def _vkey(name: str):
    """0.2.0-alpha.2 < 0.2.0-alpha.10 < 0.2.0-beta.1 < 0.2.0 (as the app compares, update.rs)."""
    m = _VER.search(name)
    if not m:
        return ()
    core, _, pre = m.group(1).partition("-")
    nums = tuple(int(x) for x in core.split("."))
    if not pre:
        return (nums, 1, ())
    word, _, n = pre.partition(".")
    return (nums, 0, ((word, int(n or 0)),))


@router.get("/desktop/downloads")
def desktop_downloads(user=Depends(require_user)):
    if not DESKTOP_DOWNLOADS:
        raise HTTPException(404, "The desktop app isn't available yet")
    local = [p for p in DESKTOP_DIR.iterdir() if p.is_file() and not p.name.startswith(".")] if DESKTOP_DIR.is_dir() else []
    out = []
    for os_, kind, end, asset in DESKTOP_FILES:
        mine = sorted((p for p in local if p.name.lower().endswith(end)), key=lambda p: _vkey(p.name))
        if mine:
            f = mine[-1]
            m = _VER.search(f.name)
            out.append({"os": os_, "kind": kind, "name": f.name, "size": f.stat().st_size, "version": m.group(1) if m else None,
                        "url": f"/api/desktop/file/{urllib.parse.quote(f.name)}", "here": True, "save_as": download_name(f.name),
                        "sha256": _core_sha(f)})   # (the app checks an update against it)
        else:
            # (this server's own release: GitHub's "latest" leaves out pre-releases)
            from .main import VERSION
            out.append({"os": os_, "kind": kind, "name": asset, "size": None, "version": None,
                        "url": f"{RELEASES}/download/v{VERSION}/{asset}", "here": False})
    return {"files": out, "releases": RELEASES}


@router.get("/desktop/file/{name}")
def desktop_file(name: str, user=Depends(require_user)):
    if not DESKTOP_DOWNLOADS:
        raise HTTPException(404, "The desktop app isn't available yet")
    p = DESKTOP_DIR / name
    if "/" in name or "\\" in name or name.startswith(".") or not p.is_file():
        raise HTTPException(404, "No such download")
    return FileResponse(p, filename=download_name(name), media_type="application/octet-stream")


def download_name(name: str) -> str:
    """The name a download is saved under: without the version (RcadeStation.AppImage), so an
    install, a shortcut or a launcher pointing at it keeps working through updates (the app
    shows its version in a corner, and updates write over the same file)."""
    if name.lower().endswith(".appimage"):
        return "RcadeStation.AppImage"
    out = _VER.sub("", name).replace("--", "-")
    return out


# Native builds of this server's patched cores for the desktop app's engine, one folder per
# platform (data/desktop-cores/linux, .../windows): the same source commits and patches as
# the browser's builds (cores/build_native.sh), so saves and save states are the same in
# both. sources.json beside them records each one's commit. The app lists them, downloads
# the one a game needs and checks it against the hash given here before it loads it.
DESKTOP_CORES = DATA_DIR / "desktop-cores"
_CORE_EXT = {"linux": ".so", "windows": ".dll"}
_core_hashes: dict[str, tuple[float, int, str]] = {}


def _core_sha(p: Path) -> str:
    st = p.stat()
    hit = _core_hashes.get(str(p))
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    _core_hashes[str(p)] = (st.st_mtime, st.st_size, h.hexdigest())
    return h.hexdigest()


# A server set up from a release has none of these at first: the release carries them, one
# file a platform (rcade-desktop-cores-<platform>.tar.gz, made with cores/package_native.sh),
# fetched the first time an app asks for that platform's list (the app waits for it).
_native_fetch = threading.Lock()
_native_failed: dict[str, float] = {}


def _fetch_native_cores(platform: str) -> None:
    ext = _CORE_EXT[platform]
    d = DESKTOP_CORES / platform
    if d.is_dir() and any(d.glob(f"*_libretro{ext}")):
        return
    with _native_fetch:
        if d.is_dir() and any(d.glob(f"*_libretro{ext}")):
            return
        if time.time() - _native_failed.get(platform, 0) < 600:
            return
        from .main import VERSION
        url = f"{RELEASES}/download/v{VERSION}/rcade-desktop-cores-{platform}.tar.gz"
        DESKTOP_CORES.mkdir(parents=True, exist_ok=True)
        tmp = DESKTOP_CORES / f".{platform}.download"
        part = DESKTOP_CORES / f".{platform}.tar.gz"
        try:
            log.info("desktop cores: fetching %s", url)
            req = urllib.request.Request(url, headers={"User-Agent": "RcadeStation"})
            with urllib.request.urlopen(req, timeout=60) as r, part.open("wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir()
            with tarfile.open(part) as t:
                for m in t.getmembers():
                    # (plain files at the top only: cores, their asset zips, sources.json)
                    if not m.isfile() or "/" in m.name.strip("./") or not re.fullmatch(r"[A-Za-z0-9_.-]+", Path(m.name).name):
                        continue
                    src = t.extractfile(m)
                    with (tmp / Path(m.name).name).open("wb") as out:
                        shutil.copyfileobj(src, out)
            if not any(tmp.glob(f"*_libretro{ext}")):
                raise ValueError("no cores in it")
            shutil.rmtree(d, ignore_errors=True)
            tmp.rename(d)
            log.info("desktop cores: %s ready (%d)", platform, len(list(d.glob(f"*_libretro{ext}"))))
        except Exception as e:  # noqa: BLE001 (a network or archive problem: try again later)
            log.warning("desktop cores: couldn't fetch %s: %s", url, e)
            _native_failed[platform] = time.time()
            shutil.rmtree(tmp, ignore_errors=True)
        finally:
            part.unlink(missing_ok=True)


@router.get("/desktop/cores/{platform}")
def desktop_cores(platform: str, user=Depends(require_user)):
    ext = _CORE_EXT.get(platform)
    if ext:
        _fetch_native_cores(platform)
    d = DESKTOP_CORES / platform
    if not ext or not d.is_dir():
        return {"cores": {}}
    try:
        sources = json.loads((d / "sources.json").read_text())
    except (OSError, ValueError):
        sources = {}
    out = {}
    for p in sorted(d.glob(f"*_libretro{ext}")):
        core = p.name[: -len(f"_libretro{ext}")]
        out[core] = {"sha256": _core_sha(p), "size": p.stat().st_size, "source": sources.get(core)}
        # data files a core reads beside its BIOS (Dolphin's Sys folder): one zip, unpacked
        # by the app into the system's folder
        a = d / f"{core}_libretro.assets.zip"
        if a.is_file():
            out[core]["assets"] = {"sha256": _core_sha(a), "size": a.stat().st_size}
    return {"cores": out}


@router.get("/desktop/cores/{platform}/{core}")
def desktop_core_file(platform: str, core: str, user=Depends(require_user)):
    ext = _CORE_EXT.get(platform)
    if not ext or not re.fullmatch(r"[a-z0-9_]+", core):
        raise HTTPException(404, "No such core")
    p = DESKTOP_CORES / platform / f"{core}_libretro{ext}"
    if not p.is_file():
        raise HTTPException(404, "No such core")
    return FileResponse(p, filename=p.name, media_type="application/octet-stream")


@router.get("/desktop/cores/{platform}/{core}/assets")
def desktop_core_assets(platform: str, core: str, user=Depends(require_user)):
    if platform not in _CORE_EXT or not re.fullmatch(r"[a-z0-9_]+", core):
        raise HTTPException(404, "No such core")
    p = DESKTOP_CORES / platform / f"{core}_libretro.assets.zip"
    if not p.is_file():
        raise HTTPException(404, "That core has no data files")
    return FileResponse(p, filename=p.name, media_type="application/zip")


@router.get("/me/prefs")
def get_prefs(user=Depends(require_user)):
    return json.loads(user["prefs"] or "{}")


@router.put("/me/prefs")
async def put_prefs(request: Request, user=Depends(require_user)):
    body = await request.json()
    if not isinstance(body, dict) or len(json.dumps(body)) > 256 * 1024:
        raise HTTPException(400, "Bad preferences")
    db.run("UPDATE users SET prefs=? WHERE id=?", (json.dumps(body), user["id"]))
    from .lobby import hub   # "let others watch my games" shows in the player list right away
    hub.presence_changed()
    return body


# ---------------------------------------------------------------- RetroAchievements (read-only)
class RAIn(BaseModel):
    username: str
    api_key: str


@router.get("/me/ra")
def ra_status(user=Depends(require_user)):
    c = ra.creds(user["id"])
    if not c:
        return {"linked": False}
    try:
        return {"linked": True, "profile": ra.profile(*c)}
    except Exception as e:
        return {"linked": True, "profile": None, "error": str(e)}


@router.put("/me/ra")
def ra_link(body: RAIn, user=Depends(require_user)):
    name, key = body.username.strip(), body.api_key.strip()
    if not name or not key:
        raise HTTPException(400, "Enter your RetroAchievements username and Web API key")
    try:
        prof = ra.profile(name, key)
    except ra.RAError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Couldn't reach RetroAchievements: {e}")
    db.run("UPDATE users SET ra_username=?, ra_api_key=? WHERE id=?", (prof["user"], key, user["id"]))
    return {"linked": True, "profile": prof}


@router.delete("/me/ra")
def ra_unlink(user=Depends(require_user)):
    db.run("UPDATE users SET ra_username=NULL, ra_api_key=NULL WHERE id=?", (user["id"],))
    return {"linked": False}


def _ra_hash(g: dict) -> str | None:
    """The game's RetroAchievements hash (cartridge systems), computed once and kept."""
    if g.get("ra_hash"):
        return g["ra_hash"]
    if not ra.cart_hash(g["system_id"]):
        return None
    folder, src = _folder_src(g)
    try:
        h = ra.hash_game(g, src, _full(folder, g["rel_path"]))
    except Exception as e:
        log.warning("hash failed for %s: %s", g["file_name"], e)
        h = None
    if h:
        db.run("UPDATE games SET ra_hash=? WHERE id=?", (h, g["id"]))
    return h


@router.get("/games/{gid}/beat")
def beat(gid: int, user=Depends(require_user)):
    """How long the game takes to beat (IGDB), plus a HowLongToBeat search link."""
    from . import beat as beat_mod
    g = _game(gid)
    return beat_mod.beat_times(g, user["id"], hasher=lambda: _ra_hash(g))


@router.get("/games/{gid}/achievements")
def achievements(gid: int, user=Depends(require_user)):
    g = _game(gid)
    c = ra.creds(user["id"])
    if not c:
        return {"status": "not_linked"}
    console = ra.console_id(g["system_id"])
    if console is None:
        return {"status": "no_console"}
    h = _ra_hash(g)
    if not h:
        return {"status": "unsupported"}
    try:
        info = ra.hash_index(console, *c).get(h)
        if not info:
            return {"status": "no_match", "hash": h}
        if not info.get("achievements"):
            return {"status": "no_achievements", "hash": h, "game": info}
        return {"status": "ok", "hash": h, **ra.game_progress(info["id"], *c)}
    except ra.RAError as e:
        return {"status": "error", "error": str(e)}
    except Exception as e:
        return {"status": "error", "error": f"Couldn't reach RetroAchievements: {e}"}


@router.get("/ra/media/{path:path}")
def ra_media(path: str, user=Depends(require_user)):
    got = ra.fetch_media("/" + path)
    if not got:
        raise HTTPException(404)
    data, ctype = got
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=604800"})


# ---------------------------------------------------------------- player profiles
@router.get("/users/{uid}/profile")
def user_profile(uid: int, user=Depends(require_user)):
    """Public profile for the player list: totals, most played, recent history."""
    u = db.q1("SELECT id, username, avatar, created_at, last_seen FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "No such player")
    en = _enabled()
    ph = ",".join("?" * len(en)) or "''"
    cols = ("g.id, g.title, g.system_id, g.cover, p.seconds, p.launches, p.last_played")
    base = f"FROM play_stats p JOIN games g ON g.id=p.game_id WHERE p.user_id=? AND g.system_id IN ({ph})"
    totals = db.q1(f"SELECT COALESCE(SUM(p.seconds),0) seconds, COUNT(*) games, COALESCE(SUM(p.launches),0) launches {base}", (uid, *en))
    recent = db.q(f"SELECT {cols} {base} ORDER BY p.last_played DESC LIMIT 15", (uid, *en))
    top = db.q(f"SELECT {cols} {base} AND p.seconds > 0 ORDER BY p.seconds DESC LIMIT 5", (uid, *en))
    favs = db.q1("SELECT COUNT(*) n FROM favorites WHERE user_id=?", (uid,))["n"]
    systems = db.q(f"SELECT g.system_id, SUM(p.seconds) seconds {base} GROUP BY g.system_id ORDER BY seconds DESC LIMIT 3", (uid, *en))
    for r in recent + top:
        s = BY_ID.get(r["system_id"])
        r["system"] = s.short if s else r["system_id"]
    return {**u, "totals": {**totals, "favorites": favs},
            "top_systems": [{"id": r["system_id"], "short": BY_ID[r["system_id"]].short, "seconds": r["seconds"]}
                            for r in systems if r["system_id"] in BY_ID],
            "recent": recent, "top": top}


# ---------------------------------------------------------------- manual artwork
ART_KINDS = {"cover": "Named_Boxarts", "snap": "Named_Snaps", "title_img": "Named_Titles"}


@router.get("/games/{gid}/art/search")
def art_search(gid: int, q: str = "", system: str | None = None, target: str = "cover", user=Depends(require_user)):
    """Search libretro's artwork set for a system by name."""
    from . import scraper
    from .names import norm
    import difflib
    g = _game(gid)
    sid = system if system in BY_ID else g["system_id"]
    kind = ART_KINDS.get(target, "Named_Boxarts")
    repo = BY_ID[sid].thumbs
    names = scraper.thumb_index(repo).get(kind, [])
    query = norm(q or g["title"])
    words = query.split()
    scored = []
    for n in names:
        k = norm(n)
        if not k:
            continue
        hits = sum(w in k.split() for w in words)
        ratio = difflib.SequenceMatcher(None, query, k).quick_ratio()
        if hits or ratio > 0.6:
            scored.append((-(hits / max(1, len(words))) - ratio, n))
    scored.sort()
    out = []
    for _, n in scored[:48]:
        out.append({"name": n, "repo": repo, "kind": kind,
                    "preview": f"/api/art/preview?repo={urllib.parse.quote(repo)}&kind={kind}&name={urllib.parse.quote(n)}"})
    return {"system": sid, "results": out}


@router.get("/art/preview")
def art_preview(repo: str, kind: str, name: str, user=Depends(require_user)):
    from . import scraper
    import hashlib as _h
    from .config import CACHE_DIR
    if kind not in ART_KINDS.values() or repo not in {s.thumbs for s in BY_ID.values()}:
        raise HTTPException(400)
    p = CACHE_DIR / "previews" / (_h.sha1(f"{repo}|{kind}|{name}".encode()).hexdigest() + ".webp")
    if not p.exists():
        data = scraper.fetch_thumb(repo, kind, name)
        if not data or not scraper._save_image(data, p, 300):
            raise HTTPException(404)
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})


class ArtPick(BaseModel):
    repo: str
    kind: str
    name: str
    target: str = "cover"


def _require_admin(user):
    if not user["is_admin"]:
        raise HTTPException(403, "Only admins can change a game's artwork")


def _store_art(g: dict, target: str, data: bytes) -> str:
    from . import scraper
    from .config import MEDIA_DIR
    col = target if target in ART_KINDS else "cover"
    max_h = scraper.KINDS[col][1]
    dest = MEDIA_DIR / g["system_id"] / f"{g['id']}_{col}.webp"
    if not scraper._save_image(data, dest, max_h):
        raise HTTPException(400, "That isn't an image I can use")
    path = f"{g['system_id']}/{dest.name}?v={int(time.time())}"
    db.run(f"UPDATE games SET {col}=? WHERE id=?", (path, g["id"]))
    return path


@router.post("/games/{gid}/art")
def art_pick(gid: int, body: ArtPick, user=Depends(require_user)):
    from . import scraper
    _require_admin(user)
    g = _game(gid)
    if body.kind not in ART_KINDS.values() or body.repo not in {s.thumbs for s in BY_ID.values()}:
        raise HTTPException(400, "Unknown artwork")
    data = scraper.fetch_thumb(body.repo, body.kind, body.name)
    if not data:
        raise HTTPException(502, "Couldn't download that image; try again")
    path = _store_art(g, body.target, data)
    if body.target == "cover":
        db.run("UPDATE games SET matched_name=COALESCE(matched_name, ?) WHERE id=?", (body.name, gid))
    return {"path": path}


@router.post("/games/{gid}/art/upload")
async def art_upload(gid: int, request: Request, target: str = "cover", user=Depends(require_user)):
    _require_admin(user)
    g = _game(gid)
    data = await request.body()
    if not data or len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "Pick an image up to 15 MB")
    return {"path": _store_art(g, target, data)}
