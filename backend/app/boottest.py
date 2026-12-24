"""Nightly boot tests: every enabled system boots one of its games in a headless
browser, so a broken core shows up here before players find it.

The browser runs in its own optional container (tools/boottest, the
`rcadestation-boottest` service in docker-compose.yml). It asks this server
for a plan about once a minute; when a run is due (nightly at the hour an admin
picked, or right away after "Run now"), the plan lists one game per system.
For each one the runner opens the real player at /player/<id>?boottest=1 and
reports back what happened, with a picture from the core.

The runner proves itself with the secret kept in data/.boottest-token (it
mounts the data folder read-only, like the updater). In the browser that
secret becomes a "bt." session cookie: a read-only visitor that isn't a user
account, so it never shows up in user lists, the lobby or play statistics, and
the server refuses anything it tries to change (see read_only_guard in main.py).

Results:
  pass     the game started, frames advance and the picture isn't blank
  blank    the game runs, but the picture stayed one color the whole time
  stalled  the game started, but its frame counter stopped
  nostart  the emulator runs, but still shows the console's own "nothing loaded"
           screen (insert disk, BASIC's READY) at the end: the game never came up
  fail     the emulator reported an error, or the game never started
  skipped  not tested (a BIOS the system needs is missing)

Besides its one regular game, each system also tries a few random games it
hasn't tested before every night (boot_games), so over time the whole library
gets looked at; the ones that don't start are listed for the admin.

The results are kept for a year, and Settings > Core health charts them.
"""
from __future__ import annotations

import base64
import hmac
import json
import secrets
import shutil
import statistics
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import bios, db
from .auth import require_admin
from .config import DATA_DIR
from .systems import BY_ID, base_id, by_system

TOKEN_FILE = DATA_DIR / ".boottest-token"
SHOT_DIR = DATA_DIR / "boottest"
COOKIE_PREFIX = "bt."
KEEP_SHOTS = 30             # runs whose pictures are kept
KEEP_DAYS = 366             # how long the numbers are kept (the core health charts)
STATUSES = ("pass", "blank", "nostart", "stalled", "fail", "skipped")
DEFAULTS = {"enabled": True, "hour": 4, "games": {}, "extra": 2, "translate": 6, "translate_secs": 180, "translate_always": [],
            "test_llm_url": "", "test_llm_model": ""}
# games a night with the translator: DeepL's free allowance is shared with the players, so few;
# with a local model of the admin's own (Ollama...) translating the trials, as many as a night holds
MAX_TEXT_DEEPL, MAX_TEXT_LOCAL = 15, 40


def max_text(s: dict) -> int:
    return MAX_TEXT_LOCAL if s.get("test_llm_url") and s.get("test_llm_model") else MAX_TEXT_DEEPL


def test_llm() -> dict | None:
    """The local model the nightly trials translate with, if one is set (translate.py)."""
    s = settings()
    if not (s["test_llm_url"] and s["test_llm_model"]):
        return None
    return {"openai_url": s["test_llm_url"], "openai_model": s["test_llm_model"], "openai_key": ""}
TEXT_RUNNER = 6             # runners from 6 on also try the translator (text trials, below)
TEXT_GENRES = r"(?i)rpg|role|adventure|simulation|novel|strategy|text"
MAX_EXTRA = 10
METRIC_RUNNER = 4           # ms_frame is measured differently since runner 4: older numbers don't compare
COMPUTERS = ("c64", "c128", "vic20", "plus4", "pet", "amiga", "zxs", "zx81", "cpc")
STALE_RUN = 3 * 3600        # a run the runner never finished (it restarted) is closed after this

NOSTART = "Still on the console's own start screen: the game didn't load"
# Fingerprints (the runner's fp: 40x30 gray levels as hex) of "nothing loaded" screens
BUILTIN_IDLE: dict[str, list[str]] = json.loads((Path(__file__).parent / "boot_idle.json").read_text())

_runner_seen = {"at": 0, "version": ""}


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS boot_runs (id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL,"
              " finished_at INTEGER, trigger TEXT NOT NULL, cores_version TEXT, systems INTEGER NOT NULL DEFAULT 0,"
              " browser TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS boot_results (run_id INTEGER NOT NULL REFERENCES boot_runs(id) ON DELETE CASCADE,"
              " system_id TEXT NOT NULL, game_id INTEGER, title TEXT, core TEXT, status TEXT NOT NULL,"
              " start_ms INTEGER, fps REAL, frames INTEGER, error TEXT, shot INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL,"
              " PRIMARY KEY (run_id, system_id))")
    # core updates (coreupdate.py): a run may test candidate cores; rollback games also get an exactness check
    # ms_frame: main-thread milliseconds per emulated frame; base_*: the installed core, measured in the same run
    for table, col, typ in (("boot_runs", "candidates", "TEXT"), ("boot_results", "exact", "INTEGER"),
                            ("boot_results", "ms_frame", "REAL"), ("boot_results", "base_ms", "REAL"),
                            ("boot_results", "base_fps", "REAL"), ("boot_results", "fp", "TEXT"),
                            ("boot_runs", "extra", "INTEGER NOT NULL DEFAULT 0")):
        if col not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    # random games from the library: each one's newest result
    c.execute("CREATE TABLE IF NOT EXISTS boot_games (game_id INTEGER PRIMARY KEY, system_id TEXT NOT NULL, run_id INTEGER,"
              " title TEXT, core TEXT, status TEXT NOT NULL, start_ms INTEGER, error TEXT, shot INTEGER NOT NULL DEFAULT 0,"
              " fp TEXT, at INTEGER NOT NULL)")
    # "nothing loaded" screens an admin pointed out, as fingerprints (see the runner's fp)
    c.execute("CREATE TABLE IF NOT EXISTS boot_screens (id INTEGER PRIMARY KEY, system_id TEXT NOT NULL, fp TEXT NOT NULL,"
              " at INTEGER NOT NULL, UNIQUE(system_id, fp))")
    # text trials: a Japanese game played with the translator on, nightly (text_games below)
    c.execute("CREATE TABLE IF NOT EXISTS text_trials (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, game_id INTEGER NOT NULL,"
              " system_id TEXT NOT NULL, title TEXT, at INTEGER NOT NULL, secs INTEGER, reads INTEGER, read_ms INTEGER,"
              " lines INTEGER, asked INTEGER, translated INTEGER, missed INTEGER, error TEXT, shot INTEGER NOT NULL DEFAULT 0)")
    # device benchmarks: an admin's own device playing each system's test game (bench_* below)
    c.execute("CREATE TABLE IF NOT EXISTS device_bench (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, label TEXT NOT NULL,"
              " device TEXT NOT NULL, results TEXT NOT NULL)")


# ---------------------------------------------------------------- the shared secret
def token() -> str:
    """The secret shared with the runner (it reads the same data folder)."""
    try:
        t = TOKEN_FILE.read_text().strip()
        if t:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(t)
    try:
        TOKEN_FILE.chmod(0o644)     # the runner may run as another user
    except OSError:
        pass
    return t


def _check(secret: str | None) -> bool:
    return bool(secret) and hmac.compare_digest(secret.encode(), token().encode())


def session_user(cookie: str) -> dict | None:
    """The read-only visitor the test browser plays as (a "bt.<secret>" cookie)."""
    if not cookie.startswith(COOKIE_PREFIX) or not _check(cookie[len(COOKIE_PREFIX):]):
        return None
    return {"id": 0, "username": "Boot test", "is_admin": 0, "rank": "", "prefs": "{}",
            "ra_username": None, "avatar": None, "boottest": True}


def require_runner(request: Request) -> None:
    if not _check(request.headers.get("x-rcade-token")):
        raise HTTPException(403, "Wrong boot test token")


# ---------------------------------------------------------------- settings and game picks
def settings() -> dict:
    s = {**DEFAULTS, **(db.get_setting("boottest", {}) or {})}
    s["hour"] = max(0, min(23, int(s.get("hour", 4))))
    s["extra"] = max(0, min(MAX_EXTRA, int(s.get("extra") or 0)))
    s["games"] = {k: int(v) for k, v in (s.get("games") or {}).items() if k in BY_ID}
    s["test_llm_url"] = str(s.get("test_llm_url") or "").strip()[:300]
    s["test_llm_model"] = str(s.get("test_llm_model") or "").strip()[:100]
    s["translate"] = max(0, min(max_text(s), int(s.get("translate") or 0)))
    s["translate_secs"] = max(60, min(600, int(s.get("translate_secs") or 180)))
    s["translate_always"] = [int(g) for g in (s.get("translate_always") or []) if str(g).isdigit()][:10]
    return s


def _systems() -> list[str]:
    """Systems that get tested: enabled, playable and holding at least one game."""
    en = [i for i in db.get_setting("enabled_systems", []) or [] if i in BY_ID and BY_ID[i].available and not BY_ID[i].desktop]
    have = {r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games")}
    return [i for i in en if i in have]


def pick(system_id: str, pinned: dict | None = None) -> dict | None:
    """The game a system is tested with: the one an admin pinned, otherwise its
    most played game (people's favorite is the one that matters most), otherwise
    the first by title. Preferred versions (not duplicates) come first."""
    gid = (pinned if pinned is not None else settings()["games"]).get(system_id)
    if gid:
        g = db.q1("SELECT id, title FROM games WHERE id=? AND system_id=?", (gid, system_id))
        if g:
            return {**g, "pinned": True}
    g = db.q1("SELECT g.id, g.title FROM games g LEFT JOIN play_stats p ON p.game_id=g.id WHERE g.system_id=?"
              " GROUP BY g.id ORDER BY g.dup_of IS NOT NULL, COALESCE(SUM(p.seconds), 0) DESC, g.sort_title LIMIT 1",
              (system_id,))
    return {**g, "pinned": False} if g else None


def timeout(system_id: str) -> int:
    """Seconds a game may take to start in the test browser (software rendering, no GPU)."""
    s = BY_ID[system_id]
    if s.id in ("psp", "n64", "saturn", "3do", "pcfx"):
        return 180
    return 120 if (s.disc or s.threads) else 60


def watch(system_id: str) -> int:
    """Seconds to watch a started game. Discs show the console's own start-up
    first, and computers load from a (slow) tape or floppy."""
    s = BY_ID[system_id]
    return 45 if s.disc or s.id in COMPUTERS else 10


def idle_screens(system_id: str) -> list[str]:
    """Fingerprints of the system's "nothing loaded" screens (Japan's own machines: also their
    western system's, the same core with nothing in it)."""
    return by_system(BUILTIN_IDLE, system_id, []) + [r["fp"] for r in db.q(
        "SELECT fp FROM boot_screens WHERE system_id IN (?, ?)", (system_id, base_id(system_id)))]


def _job(sid: str, g: dict) -> dict:
    """What the runner needs to test one game."""
    s = BY_ID[sid]
    return {"system_id": sid, "game_id": g["id"], "title": g["title"], "core": s.core, "timeout": timeout(sid),
            "missing_bios": bios.missing_required(sid), "watch": watch(sid),
            "press": bool(s.disc),          # press Start now and then: past the start-up screen, into the game
            "idle": idle_screens(sid)}


def random_games(system_id: str, n: int, skip: int | None = None) -> list[dict]:
    """Games never tested before, at random; when there are none left, the ones tested longest ago."""
    base = "FROM games g LEFT JOIN boot_games b ON b.game_id=g.id WHERE g.system_id=? AND g.dup_of IS NULL AND g.id<>?"
    got = db.q(f"SELECT g.id, g.title {base} AND b.game_id IS NULL ORDER BY random() LIMIT ?", (system_id, skip or 0, n))
    if len(got) < n:
        got += db.q(f"SELECT g.id, g.title {base} AND b.game_id IS NOT NULL ORDER BY b.at LIMIT ?",
                    (system_id, skip or 0, n - len(got)))
    return got


def text_games(n: int, secs: int, always: list[int] = ()) -> list[dict]:
    """Japanese games to play with the translator on tonight: RPGs and adventures first (they're
    the games people want translated, and the ones full of text), every system once before any twice,
    never tried before first, then the ones tried longest ago. Not the home computers or arcade.
    The admin's own picks (`always`: a game being worked on, whatever its region) come first, each night."""
    ok = [i for i in _systems() if i not in COMPUTERS and i not in ("arcade", "dos", "ps2") and not bios.missing_required(i)]
    if not ok or n <= 0:
        return []
    first = []
    for gid in always:
        g = db.q1("SELECT id, title, system_id FROM games WHERE id=?", (gid,))
        if g and g["system_id"] in BY_ID and len(first) < n:
            first.append({**_job(g["system_id"], g), "secs": secs})
    n -= len(first)
    if n <= 0:
        return first
    marks = ",".join("?" * len(ok))
    rows = db.q(f"SELECT g.id, g.title, g.system_id, g.genre, MAX(t.at) last FROM games g LEFT JOIN text_trials t ON t.game_id=g.id"
                f" WHERE g.system_id IN ({marks}) AND g.dup_of IS NULL AND g.region LIKE '%Japan%' GROUP BY g.id", ok)
    import random
    import re
    random.shuffle(rows)
    rows.sort(key=lambda r: (r["last"] or 0, not re.search(TEXT_GENRES, r["genre"] or "")))
    # every system once first; more games than systems: a second (third...) round in the same order
    out, picked = [], set()
    while len(out) < n and len(picked) < len(rows):
        systems = set()
        for r in rows:
            if r["id"] in picked or r["system_id"] in systems:
                continue
            systems.add(r["system_id"])
            picked.add(r["id"])
            if r["id"] in always:
                continue
            out.append({**_job(r["system_id"], r), "secs": secs})
            if len(out) >= n:
                break
    return first + out


# ---------------------------------------------------------------- scheduling
def _slot(now: float, hour: int) -> float:
    """The latest nightly start time at or before now (server's local time)."""
    t = time.localtime(now)
    slot = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 0, 0, 0, 0, -1))
    return slot if slot <= now else slot - 86400


def _close_stale(now: int, older: int = STALE_RUN) -> None:
    from . import coreupdate
    for r in db.q("SELECT id, trigger FROM boot_runs WHERE finished_at IS NULL AND started_at<=?", (now - older,)):
        db.run("UPDATE boot_runs SET finished_at=? WHERE id=?", (now, r["id"]))
        if r["trigger"] == "candidate":
            coreupdate.abandon(r["id"])


def due(now: float | None = None) -> str | None:
    """Why a run should start now ("manual" / "candidate" / "nightly"), or None."""
    from . import coreupdate
    now = time.time() if now is None else now
    if db.q1("SELECT 1 FROM boot_runs WHERE finished_at IS NULL"):
        return None
    if db.get_setting("boottest_request"):
        return "manual"
    if coreupdate.test_request():
        return "candidate"
    s = settings()
    if not s["enabled"]:
        return None
    last = db.q1("SELECT MAX(started_at) t FROM boot_runs WHERE trigger='nightly'")
    slot = _slot(now, s["hour"])
    # only within a few hours of the slot, so a runner started at noon waits for tonight
    if (last["t"] or 0) < slot and now - slot < 6 * 3600:
        return "nightly"
    return None


def start_run(trigger: str, only: list[str] | None = None, browser: str = "", game_ids: list[int] | None = None) -> dict:
    """game_ids: test just these games again (trigger "games"), not the systems' regular ones."""
    from . import coreupdate
    from .cores import rollback_game, version as cores_version
    now = int(time.time())
    s = settings()
    tested = _systems()
    cand = None
    if trigger == "candidate":
        req = coreupdate.test_request() or {"cores": [], "systems": []}
        cand, only = req["cores"], req["systems"]
    games, extra = [], []
    if game_ids:
        trigger = "games"
        for gid in game_ids:
            g = db.q1("SELECT id, title, system_id FROM games WHERE id=?", (gid,))
            if g and BY_ID.get(g["system_id"]) and BY_ID[g["system_id"]].available:
                extra.append({**_job(g["system_id"], g), "extra": True})
    else:
        for sid in tested if only is None else only:
            if sid not in tested:
                continue
            g = pick(sid, s["games"])
            if not g:
                continue
            job = _job(sid, g)
            games.append({**job, "exact": rollback_game(g["id"]),
                          # core update: also boot the installed core, to compare speed
                          "compare": cand is not None and BY_ID[sid].core in cand})
            # (an older runner would file a random game as the system's own result)
            if trigger == "nightly" and s["extra"] and _runner_version(browser) >= METRIC_RUNNER and not job["missing_bios"]:
                extra += [{**_job(sid, x), "extra": True} for x in random_games(sid, s["extra"], g["id"])]
    with db.tx() as c:
        rid = c.execute("INSERT INTO boot_runs(started_at, trigger, cores_version, systems, browser, candidates, extra)"
                        " VALUES(?,?,?,?,?,?,?)", (now, trigger, cores_version(), len(games), browser[:200],
                                                    json.dumps(cand) if cand is not None else None, len(extra))).lastrowid
    if cand is not None:
        db.set_setting("coreupdate_test", None)
        if not games:            # nothing to boot them with: judged right away (rejected as untested)
            db.run("UPDATE boot_runs SET finished_at=? WHERE id=?", (now, rid))
            coreupdate.judge(rid)
    else:
        db.set_setting("boottest_request", None)
    _prune(now)
    # the translator tried on a few Japanese games, nightly, after the boots
    text = (text_games(s["translate"] or 6, s["translate_secs"], s["translate_always"]) if trigger == "text" else
            text_games(s["translate"], s["translate_secs"], s["translate_always"]) if trigger == "nightly" and _runner_version(browser) >= TEXT_RUNNER else [])
    # the regular games first: if the night runs short, only random ones are missed
    return {"run_id": rid, "games": games + extra, "translate": text}


def _prune(now: int | None = None) -> None:
    """Pictures of the newest runs only; the numbers for a year."""
    cut = int(now or time.time()) - KEEP_DAYS * 86400
    for r in db.q("SELECT id FROM boot_runs WHERE started_at<?", (cut,)):
        db.run("DELETE FROM boot_results WHERE run_id=?", (r["id"],))
        db.run("DELETE FROM boot_runs WHERE id=?", (r["id"],))
    keep = {str(r["id"]) for r in db.q("SELECT id FROM boot_runs ORDER BY id DESC LIMIT ?", (KEEP_SHOTS,))}
    for d in SHOT_DIR.iterdir() if SHOT_DIR.is_dir() else []:
        if d.name.isdigit() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
            db.run("UPDATE boot_results SET shot=0 WHERE run_id=?", (int(d.name),))
    db.run("DELETE FROM boot_games WHERE game_id NOT IN (SELECT id FROM games)")


# ---------------------------------------------------------------- the runner's API
runner = APIRouter(prefix="/api/boottest", dependencies=[Depends(require_runner)])


class PlanIn(BaseModel):
    version: str = ""        # the runner's own version + browser, for the admin page
    fresh: bool = False      # the runner just started: whatever run it was in is over


@runner.post("/plan")
def plan(body: PlanIn):
    now = int(time.time())
    _runner_seen.update(at=now, version=body.version[:200])
    _close_stale(now, 0 if body.fresh else STALE_RUN)
    why = due(now)
    if not why:
        return {"due": False}
    req = db.get_setting("boottest_request") or {}
    req = req if isinstance(req, dict) and why == "manual" else {}
    if req.get("text"):
        return {"due": True, "trigger": "text", **start_run("text", [], body.version)}
    return {"due": True, "trigger": why, **start_run(why, req.get("systems"), body.version, req.get("games"))}


class ResultIn(BaseModel):
    system_id: str
    game_id: int | None = None
    status: str
    start_ms: int | None = None
    fps: float | None = None
    frames: int | None = None
    error: str | None = None
    shot: str | None = None      # PNG, base64
    exact: bool | None = None    # rollback games: the same state after playing the same frames twice
    ms_frame: float | None = None    # main-thread ms per emulated frame
    base_ms: float | None = None     # core-update runs: the installed core's ms_frame and fps, same game
    base_fps: float | None = None
    extra: bool = False              # one of the random games: kept per game, not as the system's result
    fp: str | None = None            # fingerprint of the picture


def _open_run(rid: int) -> dict:
    r = db.q1("SELECT * FROM boot_runs WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "No such run")
    if r["finished_at"]:
        raise HTTPException(409, "That run is finished")
    return r


@runner.post("/runs/{rid}/results")
def add_result(rid: int, body: ResultIn):
    _open_run(rid)
    if body.system_id not in BY_ID or body.status not in STATUSES:
        raise HTTPException(400, "Unknown system or status")
    fp = body.fp if body.fp and len(body.fp) <= 4000 else None
    g = db.q1("SELECT title FROM games WHERE id=?", (body.game_id,)) if body.game_id else None
    if body.extra and not g:
        raise HTTPException(400, "Unknown game")
    # a random game's picture is only worth keeping when something looks wrong
    path = SHOT_DIR / "games" / f"{body.game_id}.png" if body.extra else SHOT_DIR / str(rid) / f"{body.system_id}.png"
    if body.extra:
        path.unlink(missing_ok=True)
    shot = False
    if body.shot and not (body.extra and body.status == "pass"):
        try:
            png = base64.b64decode(body.shot, validate=True)
        except ValueError:
            raise HTTPException(400, "Bad picture")
        if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 4_000_000:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            shot = True
    if body.extra:
        db.run("INSERT OR REPLACE INTO boot_games(game_id, system_id, run_id, title, core, status, start_ms, error, shot, fp, at)"
               " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (body.game_id, body.system_id, rid, g["title"], BY_ID[body.system_id].core, body.status, body.start_ms,
                (body.error or "")[:500] or None, int(shot), fp, int(time.time())))
        return {"ok": True}
    db.run("INSERT OR REPLACE INTO boot_results(run_id, system_id, game_id, title, core, status, start_ms, fps, frames,"
           " error, shot, at, exact, ms_frame, base_ms, base_fps, fp) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (rid, body.system_id, body.game_id, g["title"] if g else None, BY_ID[body.system_id].core, body.status,
            body.start_ms, body.fps, body.frames, (body.error or "")[:500] or None, int(shot), int(time.time()),
            None if body.exact is None else int(body.exact), body.ms_frame, body.base_ms, body.base_fps, fp))
    return {"ok": True}


class TextIn(BaseModel):
    game_id: int
    secs: int = 0
    reads: int = 0           # pictures (or Famicom lines) read
    read_ms: int | None = None
    lines: int = 0           # Japanese lines found in them
    asked: int = 0           # texts sent for translation
    translated: int = 0      # English that came back
    missed: int = 0          # untranslated-text reports the player sent (textlog.py)
    error: str = ""
    shot: str | None = None  # base64 PNG, the game at the end


@runner.post("/runs/{rid}/text")
def add_text(rid: int, body: TextIn):
    _open_run(rid)
    g = db.q1("SELECT id, title, system_id FROM games WHERE id=?", (body.game_id,))
    if not g:
        raise HTTPException(404, "No such game")
    now = int(time.time())
    tid = db.run("INSERT INTO text_trials(run_id, game_id, system_id, title, at, secs, reads, read_ms, lines, asked, translated, missed, error)"
                 " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (rid, g["id"], g["system_id"], g["title"], now, body.secs, body.reads, body.read_ms,
                                                        body.lines, body.asked, body.translated, body.missed, body.error[:300])).lastrowid
    if body.shot:
        try:
            png = base64.b64decode(body.shot, validate=True)
            if png.startswith(b"\x89PNG") and len(png) < 2_000_000:
                d = SHOT_DIR / str(rid)
                d.mkdir(parents=True, exist_ok=True)
                (d / f"text-{g['id']}.png").write_bytes(png)
                db.run("UPDATE text_trials SET shot=1 WHERE id=?", (tid,))
        except ValueError:
            pass
    return {"ok": True}


@runner.post("/runs/{rid}/finish")
def finish(rid: int):
    r = _open_run(rid)
    db.run("UPDATE boot_runs SET finished_at=? WHERE id=?", (int(time.time()), rid))
    if r["trigger"] == "candidate":
        from . import coreupdate
        coreupdate.judge(rid)
    return {"ok": True}


# ---------------------------------------------------------------- the admin page
admin = APIRouter(prefix="/api/admin/boottest", dependencies=[Depends(require_admin)])


def _run_row(r: dict) -> dict:
    counts = {row["status"]: row["n"] for row in db.q("SELECT status, COUNT(*) n FROM boot_results WHERE run_id=?"
                                                      " GROUP BY status", (r["id"],))}
    tried = db.q1("SELECT COUNT(*) n, COALESCE(SUM(status NOT IN ('pass','skipped')), 0) bad FROM boot_games WHERE run_id=?", (r["id"],))
    return {**r, "counts": counts, "done": sum(counts.values()) + tried["n"], "extra_done": tried["n"], "extra_bad": tried["bad"]}


@admin.get("")
def overview():
    s = settings()
    runs = [_run_row(r) for r in db.q("SELECT * FROM boot_runs WHERE trigger NOT IN ('candidate','games') ORDER BY id DESC LIMIT 14")]
    open_run = db.q1("SELECT * FROM boot_runs WHERE finished_at IS NULL ORDER BY id DESC LIMIT 1")
    # each system's newest result, plus its last 14 statuses (newest first) for the history dots
    # (core-update runs tested candidate builds, not what players get: they show under Core updates)
    rows = db.q("SELECT r.*, b.started_at FROM boot_results r JOIN boot_runs b ON b.id=r.run_id"
                " WHERE b.trigger<>'candidate' ORDER BY r.run_id DESC")
    latest: dict[str, dict] = {}
    history: dict[str, list] = {}
    for row in rows:
        latest.setdefault(row["system_id"], row)
        h = history.setdefault(row["system_id"], [])
        if len(h) < 14:
            h.append({"run_id": row["run_id"], "status": row["status"], "at": row["started_at"]})
    systems = []
    for sid in _systems():
        g = pick(sid, s["games"])
        systems.append({"id": sid, "name": BY_ID[sid].name, "short": BY_ID[sid].short, "core": BY_ID[sid].core,
                        "game": g, "latest": latest.get(sid), "history": history.get(sid, [])})
    req = db.get_setting("boottest_request")
    failing = db.q("SELECT b.game_id, b.system_id, b.title, b.status, b.error, b.shot, b.at, b.fp IS NOT NULL AS markable"
                   " FROM boot_games b JOIN games g ON g.id=b.game_id WHERE b.status NOT IN ('pass','skipped')"
                   " ORDER BY b.at DESC LIMIT 200")
    cover = db.q1("SELECT COUNT(*) total, COUNT(b.game_id) tested, COALESCE(SUM(b.status='pass'), 0) passed"
                  " FROM games g LEFT JOIN boot_games b ON b.game_id=g.id WHERE g.dup_of IS NULL AND g.system_id IN"
                  f" ({','.join('?' * len(systems)) or 'NULL'})", tuple(x["id"] for x in systems))
    for x in latest.values():           # the fingerprint itself is only for the runner
        x["markable"] = bool(x.pop("fp", None))
    return {"failing": failing, "coverage": cover, "settings": s, "systems": systems, "runs": runs, "requested": bool(req),
            "running": _run_row(open_run) if open_run else None,
            "runner": {"seen_at": _runner_seen["at"] or None, "version": _runner_seen["version"]}}


class RunIn(BaseModel):
    systems: list[str] | None = None     # None: every system
    games: list[int] | None = None       # test these games again instead
    text: bool = False                   # only the translator's trials (Japanese games, Translate on)


@admin.post("/run")
def request_run(body: RunIn):
    only = [i for i in body.systems or [] if i in BY_ID] or None
    db.set_setting("boottest_request", {"at": int(time.time()), "systems": only, "games": (body.games or [])[:200] or None,
                                        "text": body.text})
    return {"ok": True}


class SettingsIn(BaseModel):
    enabled: bool | None = None
    hour: int | None = None
    extra: int | None = None     # random games per system each night
    translate: int | None = None         # Japanese games tried with the translator each night
    translate_secs: int | None = None
    test_llm_url: str | None = None      # a local model (OpenAI-style address) for the trials' English
    test_llm_model: str | None = None
    pin: dict[str, int | None] | None = None     # {system: game id, or None to go back to the automatic pick}
    translate_always: list[int] | None = None    # games tried with the translator every night, first


@admin.put("/settings")
def put_settings(body: SettingsIn):
    s = settings()
    if body.enabled is not None:
        s["enabled"] = body.enabled
    if body.hour is not None:
        s["hour"] = max(0, min(23, body.hour))
    if body.extra is not None:
        s["extra"] = max(0, min(MAX_EXTRA, body.extra))
    if body.test_llm_url is not None:
        s["test_llm_url"] = body.test_llm_url.strip()[:300]
    if body.test_llm_model is not None:
        s["test_llm_model"] = body.test_llm_model.strip()[:100]
    if body.translate is not None:
        s["translate"] = body.translate
    s["translate"] = max(0, min(max_text(s), s["translate"]))
    if body.translate_secs is not None:
        s["translate_secs"] = max(60, min(600, body.translate_secs))
    if body.translate_always is not None:
        s["translate_always"] = [g for g in body.translate_always if db.q1("SELECT 1 FROM games WHERE id=?", (g,))][:10]
    for sid, gid in (body.pin or {}).items():
        if sid not in BY_ID:
            continue
        if gid and db.q1("SELECT 1 FROM games WHERE id=? AND system_id=?", (gid, sid)):
            s["games"][sid] = gid
        else:
            s["games"].pop(sid, None)
    db.set_setting("boottest", s)
    return settings()


class ScreenIn(BaseModel):
    run_id: int | None = None       # a system's result...
    system_id: str | None = None
    game_id: int | None = None      # ...or a random game's


@admin.post("/screens")
def mark_screen(body: ScreenIn):
    """"This isn't the game": the picture is the console's own start screen. From
    now on a game that ends on it counts as not started (here too)."""
    if body.game_id:
        r = db.q1("SELECT system_id, fp FROM boot_games WHERE game_id=?", (body.game_id,))
    else:
        r = db.q1("SELECT system_id, fp FROM boot_results WHERE run_id=? AND system_id=?", (body.run_id, body.system_id))
    if not r or not r["fp"]:
        raise HTTPException(404, "That test has no picture to go by")
    db.run("INSERT OR IGNORE INTO boot_screens(system_id, fp, at) VALUES(?,?,?)", (r["system_id"], r["fp"], int(time.time())))
    for table in ("boot_results", "boot_games"):
        db.run(f"UPDATE {table} SET status='nostart', error=? WHERE system_id=? AND fp=? AND status='pass'",
               (NOSTART, r["system_id"], r["fp"]))
    return {"ok": True}


@admin.delete("/screens/{sid}")
def forget_screens(sid: str):
    """Undo: forget every screen an admin marked for this system."""
    db.run("DELETE FROM boot_screens WHERE system_id=?", (sid,))
    return {"ok": True}


# ---------------------------------------------------------------- core health
def _runner_version(browser: str | None) -> int:
    try:
        return int((browser or "").split("runner ")[1].split(",")[0])
    except (IndexError, ValueError):
        return 0


def trend(points: list[dict]) -> dict:
    """Is the core slower or faster lately? The median of the newest three nights
    against the (up to) 14 before them, with the same game. Medians, because one
    busy night on the server shouldn't raise a flag."""
    if not points:
        return {"trend": None}
    game = points[-1]["game_id"]
    v = []
    for p in reversed(points):
        if p["game_id"] != game:
            break
        if p["ms"] is not None:
            v.insert(0, p["ms"])
    if len(v) < 6:
        return {"trend": None, "now": v[-1] if v else None}
    now, base = statistics.median(v[-3:]), statistics.median(v[-17:-3])
    kind = "steady"
    if now > base * 1.25 and now - base > 1:
        kind = "slower"
    elif now < base * 0.8 and base - now > 1:
        kind = "faster"
    return {"trend": kind, "now": round(now, 2), "base": round(base, 2)}


@admin.get("/health")
def health(days: int = 90):
    """Each system's numbers over time, plus when its core was replaced."""
    since = int(time.time()) - max(1, min(KEEP_DAYS, days)) * 86400
    by: dict[str, list] = {}
    for r in db.q("SELECT r.system_id, r.game_id, r.title, r.core, r.status, r.start_ms, r.fps, r.ms_frame, r.exact, r.error,"
                  " b.started_at, b.browser FROM boot_results r JOIN boot_runs b ON b.id=r.run_id"
                  " WHERE b.trigger<>'candidate' AND b.started_at>=? ORDER BY b.started_at", (since,)):
        comparable = _runner_version(r["browser"]) >= METRIC_RUNNER and r["status"] == "pass"
        by.setdefault(r["system_id"], []).append({
            "at": r["started_at"], "status": r["status"], "game_id": r["game_id"], "title": r["title"], "core": r["core"],
            "ms": r["ms_frame"] if comparable else None, "fps": r["fps"] if comparable else None,
            "start_ms": r["start_ms"], "exact": r["exact"], "error": r["error"]})
    changes: dict[str, list] = {}
    for r in db.q("SELECT core, source, at, result, note FROM core_update_log WHERE result IN ('installed','reverted') AND at>=?"
                  " ORDER BY at", (since,)):
        changes.setdefault(r["core"], []).append(r)
    out = []
    for sid in _systems():
        s, pts = BY_ID[sid], by.get(sid, [])
        tested = [p for p in pts if p["status"] != "skipped"]
        out.append({"id": sid, "name": s.name, "short": s.short, "core": s.core, "points": pts,
                    "changes": changes.get(s.core, []), "passed": sum(p["status"] == "pass" for p in tested),
                    "tested": len(tested), **trend(pts)})
    return {"days": days, "systems": out}


@admin.get("/text")
def text_overview(days: int = 30):
    """The translator's nightly trials, newest first, with the reports players' games sent."""
    cut = int(time.time()) - max(1, min(days, 366)) * 86400
    rows = db.q("SELECT * FROM text_trials WHERE at>=? ORDER BY at DESC LIMIT 300", (cut,))
    s = settings()
    return {"settings": {**{k: s[k] for k in ("translate", "translate_secs", "test_llm_url", "test_llm_model")},
                         "max_translate": max_text(s)}, "trials": rows}


@admin.get("/textshot/{rid}/{gid}.png")
def text_shot(rid: int, gid: int):
    p = SHOT_DIR / str(rid) / f"text-{gid}.png"
    if not p.is_file():
        raise HTTPException(404, "No picture")
    return FileResponse(p, media_type="image/png")


@admin.get("/gameshot/{gid}.png")
def game_shot(gid: int):
    p = SHOT_DIR / "games" / f"{gid}.png"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-cache"})


@admin.get("/shot/{rid}/{sid}.png")
def shot(rid: int, sid: str):
    if sid not in BY_ID:
        raise HTTPException(404)
    p = SHOT_DIR / str(rid) / f"{sid}.png"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- device benchmark
# Admin › Core health › This device: the admin's own browser plays each system's
# test game (the same pick as the boot tests) for a short while and measures it
# (frontend/src/player/bench.js). The nightly numbers come from this server's own
# test browser; these come from the phones, tablets and computers people play
# on. Each run is kept, so devices can be compared side by side.
BENCH_KEEP = 40


@admin.get("/bench")
def bench_overview():
    from . import cores
    last = {r["system_id"]: r["ms_frame"] for r in db.q(
        "SELECT system_id, ms_frame FROM boot_results r WHERE ms_frame IS NOT NULL AND run_id ="
        " (SELECT MAX(run_id) FROM boot_results WHERE system_id=r.system_id AND ms_frame IS NOT NULL)")}
    systems = []
    for sid in _systems():
        g = pick(sid)
        if not g:
            continue
        s = BY_ID[sid]
        systems.append({"system_id": sid, "name": s.name, "short": s.short, "game_id": g["id"], "title": g["title"],
                        "press": bool(s.disc), "server_ms": last.get(sid), "missing_bios": bios.missing_required(sid),
                        "rollback": cores.certified(s.core, sid)})
    # heaviest first: the quick run plays the ones most likely to struggle
    systems.sort(key=lambda x: (x["server_ms"] is None, -(x["server_ms"] or 0)))
    runs = [{**r, "device": json.loads(r["device"]), "results": json.loads(r["results"])}
            for r in db.q("SELECT id, at, label, device, results FROM device_bench ORDER BY at DESC LIMIT ?", (BENCH_KEEP,))]
    return {"systems": systems, "runs": runs}


class BenchResult(BaseModel):
    system_id: str
    game_id: int | None = None
    title: str | None = None
    ms: float | None = None
    fps: float | None = None
    sound: float | None = None
    worst: float | None = None
    hitches: int | None = None
    secs: float | None = None
    startMs: int | None = None
    error: str | None = None


class BenchIn(BaseModel):
    id: int | None = None     # a run being saved as it goes: replace its results
    label: str = ""
    device: dict = {}
    results: list[BenchResult]


@admin.post("/bench")
def bench_save(body: BenchIn):
    res = [r.model_dump(exclude_none=True) for r in body.results if r.system_id in BY_ID][:100]
    if not res:
        raise HTTPException(400, "No results to keep")
    for r in res:
        if r.get("error"):
            r["error"] = r["error"][:200]
        if r.get("title"):
            r["title"] = r["title"][:120]
    dev = {k: str(v)[:120] for k, v in list((body.device or {}).items())[:12]}
    if body.id and db.q1("SELECT id FROM device_bench WHERE id=?", (body.id,)):
        db.run("UPDATE device_bench SET label=?, device=?, results=? WHERE id=?",
               (body.label.strip()[:60], json.dumps(dev), json.dumps(res), body.id))
        return {"ok": True, "id": body.id}
    rid = db.run("INSERT INTO device_bench(at, label, device, results) VALUES (?,?,?,?)",
                 (int(time.time()), body.label.strip()[:60], json.dumps(dev), json.dumps(res))).lastrowid
    db.run("DELETE FROM device_bench WHERE id NOT IN (SELECT id FROM device_bench ORDER BY at DESC LIMIT ?)", (BENCH_KEEP,))
    return {"ok": True, "id": rid}


@admin.delete("/bench/{rid}")
def bench_delete(rid: int):
    db.run("DELETE FROM device_bench WHERE id=?", (rid,))
    return {"ok": True}
