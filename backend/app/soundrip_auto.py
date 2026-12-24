"""Overnight rips: Sound Test's library fills itself while nobody needs the server.

An admin turns it on and says how many rips a night, between which hours (their own time zone,
from the browser), how many people may be playing when one starts, which systems and genres, and
whether well-known games go first. Once every two minutes it looks: on, inside the hours (or "any
time it's quiet"), the night's count not reached, nobody's own rip waiting, no boot test running,
few enough people playing: then it queues the next game without a soundtrack, through the same
queue as a rip asked for by hand (one at a time). A game is tried once: one that failed is not
asked for again, so a game the ripper can't do yet doesn't take every night.

"Well known": how many people rated it on IGDB (the same cache the hidden-gems shelf reads), plus
how often it's been played on this server.
"""
from __future__ import annotations

import datetime
import json
import logging
import threading
import time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import db, soundrip, soundtest
from .auth import require_user
from .systems import BY_ID

log = logging.getLogger("rcade.soundrip")
router = APIRouter(prefix="/api/soundtest/auto", tags=["soundtest"])

KEY, LOG_KEY = "soundrip_auto", "soundrip_auto_log"
BY = "Overnight rips"
DEFAULTS = {"enabled": False, "per_night": 5, "start": 1, "end": 7, "quiet_anytime": False, "max_playing": 0,
            "systems": [], "genres": [], "popular_first": True, "tz": "UTC"}


# The library's genres (70-odd, from several scrapers) in a few groups an admin can pick from.
GENRE_GROUPS = [
    ("Platform", ("platform",)),
    ("Shooters", ("shoot", "gun", "lightgun")),
    ("RPG & Adventure", ("role-playing", "rpg", "adventure", "interactive movie")),
    ("Action", ("action", "beat", "fighting", "run and gun", "maze", "wrestling", "boxing", "breakout", "survival horror")),
    ("Sports & Racing", ("sport", "racing", "football", "basketball", "tennis", "hunting", "pinball")),
    ("Strategy & Simulation", ("strategy", "simulation")),
    ("Puzzle & Board", ("puzzle", "board", "card", "chess", "quiz", "gambling", "thinking", "casual", "party", "mini games", "educational")),
]
OTHER = "Other"
# (matched in the order above: "Action role-playing" is an RPG; shown in this one)
GROUP_NAMES = ["Platform", "Action", "Shooters", "RPG & Adventure", "Sports & Racing", "Strategy & Simulation", "Puzzle & Board", OTHER]


def genre_group(genre: str | None) -> str | None:
    if not genre:
        return None
    g = genre.lower()
    return next((name for name, keys in GENRE_GROUPS if any(k in g for k in keys)), OTHER)


def config() -> dict:
    c = {**DEFAULTS, **(db.get_setting(KEY, {}) or {})}
    c["genres"] = [x for x in c["genres"] if x in GROUP_NAMES]      # (raw genres from before the groups)
    return c


def _tz(c: dict):
    try:
        return ZoneInfo(c.get("tz") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _in_hours(c: dict, now: datetime.datetime) -> bool:
    s, e, h = c["start"], c["end"], now.hour
    return (s <= h < e) if s < e else (h >= s or h < e) if s != e else True


def _night_began(c: dict, now: datetime.datetime) -> float:
    """When tonight's count started: the last time the clock passed the start hour."""
    t = now.replace(hour=c["start"], minute=0, second=0, microsecond=0)
    if t > now:
        t -= datetime.timedelta(days=1)
    return t.timestamp()


def ripper_systems() -> list[str]:
    out = []
    for p in soundrip.PROFILES.values():
        for s in p.get("systems", ()):
            if s not in out:
                out.append(s)
    if any(not p.get("systems") for p in soundrip.PROFILES.values()):
        out.append("arcade")
    out += sorted(s for s in soundrip.ripcd.CD_SYSTEMS if s not in out)     # (CD audio tracks)
    return [s for s in out if s in BY_ID]


def _playing() -> int:
    try:
        from .lobby import hub
        online = {c.user["id"] for c in hub.conns}
        return sum(1 for uid in online if (hub.activity.get(uid) or {}).get("game_id"))
    except Exception:
        return 0


def _log() -> list[dict]:
    return db.get_setting(LOG_KEY, []) or []


_STARTED = time.time()


def _settle_log() -> list[dict]:
    """Fill in how the rips it asked for went."""
    lg, changed = _log(), False
    for e in lg:
        if e.get("result"):
            continue
        j = soundrip.status(e["gid"])
        if j and j.get("state") in ("done", "error"):
            e["result"] = "ok" if j["state"] == "done" else "failed"
            e["note"] = (j.get("step") or "")[:200]
            changed = True
        elif not j and e["at"] < _STARTED and ((soundtest.index_for(e["gid"]) or {}).get("pack") or {}).get("rip", {}).get("ripped", 0) >= e["at"]:
            # (it finished just before the server restarted)
            e["result"], e["note"], changed = "ok", "Ripped", True
        elif not j and e["at"] < _STARTED:
            # the server restarted mid-rip: it goes back in line (see tried())
            e["result"], e["note"], changed = "interrupted", "The server restarted during the rip", True
    if changed:
        db.set_setting(LOG_KEY, lg[-300:])
    return lg


def tried(lg: list[dict]) -> set:
    """Games not to ask for again: each tried once, except a rip a restart cut short (up to 3 times)."""
    cut: dict[int, int] = {}
    for e in lg:
        if e.get("result") == "interrupted":
            cut[e["gid"]] = cut.get(e["gid"], 0) + 1
    return {e["gid"] for e in lg if e.get("result") != "interrupted"} | {g for g, n in cut.items() if n >= 3}


def _counts(e: dict) -> bool:
    """Whether a rip uses up one of the night's: not one a restart cut short, and not a disc found to
    have no CD audio (most PlayStation games: a quick look, not a rip)."""
    return e.get("result") != "interrupted" and not (e.get("note") or "").startswith("This disc has no CD audio")


def _with_music() -> set[int]:
    """Games with a soundtrack: one look at Sound Test's folder."""
    try:
        return {int(p.name) for p in soundtest.ROOT.iterdir() if p.name.isdigit() and (p / "index.json").exists()}
    except OSError:
        return set()


_pop_cache: dict = {"at": 0.0, "v": None}


def _popularity() -> tuple[dict[int, float], dict[int, int]]:
    """Each game's popularity, and its IGDB entry (regional copies share one); worked out at most
    every 10 minutes (it reads the whole IGDB cache)."""
    if _pop_cache["v"] and time.time() - _pop_cache["at"] < 600:
        return _pop_cache["v"]
    _pop_cache.update(at=time.time(), v=_popularity_now())
    return _pop_cache["v"]


def _popularity_now() -> tuple[dict[int, float], dict[int, int]]:
    pop: dict[int, float] = {}
    entry: dict[int, int] = {}
    for r in db.q("SELECT b.game_id, b.igdb_id, i.data FROM beat_times b JOIN igdb_games i ON i.igdb_id=b.igdb_id"):
        entry[r["game_id"]] = r["igdb_id"]
        try:
            pop[r["game_id"]] = float(json.loads(r["data"]).get("rating_count") or 0)
        except (TypeError, ValueError):
            pass
    for r in db.q("SELECT game_id, SUM(launches) n, COUNT(*) p FROM play_stats GROUP BY game_id"):
        pop[r["game_id"]] = pop.get(r["game_id"], 0) + 5 * r["p"] + r["n"]
    return pop, entry


def candidates(c: dict, limit: int = 1) -> list[dict]:
    """The next games to rip, best first."""
    systems = [s for s in (c["systems"] or ripper_systems()) if s in ripper_systems()]
    if not systems:
        return []
    tried_ = tried(_log())
    q = f"SELECT id, title, system_id, file_name, genre FROM games WHERE dup_of IS NULL AND system_id IN ({','.join('?' * len(systems))})"
    want = set(c["genres"])
    music = _with_music()
    rows = [dict(r) for r in db.q(q, tuple(systems)) if r["id"] not in tried_ and r["id"] not in music
            and (not want or genre_group(r["genre"]) in want)]
    if c["popular_first"]:
        pop, entry = _popularity()
        rows.sort(key=lambda r: (-pop.get(r["id"], 0), r["title"].lower()))
        # another region's copy of a game (usually the same music) waits until every game's first one:
        # also when that first one already has a soundtrack
        have = {entry[i] for i in entry if i in tried_ or i in music}
        seen: set = set()
        first, later = [], []
        for r in rows:
            e = entry.get(r["id"])
            (later if e and (e in seen or e in have) else first).append(r)
            if e:
                seen.add(e)
        rows = first + later
    else:
        rows.sort(key=lambda r: r["title"].lower())
    out = []
    for r in rows[:4000]:
        if not soundrip.support(r)["ok"]:
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def state() -> dict:
    c = config()
    now = datetime.datetime.now(_tz(c))
    lg = _log()
    tonight = sum(1 for e in lg if _counts(e) and e["at"] >= _night_began(c, now))
    return {"tonight": tonight, "in_hours": _in_hours(c, now), "playing": _playing(), "now": now.strftime("%H:%M")}


def tick() -> str | None:
    """One look: queue a rip if it's time. Returns why not (for the panel), or None when one was queued."""
    c = config()
    _settle_log()
    if not c["enabled"]:
        return "off"
    now = datetime.datetime.now(_tz(c))
    if not (_in_hours(c, now) or c["quiet_anytime"]):
        return "outside the hours"
    lg = _log()
    if sum(1 for e in lg if _counts(e) and e["at"] >= _night_began(c, now)) >= c["per_night"]:
        return "tonight's rips are done"
    if soundrip.active():
        return "a rip is running"
    if db.q1("SELECT 1 FROM boot_runs WHERE finished_at IS NULL"):
        return "a boot test is running"
    if _playing() > c["max_playing"]:
        return "people are playing"
    nxt = candidates(c)
    if not nxt:
        return "nothing left to rip"
    g = nxt[0]
    soundrip.start(g["id"], BY)
    lg.append({"gid": g["id"], "title": g["title"], "system_id": g["system_id"], "at": int(time.time())})
    db.set_setting(LOG_KEY, lg[-300:])
    log.info("overnight rip: %s (%s)", g["title"], g["id"])
    return None


_last_why = {"why": "", "at": 0}


def _loop():
    time.sleep(90)       # (let the server finish starting)
    while True:
        try:
            why = tick()
            _last_why.update(why=why or "queued a rip", at=int(time.time()))
        except Exception:
            log.exception("overnight rips")
        time.sleep(120)


_thread: threading.Thread | None = None


def start_background():
    global _thread
    # (a rip the last run of the server didn't finish left its work folder: nothing is running now)
    import shutil
    for d in soundrip.DATA_DIR.glob("rip-*"):
        shutil.rmtree(d, ignore_errors=True)
    if not _thread:
        # (MAME's list of arcade games, which the first look at an arcade game waits for)
        threading.Thread(target=soundrip._mame_info, daemon=True, name="mame-lists").start()
        _thread = threading.Thread(target=_loop, daemon=True, name="soundrip-auto")
        _thread.start()


# ------------------------------------------------------------------ API
def _admin(user):
    if not user.get("is_admin"):
        raise HTTPException(403, "Admins only")


@router.get("")
def get_auto(user=Depends(require_user)):
    _admin(user)
    c = config()
    sys_ids = ripper_systems()
    have = _with_music()
    counts = {r["system_id"]: (r["n"], r["ids"]) for r in db.q(
        f"SELECT system_id, COUNT(*) n, GROUP_CONCAT(id) ids FROM games WHERE dup_of IS NULL AND system_id IN ({','.join('?' * len(sys_ids))}) GROUP BY system_id",
        tuple(sys_ids))}
    systems = []
    for s in sys_ids:
        n, ids = counts.get(s, (0, ""))
        done = sum(1 for i in (ids or "").split(",") if i and int(i) in have)
        systems.append({"id": s, "name": BY_ID[s].name, "games": n, "with_music": done})
    per: dict[str, int] = {}
    for r in db.q(f"SELECT genre, COUNT(*) n FROM games WHERE dup_of IS NULL AND genre IS NOT NULL AND genre != '' AND system_id IN ({','.join('?' * len(sys_ids))}) GROUP BY genre",
                  tuple(sys_ids)):
        grp = genre_group(r["genre"])
        per[grp] = per.get(grp, 0) + r["n"]
    genres = [{"name": n, "games": per[n]} for n in GROUP_NAMES if per.get(n)]
    lg = _settle_log()
    return {"config": c, "systems": [s for s in systems if s["games"]], "genres": genres, "state": state(),
            "why": _last_why,
            "recent": list(reversed(lg[-15:])), "tried": len(lg)}


class AutoIn(BaseModel):
    enabled: bool | None = None
    per_night: int | None = None
    start: int | None = None
    end: int | None = None
    quiet_anytime: bool | None = None
    max_playing: int | None = None
    systems: list[str] | None = None
    genres: list[str] | None = None
    popular_first: bool | None = None
    tz: str | None = None


@router.get("/next")
def get_next(user=Depends(require_user)):
    """The next games it would rip (asked for apart: the panel shows the rest first)."""
    _admin(user)
    return {"next": [{k: g[k] for k in ("id", "title", "system_id")} for g in candidates(config(), 5)]}


@router.put("")
def put_auto(body: AutoIn, user=Depends(require_user)):
    _admin(user)
    c = config()
    for k, v in body.model_dump(exclude_none=True).items():
        c[k] = v
    c["per_night"] = max(1, min(100, int(c["per_night"])))
    c["start"], c["end"] = max(0, min(23, int(c["start"]))), max(0, min(23, int(c["end"])))
    c["max_playing"] = max(0, min(100, int(c["max_playing"])))
    c["systems"] = [s for s in c["systems"] if s in BY_ID][:100]
    c["genres"] = [g for g in c["genres"] if g in GROUP_NAMES]
    try:
        ZoneInfo(c["tz"])
    except Exception:
        c["tz"] = "UTC"
    db.set_setting(KEY, c)
    return get_auto(user)


@router.post("/forget")
def forget_tried(user=Depends(require_user)):
    """Try the games that failed before again (after a ripper update, say)."""
    _admin(user)
    db.set_setting(LOG_KEY, [e for e in _log() if e.get("result") == "ok"])
    return get_auto(user)
