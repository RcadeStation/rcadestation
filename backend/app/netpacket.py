"""LAN Play for cores with libretro's netpacket interface (Nintendo DS local wireless, through
melonDS DS): the server carries each core's packets to the other players of the lobby.

libretro leaves the connecting to the frontend: one player hosts (client id 0), the others are
clients (1, 2, ...), and a core sends a packet to one of them or to everyone (0xFFFF). Here each
player's engine holds one websocket to the lobby's relay:

  app -> server  binary: u16 LE to (0xFFFF: everyone else), then the packet
  server -> app  binary: u16 LE from, then the packet
                 text:   {"t":"you","id":n}   first, once: this player's client id
                         {"t":"join","id":n} / {"t":"leave","id":n}   (to the host only, as libretro's
                         connected/disconnected callbacks are the host's)

The lobby's host is client 0; the others are numbered as they connect and keep their number while
the lobby lasts, so a player who reconnects is the same client to the game. The relay only
forwards: it neither reads nor keeps packets.
"""
from __future__ import annotations

import asyncio
import json
import logging
import struct

from fastapi import APIRouter, WebSocket

log = logging.getLogger("rcade.netpacket")
router = APIRouter()

BROADCAST = 0xFFFF
MAX_PACKET = 64 * 1024 + 2               # (libretro: up to 64 KB a packet)
OUT_CAP = 4 * 1024 * 1024                # a player whose queue grows past this is dropped
_U16 = struct.Struct("<H")


class Peer:
    def __init__(self, ws: WebSocket, uid: int, cid: int):
        self.ws, self.uid, self.cid = ws, uid, cid
        self.q: asyncio.Queue = asyncio.Queue()
        self.queued = 0
        self.dead = False

    def send(self, msg: bytes | str) -> None:
        if self.dead:
            return
        self.queued += len(msg)
        if self.queued > OUT_CAP:
            log.info("netpacket: dropping client %d, %d bytes unread", self.cid, self.queued)
            self.dead = True
            self.q.put_nowait(None)
            return
        self.q.put_nowait(msg)

    async def write_loop(self) -> None:
        try:
            while True:
                msg = await self.q.get()
                if msg is None:
                    break
                self.queued -= len(msg)
                if isinstance(msg, str):
                    await self.ws.send_text(msg)
                else:
                    await self.ws.send_bytes(msg)
        except Exception:
            pass
        self.dead = True
        try:
            await self.ws.close()
        except Exception:
            pass


class Room:
    """One lobby's relay."""

    def __init__(self, lobby_id: str, host_uid: int):
        self.id, self.host_uid = lobby_id, host_uid
        self.ids: dict[int, int] = {host_uid: 0}     # user -> client id, for the lobby's life
        self.peers: dict[int, Peer] = {}             # client id -> connected player

    def cid_for(self, uid: int) -> int:
        if uid not in self.ids:
            self.ids[uid] = max(self.ids.values()) + 1
        return self.ids[uid]

    def forward(self, src: Peer, data: bytes) -> None:
        if len(data) < 2 or len(data) > MAX_PACKET:
            return
        (to,) = _U16.unpack_from(data)
        out = _U16.pack(src.cid) + data[2:]
        if to == BROADCAST:
            for cid, p in self.peers.items():
                if cid != src.cid:
                    p.send(out)
        else:
            p = self.peers.get(to)
            if p and p is not src:
                p.send(out)

    def to_host(self, msg: dict) -> None:
        host = self.peers.get(0)
        if host:
            host.send(json.dumps(msg))


rooms: dict[str, Room] = {}


def end_lobby(lobby_id: str) -> None:
    room = rooms.pop(lobby_id, None)
    for p in list(room.peers.values()) if room else ():
        p.dead = True
        p.q.put_nowait(None)


def drop_player(lobby_id: str, uid: int) -> None:
    room = rooms.get(lobby_id)
    cid = room.ids.get(uid) if room else None
    p = room.peers.get(cid) if cid is not None else None
    if p:
        p.dead = True
        p.q.put_nowait(None)


async def serve(room: Room, ws: WebSocket, uid: int) -> None:
    cid = room.cid_for(uid)
    old = room.peers.get(cid)
    if old:                                  # (the same player again: the newer connection wins)
        old.dead = True
        old.q.put_nowait(None)
    peer = room.peers[cid] = Peer(ws, uid, cid)
    writer = asyncio.create_task(peer.write_loop())
    peer.send(json.dumps({"t": "you", "id": cid}))
    if cid == 0:
        for other in room.peers:             # (the host came after some players)
            if other != 0:
                peer.send(json.dumps({"t": "join", "id": other}))
    else:
        room.to_host({"t": "join", "id": cid})
    log.info("netpacket: user %s is client %d in lobby %s", uid, cid, room.id)
    try:
        while not peer.dead:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data:
                room.forward(peer, data)
    except Exception:
        pass
    finally:
        peer.dead = True
        peer.q.put_nowait(None)
        await writer
        if room.peers.get(cid) is peer:
            del room.peers[cid]
            if cid != 0:
                room.to_host({"t": "leave", "id": cid})
        log.info("netpacket: client %d left lobby %s", cid, room.id)


@router.websocket("/api/lobbies/{lobby_id}/netpacket")
async def netpacket_ws(ws: WebSocket, lobby_id: str):
    from .adhoc import _ws_user
    from .lobby import hub
    user = _ws_user(ws)
    lb = hub.lobbies.get(lobby_id)
    await ws.accept()                        # (accepted first, so the app sees the close code)
    if not user:
        return await ws.close(code=4401)
    if not lb or user["id"] not in lb["players"]:
        return await ws.close(code=4403)
    room = rooms.get(lobby_id)
    if not room:
        room = rooms[lobby_id] = Room(lobby_id, lb["host_id"])
    await serve(room, ws, user["id"])
