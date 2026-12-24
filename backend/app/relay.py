"""Pass the controller: relay playthroughs.

A relay is one game that a group of players beats together, taking turns.
Turns are timed (the player can pass early) or manual (the player hands off
from the game menu when they're ready). The next turn goes to the next player
in the queue, or (rule "grab") to whoever in the relay takes it first; nobody
taking it within GRAB_SECONDS falls back to the queue. An offered turn waits
the relay's window for its player before they're skipped for that round.

Relays are saved on the server, with their chat, so a group can pick a game
back up days later.

The game travels as a save state (plus the in-game save file, for cores that
keep saves outside the state, such as PSP's memory stick). The player's page
uploads a checkpoint every couple of minutes and a final one when the turn
ends, so a closed tab or crashed browser only loses the last few minutes.

Every state change runs on the event loop (async handlers and the ticker), so
transitions never race. Files are written in a thread.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import db
from .auth import require_user
from .config import DATA_DIR
from .systems import BY_ID

log = logging.getLogger("rcade.relay")
router = APIRouter(prefix="/api/relays")

ROOT = DATA_DIR / "relays"
TURN_MINUTES = (5, 10, 15, 20, 30, 45, 60)
WINDOW_MINUTES = (15, 60, 360, 1440, 4320)     # time to take an offered turn: 15 min ("live") … 3 days
GRACE = 120          # seconds after the turn's end before the server ends it itself (with the last checkpoint)
GRAB_SECONDS = 180   # an up-for-grabs turn nobody takes goes to the next in the queue
MANUAL_DEADLINE = 365 * 86400   # manual turns have no clock (a far-off deadline keeps the arithmetic simple)
MODES = ("timed", "manual")
NEXT_RULES = ("queue", "grab")
MAX_CHAT = 2000      # messages kept per relay
KEEP_STATES = 12     # per relay: older turns keep their screenshot, not their state
# ("engine": which engine made the state, written with it: the desktop app's native cores and the
# browser's differ for some systems, cores.STATE_PORTABLE)
KINDS = {"state": "state", "save": "save", "shot": "png", "engine": "engine"}
MAX_BYTES = {"state": 256 * 1024 * 1024, "save": 64 * 1024 * 1024, "shot": 8 * 1024 * 1024, "engine": 16}


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS relays (id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL, creator_id INTEGER NOT NULL,"
              " title TEXT NOT NULL, turn_min INTEGER NOT NULL, window_min INTEGER NOT NULL, core TEXT NOT NULL,"
              " status TEXT NOT NULL DEFAULT 'active', created_at INTEGER NOT NULL, ended_at INTEGER,"
              " turns INTEGER NOT NULL DEFAULT 0, played_s INTEGER NOT NULL DEFAULT 0, progress_at INTEGER,"
              " has_save INTEGER NOT NULL DEFAULT 0, save_name TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS relay_members (relay_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
              " pos INTEGER NOT NULL, joined_at INTEGER NOT NULL, PRIMARY KEY (relay_id, user_id))")
    # status: offered → playing → done, or offered → skipped. reason: pass, time, left, skipped, stopped
    c.execute("CREATE TABLE IF NOT EXISTS relay_turns (id INTEGER PRIMARY KEY, relay_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
              " n INTEGER NOT NULL, status TEXT NOT NULL, offered_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,"
              " started_at INTEGER, deadline INTEGER, ended_at INTEGER, reason TEXT, played_s INTEGER NOT NULL DEFAULT 0,"
              " ckpt_at INTEGER, has_shot INTEGER NOT NULL DEFAULT 0)")
    c.execute("CREATE INDEX IF NOT EXISTS relay_turns_relay ON relay_turns(relay_id, id)")
    cols = {r[1] for r in c.execute("PRAGMA table_info(relays)")}
    if "mode" not in cols:
        c.execute("ALTER TABLE relays ADD COLUMN mode TEXT NOT NULL DEFAULT 'timed'")
    if "next_rule" not in cols:
        c.execute("ALTER TABLE relays ADD COLUMN next_rule TEXT NOT NULL DEFAULT 'queue'")
    # chat is kept with the relay (user_id NULL = a system line such as "Ann passed to Bob")
    c.execute("CREATE TABLE IF NOT EXISTS relay_chat (id INTEGER PRIMARY KEY, relay_id INTEGER NOT NULL, user_id INTEGER,"
              " text TEXT NOT NULL, at INTEGER NOT NULL)")
    c.execute("CREATE INDEX IF NOT EXISTS relay_chat_relay ON relay_chat(relay_id, id)")


# ---------------------------------------------------------------- files
def _dir(rid: int):
    d = ROOT / str(rid) / "turns"
    d.mkdir(parents=True, exist_ok=True)
    return d.parent


def _turn_file(rid: int, tid: int, kind: str):
    return _dir(rid) / "turns" / f"{tid}.{KINDS[kind]}"


def _progress_file(rid: int, kind: str):
    return _dir(rid) / f"progress.{KINDS[kind]}"


def _commit_files(rid: int, tid: int) -> dict:
    """The turn's last checkpoint becomes the relay's progress."""
    out = {}
    for kind in KINDS:
        src = _turn_file(rid, tid, kind)
        if src.exists():
            shutil.copyfile(src, _progress_file(rid, kind))
            out[kind] = True
    # keep the states of the last few turns only (a way back if a turn goes badly); screenshots stay
    old = sorted((p for p in (_dir(rid) / "turns").glob("*.state")), key=lambda p: int(p.stem))[:-KEEP_STATES]
    for p in old:
        p.unlink(missing_ok=True)
        p.with_suffix(".save").unlink(missing_ok=True)
    return out


# ---------------------------------------------------------------- views
def _game(gid: int) -> dict | None:
    g = db.q1("SELECT id, title, system_id, cover, snap FROM games WHERE id=?", (gid,))
    if not g or g["system_id"] not in BY_ID:
        return None
    s = BY_ID[g["system_id"]]
    return {**g, "system": s.name, "system_short": s.short}


def _user(uid: int) -> dict:
    u = db.q1("SELECT id, username name, avatar FROM users WHERE id=?", (uid,))
    return u or {"id": uid, "name": "Deleted player", "avatar": None}


def _open_turn(rid: int) -> dict | None:
    return db.q1("SELECT * FROM relay_turns WHERE relay_id=? AND status IN ('open','offered','playing') ORDER BY id DESC LIMIT 1", (rid,))


def _members(rid: int) -> list[dict]:
    rows = db.q("SELECT m.user_id id, m.pos, u.username name, u.avatar FROM relay_members m LEFT JOIN users u ON u.id=m.user_id"
                " WHERE m.relay_id=? ORDER BY m.pos", (rid,))
    return [r for r in rows if r["name"] is not None]


def _next_member(rid: int, after_uid: int | None = None, after_pos: int | None = None) -> dict | None:
    """Who plays after `after_uid` (or after queue position `after_pos`), wrapping round."""
    ms = _members(rid)
    if not ms:
        return None
    if after_pos is None and after_uid is not None:
        after_pos = next((m["pos"] for m in ms if m["id"] == after_uid), None)
    if after_pos is None:
        return ms[0]
    later = [m for m in ms if m["pos"] > after_pos]
    return (later or ms)[0]


def _turn_view(t: dict | None, now: int) -> dict | None:
    if not t:
        return None
    v = {"id": t["id"], "n": t["n"], "status": t["status"], "user": _user(t["user_id"])}
    if t["status"] in ("offered", "open"):
        v["expires_in"] = max(0, t["expires_at"] - now)   # open: then it goes to `user`, next in the queue
    if t["status"] == "open":
        last = db.q1("SELECT user_id FROM relay_turns WHERE relay_id=? AND status='done' ORDER BY id DESC LIMIT 1", (t["relay_id"],))
        v["from"] = _user(last["user_id"]) if last else None
    elif t["status"] == "playing":
        v["remaining"] = max(0, t["deadline"] - now)
        v["elapsed"] = max(0, now - t["started_at"])
        v["started_at"] = t["started_at"]
    return v


def _view(r: dict, detail: bool = False, uid: int | None = None) -> dict:
    now = int(time.time())
    g = _game(r["game_id"])
    ms = _members(r["id"])
    cur = _open_turn(r["id"]) if r["status"] == "active" else None
    nxt = None
    if cur and cur["status"] != "open":
        n = _next_member(r["id"], cur["user_id"])
        nxt = n if n and n["id"] != cur["user_id"] else None
    out = {
        "id": r["id"], "title": r["title"], "game": g, "creator": _user(r["creator_id"]),
        "turn_min": r["turn_min"], "window_min": r["window_min"], "status": r["status"],
        "mode": r["mode"], "next_rule": r["next_rule"],
        "created_at": r["created_at"], "ended_at": r["ended_at"], "turns": r["turns"], "played_s": r["played_s"],
        "progress_at": r["progress_at"], "members": ms, "current": _turn_view(cur, now),
        "next": {"id": nxt["id"], "name": nxt["name"], "avatar": nxt["avatar"]} if nxt else None,
        "core_changed": bool(g and BY_ID[g["system_id"]].core != r["core"]),
    }
    if uid is not None:
        out["member"] = any(m["id"] == uid for m in ms)
        out["can_manage"] = uid == r["creator_id"]
    if detail:
        rows = db.q("SELECT * FROM relay_turns WHERE relay_id=? AND status IN ('done','skipped') ORDER BY id DESC LIMIT 100", (r["id"],))
        out["history"] = [{"id": t["id"], "n": t["n"], "status": t["status"], "reason": t["reason"], "user": _user(t["user_id"]),
                           "ended_at": t["ended_at"], "played_s": t["played_s"], "shot": bool(t["has_shot"])} for t in rows]
    return out


def _relay(rid: int) -> dict:
    r = db.q1("SELECT * FROM relays WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "That session doesn't exist.")
    return r


# ---------------------------------------------------------------- notifications
def _hub():
    from .lobby import hub
    return hub


async def _changed(rid: int | None = None):
    """Every open site page refreshes its relay lists."""
    h = _hub()
    msg = {"t": "relays", "id": rid}
    await asyncio.gather(*(c.send(msg) for c in list(h.conns) if c.kind == "ui"))


async def _notify_turn(rid: int, tid: int):
    """"Your turn!" to the player, or "Take the controller" to every member of an up-for-grabs turn."""
    r = db.q1("SELECT * FROM relays WHERE id=?", (rid,))
    t = db.q1("SELECT * FROM relay_turns WHERE id=?", (tid,))
    if not r or not t:
        return
    msg = {"t": "relay-turn", "relay": {"id": rid, "title": r["title"], "game": _game(r["game_id"]), "turn_min": r["turn_min"], "mode": r["mode"]},
           "turn": t["id"], "grab": t["status"] == "open", "expires_in": max(0, t["expires_at"] - int(time.time()))}
    if t["status"] == "open":
        last = db.q1("SELECT user_id FROM relay_turns WHERE relay_id=? AND status='done' ORDER BY id DESC LIMIT 1", (rid,))
        to = [m["id"] for m in _members(rid) if not last or m["id"] != last["user_id"]]
    else:
        to = [t["user_id"]]
    await asyncio.gather(*(_hub().to_user(u, msg, kind="ui") for u in to))


async def _say(rid: int, text: str, user: dict | None = None) -> dict:
    """Add a chat line (user None = a system line) and send it to every open site page."""
    now = int(time.time())
    cur = db.run("INSERT INTO relay_chat(relay_id, user_id, text, at) VALUES(?,?,?,?)", (rid, user["id"] if user else None, text[:500], now))
    db.run("DELETE FROM relay_chat WHERE relay_id=? AND id <= ?", (rid, cur.lastrowid - MAX_CHAT))
    m = {"id": cur.lastrowid, "at": now, "text": text[:500], "user": _user(user["id"]) if user else None}
    h = _hub()
    out = {"t": "relay-chat", "relay": rid, "msg": m}
    await asyncio.gather(*(c.send(out) for c in list(h.conns) if c.kind == "ui"))
    return m


# ---------------------------------------------------------------- transitions
async def _offer_next(rid: int, after_uid: int | None = None, after_pos: int | None = None, grab: bool = False) -> None:
    r = db.q1("SELECT * FROM relays WHERE id=?", (rid,))
    if not r or r["status"] != "active" or _open_turn(rid):
        return
    m = _next_member(rid, after_uid, after_pos)
    if not m:
        return    # nobody left in the queue: the next person to join gets the turn
    now = int(time.time())
    n = (db.q1("SELECT COALESCE(MAX(n), 0) n FROM relay_turns WHERE relay_id=? AND status='done'", (rid,)) or {"n": 0})["n"] + 1
    # up for grabs: after a played turn, when someone else is there to take it
    grab = grab and r["next_rule"] == "grab" and len(_members(rid)) > 1
    status, expires = ("open", now + GRAB_SECONDS) if grab else ("offered", now + r["window_min"] * 60)
    cur = db.run("INSERT INTO relay_turns(relay_id, user_id, n, status, offered_at, expires_at) VALUES(?,?,?,?,?,?)",
                 (rid, m["id"], n, status, now, expires))
    if grab:
        await _say(rid, "The controller is up for grabs!")
    await _notify_turn(rid, cur.lastrowid)


async def _end_turn(t: dict, reason: str, advance: bool = True) -> None:
    """Close a turn. A played turn's last checkpoint becomes the relay's progress."""
    rid, now = t["relay_id"], int(time.time())
    name = _user(t["user_id"])["name"]
    if t["status"] == "open" and reason == "skipped" and advance:
        # nobody grabbed it (or the creator skipped the wait): the next in the queue gets a normal offer
        db.run("UPDATE relay_turns SET status='offered', expires_at=? WHERE id=?",
               (now + (db.q1("SELECT window_min FROM relays WHERE id=?", (rid,)) or {"window_min": 60})["window_min"] * 60, t["id"]))
        await _say(rid, f"Nobody grabbed the controller, so it goes to {name}.")
        await _notify_turn(rid, t["id"])
        await _changed(rid)
        return
    if t["status"] == "open":     # the relay ended, or the fallback player left
        db.run("UPDATE relay_turns SET status='skipped', reason=?, ended_at=? WHERE id=?", (reason, now, t["id"]))
    elif t["status"] == "offered":
        db.run("UPDATE relay_turns SET status='skipped', reason=?, ended_at=? WHERE id=?", (reason, now, t["id"]))
        await _say(rid, f"{name} was skipped this round.")
    else:
        played = max(0, min(now, t["deadline"]) - t["started_at"])
        files = await run_in_threadpool(_commit_files, rid, t["id"]) if t["ckpt_at"] else {}
        db.run("UPDATE relay_turns SET status='done', reason=?, ended_at=?, played_s=? WHERE id=?", (reason, now, played, t["id"]))
        sets, args = ["turns=turns+1", "played_s=played_s+?"], [played]
        if files.get("state"):
            sets.append("progress_at=?"); args.append(now)
        if files.get("save"):
            sets.append("has_save=1")
        db.run(f"UPDATE relays SET {', '.join(sets)} WHERE id=?", (*args, rid))
        how = {"pass": "handed off the controller", "time": "ran out of time", "left": "left the session",
               "skipped": "was skipped", "stopped": "finished the last turn"}.get(reason, "finished their turn")
        await _say(rid, f"{name} {how} after {_dur(played)}.")
    if advance:
        await _offer_next(rid, t["user_id"], grab=t["status"] == "playing")
    await _changed(rid)


def _dur(s: int) -> str:
    m = s // 60
    return f"{s}s" if s < 60 else f"{m} min" if m < 60 else f"{m // 60}h {m % 60}m"


async def _tick_once() -> None:
    now = int(time.time())
    for t in db.q("SELECT t.* FROM relay_turns t JOIN relays r ON r.id=t.relay_id WHERE r.status='active' AND"
                  " ((t.status='playing' AND t.deadline + ? < ?) OR (t.status IN ('offered','open') AND t.expires_at < ?))", (GRACE, now, now)):
        try:
            await _end_turn(t, "time" if t["status"] == "playing" else "skipped")
        except Exception:
            log.exception("ending relay turn %s", t["id"])


async def ticker() -> None:
    while True:
        await asyncio.sleep(20)
        try:
            await _tick_once()
        except Exception:
            log.exception("relay ticker")


def start_background() -> None:
    """Call from the running event loop (an async startup handler)."""
    asyncio.get_running_loop().create_task(ticker())


# ---------------------------------------------------------------- API
class NewRelay(BaseModel):
    game_id: int
    title: str = ""
    mode: str = "timed"
    next_rule: str = "queue"
    turn_min: int = 15
    window_min: int = 60


@router.get("")
async def list_relays(user=Depends(require_user)):
    rows = db.q("SELECT * FROM relays WHERE status='active' OR ended_at > ? ORDER BY status='active' DESC, id DESC LIMIT 60",
                (int(time.time()) - 30 * 86400,))
    return [_view(r, uid=user["id"]) for r in rows]


@router.post("")
async def create_relay(body: NewRelay, user=Depends(require_user)):
    g = _game(body.game_id)
    if not g or g["system_id"] not in (db.get_setting("enabled_systems", []) or []) or not BY_ID[g["system_id"]].available:
        raise HTTPException(400, "Pick a game to play together.")
    if BY_ID[g["system_id"]].desktop:
        raise HTTPException(400, f"{BY_ID[g['system_id']].name} games play in the desktop app, so they can't be passed around in the browser.")
    if body.turn_min not in TURN_MINUTES or body.window_min not in WINDOW_MINUTES or body.mode not in MODES or body.next_rule not in NEXT_RULES:
        raise HTTPException(400, "Pick the session's options from the lists.")
    now = int(time.time())
    title = body.title.strip()[:60] or f"{g['title']} couch session"
    cur = db.run("INSERT INTO relays(game_id, creator_id, title, turn_min, window_min, core, created_at, mode, next_rule) VALUES(?,?,?,?,?,?,?,?,?)",
                 (g["id"], user["id"], title, body.turn_min, body.window_min, BY_ID[g["system_id"]].core, now, body.mode, body.next_rule))
    rid = cur.lastrowid
    await _say(rid, f"{user['username']} started the session.")
    db.run("INSERT INTO relay_members(relay_id, user_id, pos, joined_at) VALUES(?,?,?,?)", (rid, user["id"], 0, now))
    await _offer_next(rid, None)
    await _changed(rid)
    return _view(_relay(rid), True, user["id"])


@router.get("/{rid}")
async def get_relay(rid: int, user=Depends(require_user)):
    return _view(_relay(rid), True, user["id"])


@router.post("/{rid}/join")
async def join_relay(rid: int, user=Depends(require_user)):
    r = _relay(rid)
    if r["status"] != "active":
        raise HTTPException(400, "This session has ended.")
    if not db.q1("SELECT 1 FROM relay_members WHERE relay_id=? AND user_id=?", (rid, user["id"])):
        pos = (db.q1("SELECT COALESCE(MAX(pos), -1) p FROM relay_members WHERE relay_id=?", (rid,)) or {"p": -1})["p"] + 1
        db.run("INSERT INTO relay_members(relay_id, user_id, pos, joined_at) VALUES(?,?,?,?)", (rid, user["id"], pos, int(time.time())))
        await _say(rid, f"{user['username']} joined the queue.")
    await _offer_next(rid, None)    # an empty queue waiting for someone: this player goes next
    await _changed(rid)
    return _view(_relay(rid), True, user["id"])


@router.post("/{rid}/leave")
async def leave_relay(rid: int, user=Depends(require_user)):
    _relay(rid)
    me = db.q1("SELECT pos FROM relay_members WHERE relay_id=? AND user_id=?", (rid, user["id"]))
    t = _open_turn(rid)
    db.run("DELETE FROM relay_members WHERE relay_id=? AND user_id=?", (rid, user["id"]))
    if t and t["user_id"] == user["id"]:
        await _end_turn(t, "left", advance=False)
        await _offer_next(rid, after_pos=me["pos"] if me else None)
    await _changed(rid)
    return _view(_relay(rid), True, user["id"])


def _manage(r: dict, user: dict):
    if user["id"] != r["creator_id"] and not user["is_admin"]:
        raise HTTPException(403, "Only the session's creator (or an admin) can do that.")


@router.post("/{rid}/skip")
async def skip_turn(rid: int, user=Depends(require_user)):
    """Creator/admin: move on from someone who's away (a played turn keeps its last checkpoint)."""
    r = _relay(rid)
    _manage(r, user)
    t = _open_turn(rid)
    if t:
        await _end_turn(t, "skipped")
    return _view(_relay(rid), True, user["id"])


class EndRelay(BaseModel):
    beaten: bool = False


@router.post("/{rid}/end")
async def end_relay(rid: int, body: EndRelay, user=Depends(require_user)):
    r = _relay(rid)
    _manage(r, user)
    t = _open_turn(rid)
    if t:
        await _end_turn(t, "stopped", advance=False)
    db.run("UPDATE relays SET status=?, ended_at=? WHERE id=?", ("done" if body.beaten else "stopped", int(time.time()), rid))
    await _say(rid, "We beat it! 🏆" if body.beaten else "The session has ended.")
    await _changed(rid)
    return _view(_relay(rid), True, user["id"])


@router.delete("/{rid}")
async def delete_relay(rid: int, user=Depends(require_user)):
    r = _relay(rid)
    _manage(r, user)
    db.run("DELETE FROM relay_turns WHERE relay_id=?", (rid,))
    db.run("DELETE FROM relay_chat WHERE relay_id=?", (rid,))
    db.run("DELETE FROM relay_members WHERE relay_id=?", (rid,))
    db.run("DELETE FROM relays WHERE id=?", (rid,))
    await run_in_threadpool(shutil.rmtree, ROOT / str(rid), True)
    await _changed(rid)
    return {"ok": True}


@router.post("/{rid}/start")
async def start_turn(rid: int, user=Depends(require_user)):
    """Take your offered turn (or come back to the one you're playing)."""
    r = _relay(rid)
    t = _open_turn(rid)
    now = int(time.time())
    if r["status"] == "active" and t and t["status"] == "open":
        # up for grabs: the first member to take it gets it (not the one who just handed it off)
        last = db.q1("SELECT user_id FROM relay_turns WHERE relay_id=? AND status='done' ORDER BY id DESC LIMIT 1", (rid,))
        member = db.q1("SELECT 1 FROM relay_members WHERE relay_id=? AND user_id=?", (rid, user["id"]))
        if not member or (last and last["user_id"] == user["id"]):
            raise HTTPException(409, "Someone else gets to grab this one.")
        db.run("UPDATE relay_turns SET user_id=?, status='offered' WHERE id=?", (user["id"], t["id"]))
        t = db.q1("SELECT * FROM relay_turns WHERE id=?", (t["id"],))
        await _say(rid, f"{user['username']} grabbed the controller!")
    if r["status"] != "active" or not t or t["user_id"] != user["id"]:
        raise HTTPException(409, "It isn't your turn in this session right now." if not (t and t["status"] == "offered") else f"{_user(t['user_id'])['name']} grabbed it first.")
    if t["status"] == "offered":
        length = MANUAL_DEADLINE if r["mode"] == "manual" else r["turn_min"] * 60
        db.run("UPDATE relay_turns SET status='playing', started_at=?, deadline=? WHERE id=?", (now, now + length, t["id"]))
        t = db.q1("SELECT * FROM relay_turns WHERE id=?", (t["id"],))
        await _say(rid, f"{user['username']} picked up the controller (turn {t['n']}).")
        await _changed(rid)
    elif t["deadline"] <= now:
        raise HTTPException(409, "Your turn is over; it's being passed on.")
    nxt = _next_member(rid, user["id"])
    has_ckpt = bool(t["ckpt_at"]) and _turn_file(rid, t["id"], "state").exists()
    src = (lambda k: _turn_file(rid, t["id"], k)) if has_ckpt else (lambda k: _progress_file(rid, k))
    g = _game(r["game_id"])
    return {"relay": rid, "turn": t["id"], "n": t["n"], "game_id": r["game_id"], "title": r["title"],
            "mode": r["mode"], "next_rule": r["next_rule"], "elapsed": max(0, now - t["started_at"]),
            "remaining": max(0, t["deadline"] - now) if r["mode"] == "timed" else None, "turn_min": r["turn_min"],
            "has_state": src("state").exists(), "has_save": src("save").exists(), "save_name": r["save_name"],
            "state_engine": "native" if src("engine").exists() and src("engine").read_bytes() == b"native" else "web",
            "core": r["core"], "core_changed": bool(g and BY_ID[g["system_id"]].core != r["core"]),
            "next": None if r["next_rule"] == "grab" else nxt["name"] if nxt and nxt["id"] != user["id"] else None}


def _playing_turn(rid: int, tid: int, user: dict) -> dict:
    t = db.q1("SELECT * FROM relay_turns WHERE id=? AND relay_id=?", (tid, rid))
    if not t or t["user_id"] != user["id"] or t["status"] != "playing" or int(time.time()) > t["deadline"] + GRACE:
        raise HTTPException(409, "This turn is over.")
    return t


@router.get("/{rid}/turns/{tid}/resume/{kind}")
async def resume_file(rid: int, tid: int, kind: str, user=Depends(require_user)):
    """The game for the player whose turn it is: their own last checkpoint, or the relay's progress."""
    if kind not in ("state", "save"):
        raise HTTPException(404)
    t = _playing_turn(rid, tid, user)
    p = _turn_file(rid, tid, kind) if t["ckpt_at"] and _turn_file(rid, tid, "state").exists() else _progress_file(rid, kind)
    if not p.exists():
        raise HTTPException(404, "Nothing saved yet.")
    return FileResponse(p, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.put("/{rid}/turns/{tid}/{kind}")
async def put_checkpoint(rid: int, tid: int, kind: str, request: Request, user=Depends(require_user)):
    if kind not in KINDS:
        raise HTTPException(404)
    t = _playing_turn(rid, tid, user)
    data = await request.body()
    if not data or len(data) > MAX_BYTES[kind]:
        raise HTTPException(400, "Bad size")
    p = _turn_file(rid, tid, kind)
    tmp = p.with_suffix(p.suffix + ".tmp")
    await run_in_threadpool(tmp.write_bytes, data)
    await run_in_threadpool(tmp.replace, p)
    if kind == "state":
        db.run("UPDATE relay_turns SET ckpt_at=? WHERE id=?", (int(time.time()), t["id"]))
        engine = b"native" if request.headers.get("X-State-Engine") == "native" else b"web"
        await run_in_threadpool(_turn_file(rid, tid, "engine").write_bytes, engine)
    elif kind == "shot":
        db.run("UPDATE relay_turns SET has_shot=1 WHERE id=?", (t["id"],))
    elif kind == "save":
        name = request.headers.get("X-Save-Name")
        if name:
            from urllib.parse import unquote
            db.run("UPDATE relays SET save_name=? WHERE id=?", (unquote(name)[:200], rid))
    return {"ok": True}


class Pass(BaseModel):
    reason: str = "pass"


@router.post("/{rid}/turns/{tid}/pass")
async def pass_turn(rid: int, tid: int, body: Pass, user=Depends(require_user)):
    t = _playing_turn(rid, tid, user)
    await _end_turn(t, "time" if body.reason == "time" else "pass")
    nxt = _open_turn(rid)
    if nxt and nxt["status"] == "open":
        return {"ok": True, "grab": True, "next": None}
    return {"ok": True, "next": _user(nxt["user_id"])["name"] if nxt and nxt["user_id"] != user["id"] else None}


# ---------------------------------------------------------------- chat + "I want a turn"
@router.get("/{rid}/chat")
async def get_chat(rid: int, user=Depends(require_user)):
    _relay(rid)
    rows = db.q("SELECT * FROM (SELECT id, user_id, text, at FROM relay_chat WHERE relay_id=? ORDER BY id DESC LIMIT 300) ORDER BY id", (rid,))
    users: dict[int, dict] = {}
    return [{"id": m["id"], "at": m["at"], "text": m["text"],
             "user": (users.setdefault(m["user_id"], _user(m["user_id"])) if m["user_id"] else None)} for m in rows]


class Say(BaseModel):
    text: str


@router.post("/{rid}/chat")
async def post_chat(rid: int, body: Say, user=Depends(require_user)):
    _relay(rid)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Say something first.")
    return await _say(rid, text[:500], user)


@router.post("/{rid}/request")
async def request_turn(rid: int, user=Depends(require_user)):
    """A watcher asks for the controller: the player gets a nudge in their game."""
    t = _open_turn(_relay(rid)["id"])
    if not t or t["status"] != "playing" or t["user_id"] == user["id"]:
        raise HTTPException(409, "Nobody is playing right now.")
    if not db.q1("SELECT 1 FROM relay_members WHERE relay_id=? AND user_id=?", (rid, user["id"])):
        raise HTTPException(409, "Join the queue first.")
    await _say(rid, f"{user['username']} would like a turn.")
    await _hub().to_user(t["user_id"], {"t": "relay-request", "relay": rid, "name": user["username"]}, kind="ui")
    return {"ok": True}


@router.get("/{rid}/progress.png")
async def progress_shot(rid: int, user=Depends(require_user)):
    _relay(rid)
    p = _progress_file(rid, "shot")
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.get("/{rid}/turns/{tid}/shot.png")
async def turn_shot(rid: int, tid: int, user=Depends(require_user)):
    p = _turn_file(rid, tid, "shot")
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
