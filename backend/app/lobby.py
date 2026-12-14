"""Multiplayer lobbies over one WebSocket per browser tab.

The server keeps lobbies in memory: who is in them, which controller port each
player has, ready state and chat. It also relays WebRTC signalling between the
host's player (which runs the emulator and streams it) and the guests' players
(which send their controller input back). Game video, audio and input never
pass through the server; they go peer to peer.

A "link" lobby joins two Game Boys with a link cable: two players, each with
their own game (players[].game). The host's is also the lobby's game. Both
browsers run both machines, so it is an input-sync game like any other.

Message types (JSON, field "t"):
  client → server: hello, list, create, join, leave, chat, ready, game, start, end,
                   kick, attach (a player page joining its lobby), signal
  server → client: me, lobbies, lobby, chat, start, end, left, signal, error
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
import urllib.parse
import zlib

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect

from . import auth, db, saves
from .cores import LINK_NAMES, link_family, link_system, rollback_game
from .systems import BY_ID

log = logging.getLogger("rcade.lobby")
router = APIRouter()

GRACE = 15          # seconds a player may be disconnected (page reload) before leaving
MAX_CHAT = 150


class Conn:
    def __init__(self, ws: WebSocket, user: dict):
        self.ws = ws
        self.user = user
        self.kind = "ui"         # "ui" (site) or "play" (player iframe)
        self.tab = ""            # browser tab id: one account can be open in several tabs/devices
        self.lobby: str | None = None   # lobby a play connection is attached to

    async def send(self, msg: dict):
        try:
            await self.ws.send_json(msg)
        except Exception:
            pass


class Hub:
    def __init__(self):
        self.conns: set[Conn] = set()
        self.lobbies: dict[str, dict] = {}
        self.leave_timers: dict[tuple[str, int], asyncio.Task] = {}
        self.activity: dict[int, dict] = {}   # uid -> what they're playing
        self.invites: dict[tuple[int, int], float] = {}  # (from, to) -> sent at (rate limit)
        self.watching: dict[int, int] = {}    # spectator uid -> uid whose game feed they receive
        self.wchat: dict[int, list] = {}      # watched player's uid -> chat between them and their spectators
        self._presence_task: asyncio.Task | None = None

    # ---------------------------------------------------------------- views
    def public(self, lb: dict) -> dict:
        return {k: lb[k] for k in ("id", "name", "host_id", "mode", "game", "max", "status", "created")} | {
            "players": sorted(lb["players"].values(), key=lambda p: p["slot"]),
        }

    def listing(self) -> list[dict]:
        return [self.public(lb) for lb in sorted(self.lobbies.values(), key=lambda l: -l["created"])]

    def user_lobby(self, uid: int) -> dict | None:
        for lb in self.lobbies.values():
            if uid in lb["players"]:
                return lb
        return None

    # ---------------------------------------------------------------- presence
    def presence(self) -> list[dict]:
        """Every registered account, who's online, and what they're doing."""
        online = {c.user["id"] for c in self.conns}
        out = []
        for u in db.q("SELECT id, username, avatar, last_seen, is_admin, COALESCE(rank, '') rank FROM users ORDER BY username COLLATE NOCASE"):
            uid = u["id"]
            lb = self.user_lobby(uid)
            act = self.activity.get(uid) if uid in online else None
            if act and act.get("game_id"):
                act = act | {"watchable": watch_source(uid) is not None}
            out.append({
                "id": uid, "name": u["username"], "avatar": u["avatar"], "online": uid in online,
                "role": "admin" if u["is_admin"] else u["rank"],   # highest rank: admin, curator, contributor or ''

                "last_seen": u["last_seen"], "playing": act,
                "lobby": ({"id": lb["id"], "name": lb["name"], "status": lb["status"],
                           "game": (lb["players"].get(u["id"], {}).get("game") or lb["game"])["title"],
                           "open": lb["max"] - len(lb["players"])} if lb else None),
            })
        return out

    def presence_changed(self):
        """Coalesce bursts of changes into one broadcast."""
        if self._presence_task and not self._presence_task.done():
            return

        async def later():
            await asyncio.sleep(0.3)
            msg = {"t": "presence", "users": self.presence()}
            await asyncio.gather(*(c.send(msg) for c in list(self.conns) if c.kind == "ui"))

        self._presence_task = asyncio.create_task(later())

    # ---------------------------------------------------------------- broadcast
    async def broadcast_list(self):
        self.presence_changed()
        msg = {"t": "lobbies", "lobbies": self.listing()}
        await asyncio.gather(*(c.send(msg) for c in list(self.conns) if c.kind == "ui"))

    async def broadcast_lobby(self, lb: dict):
        msg = {"t": "lobby", "lobby": self.public(lb)}
        await asyncio.gather(*(self.to_user(uid, msg, lb=lb) for uid in list(lb["players"])))

    async def to_user(self, uid: int, msg: dict, kind: str | None = None, lb: dict | None = None):
        """Send to a user's connections. For lobby traffic, only the tab that holds
        their seat gets it (the same account may be open elsewhere)."""
        conns = [c for c in list(self.conns) if c.user["id"] == uid and (kind is None or c.kind == kind)]
        lb = lb or self.user_lobby(uid)
        tab = lb["players"][uid].get("tab") if lb and uid in lb["players"] else None
        if tab and any(c.tab == tab for c in conns):
            conns = [c for c in conns if c.tab == tab]
        await asyncio.gather(*(c.send(msg) for c in conns))

    async def system_chat(self, lb: dict, text: str):
        await self.add_chat(lb, None, text)

    async def add_chat(self, lb: dict, user: dict | None, text: str):
        msg = {"id": secrets.token_hex(4), "at": int(time.time()), "text": text[:500],
               "user": ({"id": user["id"], "name": user["username"], "avatar": user.get("avatar")} if user else None)}
        lb["chat"].append(msg)
        del lb["chat"][:-MAX_CHAT]
        out = {"t": "chat", "lobby": lb["id"], "msg": msg}
        await asyncio.gather(*(self.to_user(uid, out, kind="ui", lb=lb) for uid in list(lb["players"])))

    # ---------------------------------------------------------------- membership
    def player_entry(self, user: dict, slot: int, tab: str) -> dict:
        return {"id": user["id"], "name": user["username"], "avatar": user.get("avatar"),
                "slot": slot, "ready": False, "online": True, "tab": tab}

    async def join(self, conn: Conn, lb: dict):
        uid = conn.user["id"]
        if uid in lb["players"]:
            lb["players"][uid]["online"] = True
            lb["players"][uid]["tab"] = conn.tab   # this tab takes over the seat
            self.cancel_leave(lb["id"], uid)
        else:
            cur = self.user_lobby(uid)
            if cur:
                await self.leave(cur, uid)
            used = {p["slot"] for p in lb["players"].values()}
            free = [s for s in range(lb["max"]) if s not in used]
            if not free:
                return await conn.send({"t": "error", "msg": "That lobby is full."})
            lb["players"][uid] = self.player_entry(conn.user, free[0], conn.tab)
            if lb["mode"] == "link":      # starts with the host's game; they can pick their own
                lb["players"][uid]["game"] = lb["game"]
            await self.system_chat(lb, f"{conn.user['username']} joined as Player {free[0] + 1}")
        await conn.send({"t": "lobby", "lobby": self.public(lb), "chat": lb["chat"]})
        await self.broadcast_lobby(lb)
        await self.broadcast_list()
        # joining a game that's already running: go straight in
        # (not a link game: both machines start together, so they wait for the next one)
        if lb["status"] == "playing" and uid != lb["host_id"] and lb["mode"] != "link":
            _session_join(lb, uid)
            await self.to_user(uid, self.start_msg(lb, uid), kind="ui")

    async def leave(self, lb: dict, uid: int, reason: str = "left"):
        p = lb["players"].pop(uid, None)
        if not p:
            return
        self.cancel_leave(lb["id"], uid)
        await self.to_user(uid, {"t": "left", "lobby": lb["id"], "reason": reason})
        if uid == lb["host_id"]:
            await self.close(lb, f"{p['name']} (the host) left, so the lobby was closed.")
            return
        await self.system_chat(lb, f"{p['name']} {'was removed' if reason == 'kicked' else 'left'}")
        await self.broadcast_lobby(lb)
        await self.broadcast_list()

    async def close(self, lb: dict, why: str):
        self.lobbies.pop(lb["id"], None)
        _session_end(lb)
        for uid in list(lb["players"]):
            self.cancel_leave(lb["id"], uid)
            await self.to_user(uid, {"t": "left", "lobby": lb["id"], "reason": why})
        await self.broadcast_list()

    def cancel_leave(self, lobby_id: str, uid: int):
        t = self.leave_timers.pop((lobby_id, uid), None)
        if t:
            t.cancel()

    def schedule_leave(self, lb: dict, uid: int):
        key = (lb["id"], uid)
        if key in self.leave_timers:
            return

        async def later():
            await asyncio.sleep(GRACE)
            self.leave_timers.pop(key, None)
            if any(c.user["id"] == uid for c in self.conns):
                return
            if lb["id"] in self.lobbies:
                await self.leave(lb, uid, "disconnected")

        self.leave_timers[key] = asyncio.create_task(later())

    def start_msg(self, lb: dict, uid: int) -> dict:
        p = lb["players"][uid]
        link = None
        if lb["mode"] == "link":          # both players' games, player 1's first
            link = [q["game"]["id"] for q in sorted(lb["players"].values(), key=lambda q: q["slot"])]
        return {"t": "start", "lobby": lb["id"], "game_id": (p["game"] if link else lb["game"])["id"], "slot": p["slot"],
                "link": link, "run": lb.get("link_run"),
                "role": "host" if uid == lb["host_id"] else "guest", "host_id": lb["host_id"],
                # everyone runs the game and only inputs travel (rollback netplay)
                "sync": rollback_game(lb["game"]["id"]),
                "slots": sorted(q["slot"] for q in lb["players"].values())}


hub = Hub()


def _session_start(lb: dict) -> None:
    """Record a multiplayer session (home page history)."""
    try:
        cur = db.run("INSERT INTO mp_sessions(game_id, host_id, players, started_at, sync) VALUES(?,?,?,?,?)",
                     (lb["game"]["id"], lb["host_id"], json.dumps(list(lb["players"])), int(time.time()),
                      int(rollback_game(lb["game"]["id"]))))
        lb["session"] = cur.lastrowid
    except Exception:
        log.exception("recording a multiplayer session")


def _session_join(lb: dict, uid: int) -> None:
    sid = lb.get("session")
    if not sid:
        return
    row = db.q1("SELECT players FROM mp_sessions WHERE id=?", (sid,))
    ids = json.loads(row["players"]) if row else []
    if uid not in ids:
        db.run("UPDATE mp_sessions SET players=? WHERE id=?", (json.dumps(ids + [uid]), sid))


def _session_end(lb: dict) -> None:
    sid = lb.pop("session", None)
    if sid:
        db.run("UPDATE mp_sessions SET ended_at=? WHERE id=? AND ended_at IS NULL", (int(time.time()), sid))


def live_sessions() -> set[int]:
    return {lb["session"] for lb in hub.lobbies.values() if lb.get("session")}


def privacy(uid_prefs: str | None) -> dict:
    try:
        return (json.loads(uid_prefs or "{}").get("privacy") or {})
    except ValueError:
        return {}


def allows_watching(uid: int) -> bool:
    row = db.q1("SELECT prefs FROM users WHERE id=?", (uid,))
    try:
        prefs = json.loads((row or {}).get("prefs") or "{}")
    except ValueError:
        prefs = {}
    return (prefs.get("privacy") or {}).get("allowWatch", True) is not False


def watch_source(target: int) -> dict | None:
    """Where a spectator of `target` gets the game from: the player themselves,
    or their lobby's host in an input-sync multiplayer game. None if that game
    can't be watched (not playing, a system without a rollback core, video-stream
    multiplayer, or the player turned watching off)."""
    act = hub.activity.get(target)
    if not act or not act.get("game_id") or not allows_watching(target):
        return None
    if not rollback_game(int(act["game_id"])):
        return None
    lb = hub.user_lobby(target)
    if act.get("mode") == "multiplayer":
        if not lb or lb["status"] != "playing" or lb["mode"] == "link":   # (a link game takes both games and saves)
            return None
        return {"game_id": act["game_id"], "source": lb["host_id"], "lobby": lb["id"]}
    return {"game_id": act["game_id"], "source": target, "lobby": None}


def _game_summary(game_id: int) -> dict | None:
    g = db.q1("SELECT id, title, system_id, cover, snap FROM games WHERE id=?", (game_id,))
    if not g or g["system_id"] not in (db.get_setting("enabled_systems", []) or []) or not BY_ID[g["system_id"]].available:
        return None
    s = BY_ID[g["system_id"]]
    return {**g, "system": s.name, "system_short": s.short}


def _user_from_ws(ws: WebSocket) -> dict | None:
    tok = ws.cookies.get(auth.COOKIE)
    if not tok:
        return None
    # only pages from this site may open a live connection with your sign-in
    origin = ws.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        host = (ws.headers.get("x-forwarded-host") or ws.headers.get("host") or "").split(",")[0].strip()
        if urlparse(origin).netloc != host:
            return None
    return db.q1("SELECT u.id, u.username, u.is_admin, u.avatar FROM sessions s JOIN users u ON u.id=s.user_id"
                 " WHERE s.token=? AND s.expires_at>?", (auth.token_key(tok), int(time.time())))


# ---------------------------------------------------------------- link cable saves
# Both browsers run both Game Boys, so each always has both saves at the same
# moment. A player only ever sends their own, named together with the other's
# ("pair": a checksum of each). Once both have sent the same pair, both are
# stored in one step (saves.put_pair). A browser that closes in the middle of a
# trade leaves both players with the pair from before it.
LINK_SAVE_MAX = 256 * 1024
LINK_SAVE_WAIT = 6          # seconds a player's request waits for the other's half
link_runs: dict[str, dict] = {}


def _link_start(lb: dict) -> str:
    run = secrets.token_hex(8)
    ps = sorted(lb["players"].values(), key=lambda p: p["slot"])
    link_runs[run] = {"players": [(p["id"], p["game"]["id"]) for p in ps], "halves": {}, "done": None, "results": {},
                      "stored": asyncio.Event()}
    while len(link_runs) > 200:
        link_runs.pop(next(iter(link_runs)))
    return run


def _save_key(data: bytes, rtc: int | None) -> str:
    """One game's half of a pair, as player/linkSave.js writes it; "-" for a game without saves."""
    return f"{zlib.crc32(data)}:{len(data)}:{rtc or 0}" if data else "-"


@router.put("/api/link/{run}/save")
async def link_save(run: str, request: Request, user=Depends(auth.require_user)):
    r = link_runs.get(run)
    slot = next((i for i, (uid, _) in enumerate(r["players"]) if uid == user["id"]), None) if r else None
    if slot is None:
        raise HTTPException(404, "That link game is over.")
    h = request.headers
    data = await request.body()
    rtc = saves.rtc_value(h.get("x-save-rtc"))
    pair = (h.get("x-link-pair") or "").split(",")
    if len(data) > LINK_SAVE_MAX or len(pair) != 2 or pair[slot] != _save_key(data, rtc):
        raise HTTPException(400, "Bad save")
    if r["done"] == pair:
        return {"stored": True, **r["results"][slot]}
    r["halves"][slot] = {
        "pair": pair, "uid": user["id"], "gid": r["players"][slot][1], "data": data, "rtc": rtc,
        "name": urllib.parse.unquote(h.get("x-save-name") or "save.srm")[:255], "base": (h.get("x-save-base") or "")[:40] or None,
        "device_id": (h.get("x-device-id") or "")[:64] or None, "device": urllib.parse.unquote(h.get("x-device-name") or "")[:80] or None}
    halves = [r["halves"].get(i) for i in (0, 1)]
    if all(x and x["pair"] == pair for x in halves):
        results = saves.put_pair(halves)
        if results is None:
            raise HTTPException(409, "One of the games started without its save, so nothing was stored.")
        r["results"], r["done"] = dict(enumerate(results)), pair
        r["halves"].clear()
        r["stored"].set()
        r["stored"] = asyncio.Event()
        return {"stored": True, **results[slot]}
    try:
        await asyncio.wait_for(r["stored"].wait(), LINK_SAVE_WAIT)
    except asyncio.TimeoutError:
        pass
    return {"stored": True, **r["results"][slot]} if r["done"] == pair else {"stored": False}


@router.websocket("/api/ws")
async def ws_endpoint(ws: WebSocket):
    user = _user_from_ws(ws)
    if not user:
        await ws.close(code=4401)
        return
    await ws.accept()
    conn = Conn(ws, user)
    hub.conns.add(conn)
    db.run("UPDATE users SET last_seen=? WHERE id=?", (int(time.time()), user["id"]))
    await conn.send({"t": "presence", "users": hub.presence()})
    hub.presence_changed()
    lb = hub.user_lobby(user["id"])
    if lb:
        hub.cancel_leave(lb["id"], user["id"])
        lb["players"][user["id"]]["online"] = True
    await conn.send({"t": "lobbies", "lobbies": hub.listing()})
    try:
        while True:
            msg = await ws.receive_json()
            try:
                await handle(conn, msg)
            except Exception as e:  # never let one bad message drop the socket
                log.exception("lobby message failed")
                await conn.send({"t": "error", "msg": str(e)})
    except WebSocketDisconnect:
        pass
    except Exception:
        log.debug("socket closed", exc_info=True)
    finally:
        hub.conns.discard(conn)
        db.run("UPDATE users SET last_seen=? WHERE id=?", (int(time.time()), user["id"]))
        if not any(c.user["id"] == user["id"] for c in hub.conns):
            hub.activity.pop(user["id"], None)
            hub.watching.pop(user["id"], None)
        hub.presence_changed()
        lb = hub.user_lobby(user["id"])
        if lb and not any(c.user["id"] == user["id"] for c in hub.conns):
            lb["players"][user["id"]]["online"] = False
            await hub.broadcast_lobby(lb)
            hub.schedule_leave(lb, user["id"])


async def handle(conn: Conn, msg: dict):
    t = msg.get("t")
    uid = conn.user["id"]
    lb = hub.user_lobby(uid)

    if t == "hello":  # tab id, sent first by every page
        conn.tab = str(msg.get("tab") or "")[:40]
        cur = hub.user_lobby(uid)
        mine = cur and cur["players"][uid].get("tab") in ("", conn.tab)
        if cur and not any(c.tab == cur["players"][uid].get("tab") and c is not conn and c.kind == "ui"
                           for c in hub.conns if c.user["id"] == uid):
            mine = True  # the seat's tab is gone: this one takes over
            if conn.kind == "ui":
                cur["players"][uid]["tab"] = conn.tab
        return await conn.send({"t": "me", "user": {"id": uid, "name": conn.user["username"], "avatar": conn.user["avatar"]},
                                "lobby": hub.public(cur) if cur and mine else None,
                                "chat": cur["chat"] if cur and mine else []})

    if t == "watch":  # spectator: "show me what this user is playing"
        target = int(msg.get("user_id") or 0)
        src = watch_source(target)
        if not src or target == uid:
            return await conn.send({"t": "error", "msg": "That game can't be watched right now."})
        hub.watching[uid] = src["source"]
        await conn.send({"t": "watch-start", **src, "target": target})
        return await conn.send({"t": "wchat-history", "room": src["source"], "chat": hub.wchat.get(src["source"], [])})

    if t == "wchat":  # chat between a player and the people watching them
        text = (msg.get("text") or "").strip()[:300]
        room = hub.watching.get(uid) or uid          # a spectator talks in the watched player's room
        viewers = [s for s, tgt in hub.watching.items() if tgt == room]
        if not text or (room == uid and not viewers):
            return
        m = {"id": secrets.token_hex(4), "at": int(time.time()), "text": text,
             "user": {"id": uid, "name": conn.user["username"], "avatar": conn.user.get("avatar")}}
        hub.wchat.setdefault(room, []).append(m)
        del hub.wchat[room][:-40]
        out = {"t": "wchat", "room": room, "msg": m}
        await asyncio.gather(*(hub.to_user(u, out, kind="ui") for u in {room, *viewers}))
        return

    if t == "unwatch":
        hub.watching.pop(uid, None)
        return

    if t == "presence":  # what this user is playing right now (or null)
        if msg.get("watching"):
            tgt = int(msg["watching"])
            g = (hub.activity.get(tgt) or {})
            name = (db.q1("SELECT username FROM users WHERE id=?", (tgt,)) or {}).get("username", "")
            hub.activity[uid] = {"watching": name, "watching_id": tgt, "title": g.get("title"), "system": g.get("system"),
                                 "cover": g.get("cover"), "since": int(time.time()), "mode": "watch"}
            hub.presence_changed()
            return
        gid = msg.get("game_id")
        g = _game_summary(int(gid)) if gid else None
        if g:
            hub.activity[uid] = {"game_id": g["id"], "title": g["title"], "system": g["system_short"], "system_id": g["system_id"],
                                 "cover": g["cover"], "since": int(time.time()),
                                 "mode": "multiplayer" if msg.get("lobby") else "relay" if msg.get("relay") else "solo"}
            if msg.get("relay") and not msg.get("lobby"):
                hub.activity[uid]["relay"] = int(msg["relay"])
        else:
            hub.activity.pop(uid, None)
        hub.presence_changed()
        return

    if t == "list":
        return await conn.send({"t": "lobbies", "lobbies": hub.listing()})

    if t == "create":
        game = _game_summary(int(msg.get("game_id") or 0))
        if not game:
            return await conn.send({"t": "error", "msg": "Pick a game for the lobby."})
        mode = "link" if msg.get("mode") == "link" else "multiplayer"
        if mode == "link" and not link_system(game["system_id"]):
            return await conn.send({"t": "error", "msg": "The link cable works with Game Boy, Game Boy Color, Game Boy Advance, Game Gear and Neo Geo Pocket games."})
        if lb:
            await hub.leave(lb, uid)
        lid = secrets.token_urlsafe(6)
        name = (msg.get("name") or "").strip()[:40] or f"{conn.user['username']}'s lobby"
        mx = 2 if mode == "link" else max(2, min(4, int(msg.get("max") or 4)))
        new = {"id": lid, "name": name, "host_id": uid, "mode": mode, "game": game, "max": mx, "status": "waiting",
               "created": int(time.time()), "players": {}, "chat": []}
        hub.lobbies[lid] = new
        return await hub.join(conn, new)

    if t == "join":
        target = hub.lobbies.get(msg.get("id"))
        if not target:
            return await conn.send({"t": "error", "msg": "That lobby no longer exists."})
        return await hub.join(conn, target)

    if t == "attach":  # a player iframe connecting for signalling
        conn.kind = "play"
        conn.lobby = msg.get("lobby")
        conn.tab = str(msg.get("tab") or conn.tab)[:40]
        return

    if t == "signal":  # WebRTC offer/answer/candidates: players in one lobby, or a spectator and its source
        to = int(msg.get("to") or 0)
        if (lb and to in lb["players"]) or hub.watching.get(uid) == to or hub.watching.get(to) == uid:
            await hub.to_user(to, {"t": "signal", "from": uid, "data": msg.get("data")}, kind="play")
        return

    if t == "invite-decline":
        frm = int(msg.get("from") or 0)
        await hub.to_user(frm, {"t": "info", "msg": f"{conn.user['username']} can't play right now."}, kind="ui")
        return

    if not lb:
        return await conn.send({"t": "error", "msg": "You're not in a lobby."})
    is_host = uid == lb["host_id"]

    if t == "leave":
        return await hub.leave(lb, uid)
    if t == "invite":
        to = int(msg.get("user_id") or 0)
        if to == uid or to in lb["players"]:
            return
        if not any(c.user["id"] == to and c.kind == "ui" for c in hub.conns):
            return await conn.send({"t": "error", "msg": "They're not online right now."})
        if len(lb["players"]) >= lb["max"]:
            return await conn.send({"t": "error", "msg": "Your lobby is full."})
        now = time.time()
        if now - hub.invites.get((uid, to), 0) < 15:
            return await conn.send({"t": "error", "msg": "You just invited them. Give them a moment."})
        hub.invites[(uid, to)] = now
        target = db.q1("SELECT username FROM users WHERE id=?", (to,))
        # every tab of the invitee sees it (they have no seat yet)
        out = {"t": "invite", "id": secrets.token_hex(4), "lobby": hub.public(lb), "expires": int(now) + 60,
               "from": {"id": uid, "name": conn.user["username"], "avatar": conn.user["avatar"]}}
        await asyncio.gather(*(c.send(out) for c in list(hub.conns) if c.user["id"] == to and c.kind == "ui"))
        await hub.system_chat(lb, f"{conn.user['username']} invited {target['username'] if target else 'a player'}")
        return await conn.send({"t": "invited", "user_id": to})
    if t == "chat":
        text = (msg.get("text") or "").strip()
        if text:
            await hub.add_chat(lb, conn.user, text)
        return
    if t == "slot":  # move to a free controller port (P1 stays the host's)
        want = int(msg.get("slot", -1))
        if is_host or lb["status"] != "waiting":
            return await conn.send({"t": "error", "msg": "You can only switch spots before the game starts."})
        if not 1 <= want < lb["max"] or any(p["slot"] == want for p in lb["players"].values()):
            return await conn.send({"t": "error", "msg": "That spot is taken."})
        old = lb["players"][uid]["slot"]
        lb["players"][uid]["slot"] = want
        lb["players"][uid]["ready"] = False
        await hub.system_chat(lb, f"{conn.user['username']} moved from Player {old + 1} to Player {want + 1}")
        await hub.broadcast_lobby(lb)
        return await hub.broadcast_list()
    if t == "ready":
        lb["players"][uid]["ready"] = bool(msg.get("v"))
        return await hub.broadcast_lobby(lb)
    if t == "game" and lb["mode"] == "link":      # each player picks their own game
        game = _game_summary(int(msg.get("game_id") or 0))
        if lb["status"] != "waiting":
            return await conn.send({"t": "error", "msg": "You can change games once this one has ended."})
        if not game or not link_system(game["system_id"]):
            return await conn.send({"t": "error", "msg": "The link cable works with Game Boy, Game Boy Color, Game Boy Advance, Game Gear and Neo Geo Pocket games."})
        cable = link_family(game["system_id"])
        if not is_host and cable != link_family(lb["game"]["system_id"]):
            return await conn.send({"t": "error", "msg": f"Pick a {LINK_NAMES[link_family(lb['game']['system_id']) or 'gb']} game: "
                                                         f"only those plug into {lb['game']['title']}."})
        me = lb["players"][uid]
        me["game"] = game
        me["ready"] = False
        await hub.system_chat(lb, f"{conn.user['username']} picked {game['title']} ({game['system_short']})")
        if is_host:
            lb["game"] = game
            # another kind of cable: the others' games no longer plug in, so they start with the host's
            for p in lb["players"].values():
                if p is not me and link_family((p.get("game") or game)["system_id"]) != cable:
                    p["game"] = game
                    p["ready"] = False
                    await hub.system_chat(lb, f"{p['name']} now has {game['title']} too: pick a {LINK_NAMES[cable]} game")
        await hub.broadcast_lobby(lb)
        return await hub.broadcast_list()
    if t == "game" and is_host:
        game = _game_summary(int(msg.get("game_id") or 0))
        if game:
            lb["game"] = game
            for p in lb["players"].values():
                p["ready"] = False
            await hub.system_chat(lb, f"Game changed to {game['title']} ({game['system_short']})")
            await hub.broadcast_lobby(lb)
            await hub.broadcast_list()
        return
    if t == "kick" and is_host:
        target = int(msg.get("user_id") or 0)
        if target != uid:
            await hub.leave(lb, target, "kicked")
        return
    if t == "start" and is_host:
        not_ready = [p["name"] for p in lb["players"].values() if not p["ready"] and p["id"] != uid]
        if not_ready:
            return await conn.send({"t": "error", "msg": f"Waiting for {', '.join(not_ready)} to ready up."})
        if lb["mode"] == "link" and len(lb["players"]) < 2:
            return await conn.send({"t": "error", "msg": "A link cable needs a second player."})
        if lb["mode"] == "link" and len({link_family(p["game"]["system_id"]) for p in lb["players"].values()}) > 1:
            return await conn.send({"t": "error", "msg": "Both games need the same link cable (Game Boy Advance games link only with each other, and so do Game Gear and Neo Geo Pocket games)."})
        lb["status"] = "playing"
        if lb["mode"] == "link":
            lb["link_run"] = _link_start(lb)
        _session_start(lb)
        await hub.system_chat(lb, "Game started!")
        for pid in lb["players"]:
            await hub.to_user(pid, hub.start_msg(lb, pid), kind="ui")
        await hub.broadcast_lobby(lb)
        return await hub.broadcast_list()
    if t == "end" and is_host:
        lb["status"] = "waiting"
        _session_end(lb)
        for p in lb["players"].values():
            p["ready"] = False
        await hub.system_chat(lb, "Game ended.")
        for pid in lb["players"]:
            await hub.to_user(pid, {"t": "end", "lobby": lb["id"]})
        await hub.broadcast_lobby(lb)
        return await hub.broadcast_list()


def refresh_user(uid: int):
    """A user's name/avatar changed: update their live connections, lobbies and
    everyone's player list. Must be called from the event loop."""
    u = db.q1("SELECT username, avatar FROM users WHERE id=?", (uid,))
    if not u:
        return
    for c in hub.conns:
        if c.user["id"] == uid:
            c.user = {**c.user, "avatar": u["avatar"], "username": u["username"]}
    lb = hub.user_lobby(uid)
    if lb:
        lb["players"][uid]["avatar"] = u["avatar"]
        lb["players"][uid]["name"] = u["username"]
        asyncio.create_task(hub.broadcast_lobby(lb))
    hub.presence_changed()
