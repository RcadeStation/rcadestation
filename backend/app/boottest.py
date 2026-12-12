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
  blank    the game runs, but the picture stayed one colour the whole time
  stalled  the game started, but its frame counter stopped
  fail     the emulator reported an error, or the game never started
  skipped  not tested (a BIOS the system needs is missing)
"""
from __future__ import annotations

import base64
import hmac
import json
import secrets
import shutil
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import bios, db
from .auth import require_admin
from .config import DATA_DIR
from .systems import BY_ID

TOKEN_FILE = DATA_DIR / ".boottest-token"
SHOT_DIR = DATA_DIR / "boottest"
COOKIE_PREFIX = "bt."
KEEP_RUNS = 30
STATUSES = ("pass", "blank", "stalled", "fail", "skipped")
DEFAULTS = {"enabled": True, "hour": 4, "games": {}}
STALE_RUN = 3 * 3600        # a run the runner never finished (it restarted) is closed after this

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
                            ("boot_results", "base_fps", "REAL")):
        if col not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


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
    s["games"] = {k: int(v) for k, v in (s.get("games") or {}).items() if k in BY_ID}
    return s


def _systems() -> list[str]:
    """Systems that get tested: enabled, playable and holding at least one game."""
    en = [i for i in db.get_setting("enabled_systems", []) or [] if i in BY_ID and BY_ID[i].available]
    have = {r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games")}
    return [i for i in en if i in have]


def pick(system_id: str, pinned: dict | None = None) -> dict | None:
    """The game a system is tested with: the one an admin pinned, otherwise its
    most played game (people's favourite is the one that matters most), otherwise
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


# ---------------------------------------------------------------- scheduling
def _slot(now: float, hour: int) -> float:
    """The latest nightly start time at or before now (server's local time)."""
    t = time.localtime(now)
    slot = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 0, 0, 0, 0, -1))
    return slot if slot <= now else slot - 86400


def _close_stale(now: int) -> None:
    from . import coreupdate
    for r in db.q("SELECT id, trigger FROM boot_runs WHERE finished_at IS NULL AND started_at<?", (now - STALE_RUN,)):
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


def start_run(trigger: str, only: list[str] | None = None, browser: str = "") -> dict:
    from . import coreupdate
    from .cores import rollback_game, version as cores_version
    now = int(time.time())
    pinned = settings()["games"]
    tested = _systems()
    cand = None
    if trigger == "candidate":
        req = coreupdate.test_request() or {"cores": [], "systems": []}
        cand, only = req["cores"], req["systems"]
    games = []
    for sid in tested if only is None else only:
        if sid not in tested:
            continue
        g = pick(sid, pinned)
        if not g:
            continue
        games.append({"system_id": sid, "game_id": g["id"], "title": g["title"], "core": BY_ID[sid].core,
                      "timeout": timeout(sid), "missing_bios": bios.missing_required(sid),
                      "exact": rollback_game(g["id"]),
                      # core update: also boot the installed core, to compare speed
                      "compare": cand is not None and BY_ID[sid].core in cand})
    with db.tx() as c:
        rid = c.execute("INSERT INTO boot_runs(started_at, trigger, cores_version, systems, browser, candidates)"
                        " VALUES(?,?,?,?,?,?)", (now, trigger, cores_version(), len(games), browser[:200],
                                                  json.dumps(cand) if cand is not None else None)).lastrowid
    if cand is not None:
        db.set_setting("coreupdate_test", None)
        if not games:            # nothing to boot them with: judged right away (rejected as untested)
            db.run("UPDATE boot_runs SET finished_at=? WHERE id=?", (now, rid))
            coreupdate.judge(rid)
    else:
        db.set_setting("boottest_request", None)
    _prune()
    return {"run_id": rid, "games": games}


def _prune() -> None:
    old = db.q("SELECT id FROM boot_runs ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP_RUNS,))
    for r in old:
        db.run("DELETE FROM boot_results WHERE run_id=?", (r["id"],))
        db.run("DELETE FROM boot_runs WHERE id=?", (r["id"],))
        shutil.rmtree(SHOT_DIR / str(r["id"]), ignore_errors=True)


# ---------------------------------------------------------------- the runner's API
runner = APIRouter(prefix="/api/boottest", dependencies=[Depends(require_runner)])


class PlanIn(BaseModel):
    version: str = ""        # the runner's own version + browser, for the admin page


@runner.post("/plan")
def plan(body: PlanIn):
    now = int(time.time())
    _runner_seen.update(at=now, version=body.version[:200])
    _close_stale(now)
    why = due(now)
    if not why:
        return {"due": False}
    req = db.get_setting("boottest_request") or {}
    only = req.get("systems") if isinstance(req, dict) else None
    return {"due": True, "trigger": why, **start_run(why, only, body.version)}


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
    shot = False
    if body.shot:
        try:
            png = base64.b64decode(body.shot, validate=True)
        except ValueError:
            raise HTTPException(400, "Bad picture")
        if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 4_000_000:
            d = SHOT_DIR / str(rid)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{body.system_id}.png").write_bytes(png)
            shot = True
    g = db.q1("SELECT title FROM games WHERE id=?", (body.game_id,)) if body.game_id else None
    db.run("INSERT OR REPLACE INTO boot_results(run_id, system_id, game_id, title, core, status, start_ms, fps, frames,"
           " error, shot, at, exact, ms_frame, base_ms, base_fps) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (rid, body.system_id, body.game_id, g["title"] if g else None, BY_ID[body.system_id].core, body.status,
            body.start_ms, body.fps, body.frames, (body.error or "")[:500] or None, int(shot), int(time.time()),
            None if body.exact is None else int(body.exact), body.ms_frame, body.base_ms, body.base_fps))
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
    return {**r, "counts": counts}


@admin.get("")
def overview():
    s = settings()
    runs = [_run_row(r) for r in db.q("SELECT * FROM boot_runs WHERE trigger<>'candidate' ORDER BY id DESC LIMIT 14")]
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
    return {"settings": s, "systems": systems, "runs": runs, "requested": bool(req),
            "running": _run_row(open_run) if open_run else None,
            "runner": {"seen_at": _runner_seen["at"] or None, "version": _runner_seen["version"]}}


class RunIn(BaseModel):
    systems: list[str] | None = None     # None: every system


@admin.post("/run")
def request_run(body: RunIn):
    only = [i for i in body.systems or [] if i in BY_ID] or None
    db.set_setting("boottest_request", {"at": int(time.time()), "systems": only})
    return {"ok": True}


class SettingsIn(BaseModel):
    enabled: bool | None = None
    hour: int | None = None
    pin: dict[str, int | None] | None = None     # {system: game id, or None to go back to the automatic pick}


@admin.put("/settings")
def put_settings(body: SettingsIn):
    s = settings()
    if body.enabled is not None:
        s["enabled"] = body.enabled
    if body.hour is not None:
        s["hour"] = max(0, min(23, body.hour))
    for sid, gid in (body.pin or {}).items():
        if sid not in BY_ID:
            continue
        if gid and db.q1("SELECT 1 FROM games WHERE id=? AND system_id=?", (gid, sid)):
            s["games"][sid] = gid
        else:
            s["games"].pop(sid, None)
    db.set_setting("boottest", s)
    return settings()


@admin.get("/shot/{rid}/{sid}.png")
def shot(rid: int, sid: str):
    if sid not in BY_ID:
        raise HTTPException(404)
    p = SHOT_DIR / str(rid) / f"{sid}.png"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
