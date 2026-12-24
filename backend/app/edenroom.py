"""LAN Play for the Switch (Eden): a lobby's players meet in an Eden room, the multiplayer
server Eden's local wireless (LDN) games talk through.

The server runs the room itself, Eden's own eden-room program, one per lobby, on a port only it
can reach (127.0.0.1); nobody needs a port forwarded. Each player's app carries its Eden's
datagrams to the room over one websocket:

  app <-> server   binary: one UDP datagram, as Eden sent it (or as the room answered)

and the server sends each player's datagrams from a UDP socket of their own, so the room sees
every player as a member of its own. The room stops a minute after its last player left.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import stat
import urllib.request

from fastapi import APIRouter, WebSocket

from .config import DATA_DIR

log = logging.getLogger("rcade.edenroom")
router = APIRouter()

EDEN_VERSION = "v0.2.1"
ROOM_URL = f"https://stable.eden-emu.dev/{EDEN_VERSION}/eden-room-x86_64-unknown-linux-musl"
ROOM_BIN = DATA_DIR / "tools" / f"eden-room-{EDEN_VERSION}"
IDLE_SECS = 60
MAX_DATAGRAM = 65536

_fetch_lock = asyncio.Lock()


async def room_program() -> str:
    """Eden's room program, downloaded once from Eden's own release."""
    async with _fetch_lock:
        if not ROOM_BIN.is_file():
            ROOM_BIN.parent.mkdir(parents=True, exist_ok=True)
            tmp = ROOM_BIN.with_suffix(".part")

            def get():
                req = urllib.request.Request(ROOM_URL, headers={"User-Agent": "RcadeStation"})
                with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
            await asyncio.to_thread(get)
            tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.replace(tmp, ROOM_BIN)
            log.info("edenroom: got %s", ROOM_BIN.name)
    return str(ROOM_BIN)


def _free_udp_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Room:
    """One lobby's eden-room process."""

    def __init__(self, lobby_id: str):
        self.id = lobby_id
        self.port = 0
        self.proc: asyncio.subprocess.Process | None = None
        self.players = 0
        self.stopper: asyncio.Task | None = None

    async def start(self, game: str) -> None:
        if self.proc and self.proc.returncode is None:
            return
        prog = await room_program()
        self.port = _free_udp_port()
        self.proc = await asyncio.create_subprocess_exec(
            prog, "--room-name", f"RcadeStation {self.id}", "--preferred-game", game or "Switch",
            "--bind-address", "127.0.0.1", "--port", str(self.port), "--max-members", "16",
            "--ban-list-file", str(ROOM_BIN.parent / f"eden-room-{self.id}.bans"),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.sleep(0.5)             # (the room opens its port)
        log.info("edenroom: room for lobby %s on port %d", self.id, self.port)

    def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
        self.proc = None
        try:
            (ROOM_BIN.parent / f"eden-room-{self.id}.bans").unlink(missing_ok=True)
        except OSError:
            pass
        log.info("edenroom: room for lobby %s stopped", self.id)

    def joined(self) -> None:
        self.players += 1
        if self.stopper:
            self.stopper.cancel()
            self.stopper = None

    def left(self) -> None:
        self.players -= 1
        if self.players <= 0:
            async def later():
                await asyncio.sleep(IDLE_SECS)
                if self.players <= 0:
                    self.stop()
                    rooms.pop(self.id, None)
            self.stopper = asyncio.create_task(later())


rooms: dict[str, Room] = {}


class _Player(asyncio.DatagramProtocol):
    """A player's own UDP socket to the room: what the room sends back goes to their websocket."""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.out: asyncio.Queue = asyncio.Queue(maxsize=4096)

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            self.out.put_nowait(data)
        except asyncio.QueueFull:
            pass                              # (a player far behind loses datagrams, as on a LAN)


@router.websocket("/api/lobbies/{lobby_id}/eden-room")
async def eden_room_ws(ws: WebSocket, lobby_id: str):
    from .adhoc import _ws_user
    from .lobby import hub
    user = _ws_user(ws)
    lb = hub.lobbies.get(lobby_id)
    await ws.accept()
    if not user:
        return await ws.close(code=4401)
    if not lb or user["id"] not in lb["players"]:
        return await ws.close(code=4403)
    room = rooms.get(lobby_id)
    if not room:
        room = rooms[lobby_id] = Room(lobby_id)
    room.joined()
    transport = None
    try:
        try:
            game = lb.get("game") or {}
            await room.start(str(game.get("title") if isinstance(game, dict) else "") or "Switch")
        except Exception as e:
            log.warning("edenroom: couldn't start a room: %s", e)
            return await ws.close(code=1011)
        loop = asyncio.get_running_loop()
        transport, proto = await loop.create_datagram_endpoint(
            lambda: _Player(ws), remote_addr=("127.0.0.1", room.port))

        async def to_app():
            while True:
                await ws.send_bytes(await proto.out.get())
        sender = asyncio.create_task(to_app())
        log.info("edenroom: user %s joined the room of lobby %s", user["id"], lobby_id)
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data and len(data) <= MAX_DATAGRAM:
                    transport.sendto(data)
        except Exception:
            pass
        finally:
            sender.cancel()
    finally:
        if transport:
            transport.close()
        room.left()
        log.info("edenroom: user %s left the room of lobby %s", user["id"], lobby_id)
