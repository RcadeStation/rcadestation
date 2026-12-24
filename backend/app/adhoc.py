"""PSP ad hoc play over the internet, for the desktop app's PPSSPP.

PPSSPP's online ad hoc talks to two servers at one address:

- "ctl" (adhocctl, the PRO ad hoc server, port 27312): finding each other.
  A player logs in with their PSP's MAC, nickname and game code, joins a
  group (a game's room), scans for rooms and chats. This is a port of
  PPSSPP's own server (Core/HLE/proAdhocServer.cpp), without its database and
  status page.
- "po" (the aemu postoffice, port 27313): the games' own traffic. Every PSP
  socket is one TCP connection, named by MAC and port, and the server passes
  packets between them, so nobody needs port forwarding. This follows
  ext/aemu_postoffice (design.md, server_cpp and server_njs) byte for byte.

Our server sits behind Cloudflare, which only passes websockets, so the app
listens on those ports itself and carries each TCP connection over its own
websocket (binary frames are the raw bytes; a close is a close, both ways).
The protocol code here only sees a byte stream (Stream), so the same code
serves the websockets and plain TCP (tests, and PPSSPP's own test client).

Everything lives in a lobby's space: players in different lobbies never see
each other, and a space goes away with its last connection or its lobby.
Behind the tunnel all players would share one IP, so each login gets an
address of its own in the space (10.13.0.n), used in every packet about them.
"""
from __future__ import annotations

import asyncio
import os
import logging
import struct
import time

from fastapi import APIRouter, WebSocket

log = logging.getLogger("rcade.adhoc")
router = APIRouter()

KINDS = ("ctl", "po")
MAX_CTL = 16             # logins per lobby (a PSP game has at most 16 players)
MAX_PO = 256             # postoffice sockets per lobby (games open a handful per player)
OUT_CAP = 512_000        # bytes waiting for a slow reader before it's dropped (the reference's limit)
IN_CAP = 128 * 1024      # bytes of one unfinished packet (the largest PTP block is 100 KiB)
CTL_TIMEOUT = 15         # seconds of silence before a login is dropped (PPSSPP pings every 2)
PO_INIT_TIMEOUT = 20     # seconds a new postoffice socket has to say what it is
PO_CONNECT_RETRIES = 8   # a connect waits 8 x 250 ms for its listener to appear
PO_ACCEPT_TIMEOUT = 20   # seconds a connect waits for the other side to accept
WRITE_TIMEOUT = 30       # seconds one write may take before the connection is given up
SHUTDOWN_MESSAGE = b"ADHOC SERVER HUB IS SHUTTING DOWN!"


# ---------------------------------------------------------------- logging
# A busy lobby makes many connections; a few lines a minute is plenty.
_log_window = [0.0, 0]


def _note(msg: str, *args) -> None:
    now = time.monotonic()
    if now - _log_window[0] > 60:
        _log_window[:] = [now, 0]
    _log_window[1] += 1
    log.log(logging.INFO if _log_window[1] <= 20 else logging.DEBUG, msg, *args)


def _mac(b: bytes) -> str:
    return ":".join(f"{x:02x}" for x in b[:6])


# ---------------------------------------------------------------- streams
class Stream:
    """An ordered byte stream: read() returns b"" at the end."""

    async def read(self) -> bytes:
        raise NotImplementedError

    async def write(self, data: bytes) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError


class TcpStream(Stream):
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer

    async def read(self) -> bytes:
        return await self.reader.read(65536)

    async def write(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def close(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except Exception:
            pass


class WsStream(Stream):
    """One TCP connection carried over a websocket: binary frames are its bytes."""

    def __init__(self, ws: WebSocket):
        self.ws = ws

    async def read(self) -> bytes:
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return b""
            data = msg.get("bytes")
            if data:
                return data
            # (text frames and empty frames carry nothing)

    async def write(self, data: bytes) -> None:
        await self.ws.send_bytes(data)

    async def close(self) -> None:
        try:
            await self.ws.close()
        except Exception:
            pass


class Link:
    """One connection to a player: what we send waits in a buffer that a writer
    task drains, so one slow player never holds up anyone else's packets. A
    player who lets OUT_CAP pile up is dropped, as the reference server does."""

    def __init__(self, stream: Stream, space: "Space", uid: int):
        self.stream, self.space, self.uid = stream, space, uid
        self.buf = bytearray()
        self.wake = asyncio.Event()
        self.closing = False
        self.on_overflow = self.close

    def send(self, data: bytes) -> None:
        if self.closing:
            return
        self.buf += data
        self.wake.set()
        if len(self.buf) > OUT_CAP:      # (they've stopped reading: what's queued is no use to them)
            _note("adhoc: dropping a connection in lobby %s, %d bytes unread", self.space.id, len(self.buf))
            self.buf.clear()
            self.on_overflow()

    def close(self) -> None:
        """Send what's queued, then close."""
        self.closing = True
        self.wake.set()

    async def write_loop(self) -> None:
        try:
            while True:
                await self.wake.wait()
                self.wake.clear()
                while self.buf:
                    chunk = bytes(self.buf)
                    self.buf.clear()
                    # (a reader that never takes its bytes would hold the link open forever)
                    await asyncio.wait_for(self.stream.write(chunk), WRITE_TIMEOUT)
                if self.closing:
                    break
        except Exception:
            self.closing = True
        await self.stream.close()


async def serve(kind: str, lobby_id: str, uid: int, stream: Stream) -> None:
    """Run one connection until either side closes it."""
    space = spaces.get(lobby_id) or Space(lobby_id)
    spaces[lobby_id] = space
    link = Link(stream, space, uid)
    space.links.add(link)
    conn = CtlUser(link) if kind == "ctl" else PoSession(link)
    writer = asyncio.create_task(link.write_loop())
    reader = asyncio.create_task(_read_loop(conn, stream, CTL_TIMEOUT if kind == "ctl" else None))
    try:
        await writer                  # (ends once the link is closed and flushed)
    finally:
        reader.cancel()
        conn.gone()
        space.links.discard(link)
        if not space.links and spaces.get(lobby_id) is space:
            del spaces[lobby_id]


async def _read_loop(conn, stream: Stream, timeout: float | None) -> None:
    try:
        while not conn.link.closing:
            data = await (asyncio.wait_for(stream.read(), timeout) if timeout else stream.read())
            if not data:
                break
            conn.feed(data)
    except asyncio.CancelledError:
        raise
    except Exception:                 # (a timeout, or the connection broke)
        pass
    conn.eof()


# ---------------------------------------------------------------- spaces
class Space:
    """Everything one lobby's players share."""

    def __init__(self, lobby_id: str):
        self.id = lobby_id
        self.links: set[Link] = set()
        self.users: list[CtlUser] = []           # newest first, as the reference keeps them
        self.games: dict[bytes, Game] = {}
        self.sessions: dict[tuple, PoSession] = {}
        self.po_count = 0


spaces: dict[str, Space] = {}


def end_lobby(lobby_id: str) -> None:
    """The lobby is over: tell players in a room, as the reference does when it
    shuts down, then close everything."""
    space = spaces.get(lobby_id)
    if not space:
        return
    for u in space.users:
        if u.group:
            u.link.send(_chat(SHUTDOWN_MESSAGE, bytes(128)))
    for link in list(space.links):
        link.close()


def drop_player(lobby_id: str, uid: int) -> None:
    """A player left the lobby: their PSP leaves the network too."""
    space = spaces.get(lobby_id)
    for link in list(space.links) if space else ():
        if link.uid == uid:
            link.close()


# ---------------------------------------------------------------- adhocctl
OP_PING, OP_LOGIN, OP_CONNECT, OP_DISCONNECT, OP_SCAN, OP_SCAN_COMPLETE, OP_CONNECT_BSSID, OP_CHAT = range(8)
LOGIN_LEN = 1 + 6 + 128 + 9      # SceNetAdhocctlLoginPacketC2S
CONNECT_LEN = 1 + 8              # SceNetAdhocctlConnectPacketC2S
CHAT_LEN = 1 + 64                # SceNetAdhocctlChatPacketC2S

# Region versions of a game that play together share one code (the reference's crosslinks).
CROSSLINKS = dict(x.encode().split(b">") for x in (
    "ULES01408>ULUS10511 NPJH50263>ULUS10511 ULJM05492>NPUH10023 NPJH50401>ULUS10579 ULES01230>ULUS10516"
    " ULJM05034>ULUS10121 ULES00469>ULUS10121 ULJM05316>ULUS10121 ULJM05181>ULUS10319 ULJM05319>ULUS10319"
    " ULES00959>ULUS10319 ULES00643>ULUS10218 ULES01505>ULUS10566 NPJH50377>ULUS10566 ULES01270>ULUS10437"
    " ULJM05262>ULUS10437 ULJS00049>ULUS10081 ULKS46085>ULUS10081 ULES00309>ULUS10081 ULJS00107>ULUS10234"
    " ULES00789>ULUS10234 ULES01456>ULUS10537 ULES00569>ULUS10177 UCJS10101>UCUS98701 UCES01420>UCUS98701"
    " UCES01312>UCUS98740 NPHG00025>UCUS98740 ULES01519>ULUS10563 NPJH50352>ULUS10563 UCES01245>UCUS98632"
    " UCES00543>UCUS98645 ULJS00250>NPJH50107 ULJS19048>NPJH50107 NPJH50465>ULJM05933 ULES00642>ULUS10298"
    " ULJM05767>ULES01507 ULUS10479>ULES01507 ULES00565>ULUS10180 ULES00566>ULUS10180 ULJM05202>ULUS10180"
    " ULES01372>NPJH50045 ULUS10509>NPJH50045 ULES00645>ULUS10202 ULJM05193>ULUS10202 ULES01003>ULUS10290"
    " ULJM05261>ULUS10290 ULES01144>ULUS10383 ULJS00180>ULUS10383 UCES01327>UCUS98741 UCJS10112>UCUS98741"
    " UCAS40306>UCUS98741 ULJM05066>ULUS10084 ULES00318>ULUS10084 ULJM05156>ULUS10266 ULES00851>ULUS10266"
    " ULES01213>ULUS10391 ULJM05500>ULUS10391 ULES01026>ULUS10340 ULJM05403>ULUS10376 ULJM05612>ULUS10376"
    " ULES01145>ULUS10376 ULES00262>ULUS10064 ULJM05440>ULUS10438 ULKS46164>ULUS10438 ULES01540>ULUS10586"
    " ULES01541>ULUS10586 ULES01542>ULUS10586 ULAS42289>ULUS10586 UCJS10089>UCUS98732 PSPJ30000>UCUS98732"
    " UCES01177>UCUS98732 UCJS18036>UCUS98732 UCES01421>UCUS98751 NPJG00122>UCUS98751 ULJM05309>ULUS10410"
    " ULES01218>ULUS10410 ULJM08023>ULUS10410 ULJM05493>ULUS10529 ULJM08030>ULUS10529 ULES01439>ULUS10529"
    " UCES01184>UCJS10090 UCUS98668>UCJS10090 ULUS10233>ULES00670 UCES00038>UCUS98615 UCJS10102>UCUS98615"
    " UCES01242>UCUS98716 NPJG00035>UCUS98716 ULES00618>ULUS10194 ULJS00098>UCES00758 ULUS10269>UCES00758"
    " ULES01298>ULUS10457 ULJS00202>ULUS10457 ULES01402>ULUS10513 ULJM05812>ULUS10513 ULJM05082>ULUS10062"
    " ULES00235>ULUS10062 ULJM05225>ULUS10062 ULJS00383>NPJH50426 ULES01376>ULUS10466 NPJH50184>ULUS10466"
    " ULJS00224>ULUS10466 ULES01495>ULUS10548 ULES00046>ULUS10003 ULJM05087>ULUS10003 ULKS46015>ULUS10003"
    " ULES00301>ULUS10086 ULJM05179>ULUS10086 ULKS46069>ULUS10086 ULES00763>ULUS10246 ULES00991>ULUS10321"
    " NPEH00019>NPUH10045 ULES00268>ULUS10065 ULES00819>ULUS10260 ULUS10555>ULJM05734 ULES01474>ULJM05734"
).split())

_CODE_CHARS = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_GROUP_CHARS = _CODE_CHARS | set(b"abcdefghijklmnopqrstuvwxyz")


class Game:
    def __init__(self, code: bytes):
        self.code = code
        self.players = 0
        self.groups: list[Group] = []            # newest first


class Group:
    def __init__(self, game: Game, name: bytes):
        self.game, self.name = game, name
        self.players: list[CtlUser] = []         # newest first: the last one founded it


def _cstr(b: bytes) -> bytes:
    """What strncmp/strcpy see: up to the first NUL."""
    return b.split(b"\0", 1)[0]


def _chat(message: bytes, name: bytes) -> bytes:
    return bytes([OP_CHAT]) + message.ljust(64, b"\0") + name


class CtlUser:
    def __init__(self, link: Link):
        self.link = link
        self.space = link.space
        self.ip = b""
        self.mac = self.name = b""
        self.game: Game | None = None
        self.group: Group | None = None
        self.rx = bytearray()
        self.out = False
        link.on_overflow = self.logout
        if len(self.space.users) >= MAX_CTL:
            _note("adhoc: lobby %s is full", self.space.id)
            self.out = True
            link.close()
            return
        used = {u.ip for u in self.space.users}
        n = next(i for i in range(1, MAX_CTL + 2) if bytes((10, 13, 0, i)) not in used)
        self.ip = bytes((10, 13, 0, n))
        self.space.users.insert(0, self)

    # -- stream
    def feed(self, data: bytes) -> None:
        if self.out:
            return
        self.rx += data
        if len(self.rx) > IN_CAP:
            return self.logout()
        while self.rx and not self.out:
            op = self.rx[0]
            if self.game is None:                # waiting for the login
                if op != OP_LOGIN:
                    return self.logout()
                if len(self.rx) < LOGIN_LEN:
                    return
                self.login(self._take(LOGIN_LEN))
            elif op == OP_PING:
                self._take(1)
            elif op == OP_CONNECT:
                if len(self.rx) < CONNECT_LEN:
                    return
                self.connect(self._take(CONNECT_LEN)[1:])
            elif op == OP_DISCONNECT:
                self._take(1)
                self.disconnect()
            elif op == OP_SCAN:
                self._take(1)
                self.scan()
            elif op == OP_CHAT:
                if len(self.rx) < CHAT_LEN:
                    return
                self.chat(_cstr(self._take(CHAT_LEN)[1:64]))
            else:
                return self.logout()

    def _take(self, n: int) -> bytes:
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def eof(self) -> None:
        self.logout()

    def gone(self) -> None:
        self.logout()

    # -- the reference server's handlers
    def login(self, pkt: bytes) -> None:
        mac, name, code = pkt[1:7], pkt[7:135], pkt[135:144]
        if (not all(c in _CODE_CHARS for c in code) or mac in (b"\xff" * 6, b"\0" * 6) or name[0] == 0):
            _note("adhoc: bad login in lobby %s", self.space.id)
            return self.logout()
        code = CROSSLINKS.get(code, code)
        game = self.space.games.get(code)
        if not game:
            game = self.space.games[code] = Game(code)
        self.mac, self.name, self.game = mac, name, game
        game.players += 1
        _note("adhoc: %s (%s, %s) playing %s in lobby %s", _cstr(name).decode(errors="replace"), _mac(mac),
              ".".join(map(str, self.ip)), code.decode(), self.space.id)

    def connect(self, name: bytes) -> None:
        if not all(c in _GROUP_CHARS for c in _cstr(name)) or self.group:
            return self.logout()                 # (a bad name, or already in a room)
        g = next((g for g in self.game.groups if _cstr(g.name) == _cstr(name)), None)
        if not g:
            g = Group(self.game, name)
            self.game.groups.insert(0, g)
        bssid = self.mac
        for peer in g.players:
            peer.link.send(self._connect_pkt())
            self.link.send(peer._connect_pkt())
            bssid = peer.mac                     # (ends on the founder)
        g.players.insert(0, self)
        self.group = g
        self.link.send(bytes([OP_CONNECT_BSSID]) + bssid)
        _note("adhoc: %s joined room %s (%d in it) in lobby %s", _cstr(self.name).decode(errors="replace"),
              _cstr(name).decode(errors="replace"), len(g.players), self.space.id)

    def _connect_pkt(self) -> bytes:
        return bytes([OP_CONNECT]) + self.name + self.mac + self.ip

    def disconnect(self) -> None:
        if not self.group:
            return self.logout()
        self._leave_group()

    def _leave_group(self) -> None:
        g, self.group = self.group, None
        g.players.remove(self)
        for peer in g.players:
            peer.link.send(bytes([OP_DISCONNECT]) + self.ip)
        if not g.players:
            g.game.groups.remove(g)

    def scan(self) -> None:
        if self.group:
            return self.logout()
        for g in self.game.groups:
            self.link.send(bytes([OP_SCAN]) + g.name + g.players[-1].mac)
        self.link.send(bytes([OP_SCAN_COMPLETE]))
        _note("adhoc: %s looked for rooms in lobby %s: %d", _cstr(self.name).decode(errors="replace"),
              self.space.id, len(self.game.groups))

    def chat(self, message: bytes) -> None:
        if not self.group:
            return self.logout()
        for peer in self.group.players:
            if peer is not self:
                peer.link.send(_chat(message, self.name))

    def logout(self) -> None:
        if self.out:
            return
        self.out = True
        if self.group:
            self._leave_group()
        if self.game:
            self.game.players -= 1
            if not self.game.players:
                self.space.games.pop(self.game.code, None)
        if self in self.space.users:
            self.space.users.remove(self)
        self.link.close()


# ---------------------------------------------------------------- postoffice
INIT_PDP, INIT_LISTEN, INIT_CONNECT, INIT_ACCEPT = range(4)
INIT = struct.Struct("<i8sH8sH")         # aemu_postoffice_init (24 bytes)
PDP = struct.Struct("<8sHI")             # aemu_postoffice_pdp (14)
PTP = struct.Struct("<I")                # aemu_postoffice_ptp_data (4)
PDP_BLOCK_MAX = 10 * 1024
PTP_BLOCK_MAX = 50 * 1024


def _port_pkt(addr: bytes, port: int) -> bytes:
    """aemu_postoffice_ptp_connect: whose socket this is (8 + 2 bytes)."""
    return addr[:6] + b"\0\0" + struct.pack("<H", port)


class PoSession:
    """One postoffice socket. Sessions are named as the reference names them:
    ("PDP", mac, port), ("LISTEN", mac, port), and ("CONNECT"/"ACCEPT", own mac,
    own port, other mac, other port)."""

    def __init__(self, link: Link):
        self.link = link
        self.space = link.space
        self.mode = -1                   # until the init packet
        self.key: tuple | None = None
        self.src = self.dst = b""
        self.sport = self.dport = 0
        self.peer: PoSession | None = None
        self.waiting = False             # a connect not yet accepted
        self.rx = bytearray()
        self.need = 0                    # size of the packet being read (0: a header comes next)
        self.target: tuple | None = None
        self.dead = False
        self.timer: asyncio.TimerHandle | asyncio.Task | None = None
        link.on_overflow = self.close
        if self.space.po_count >= MAX_PO:
            _note("adhoc: lobby %s has too many sockets", self.space.id)
            self.dead = True
            link.close()
            return
        self.space.po_count += 1
        self.timer = asyncio.get_running_loop().call_later(PO_INIT_TIMEOUT, self._init_timeout)

    def _init_timeout(self) -> None:
        if self.mode == -1:
            self.close()

    # -- stream
    def feed(self, data: bytes) -> None:
        if self.dead or self.mode == INIT_LISTEN:     # (a listener's input is ignored)
            return
        self.rx += data
        if len(self.rx) > IN_CAP:
            _note("adhoc: socket in lobby %s sent too much at once", self.space.id)
            return self.close()
        if self.mode == -1:
            if self.key is None and len(self.rx) >= INIT.size:
                self._init(INIT.unpack(self._take(INIT.size)))
            return
        self.pump()

    def _take(self, n: int) -> bytes:
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def eof(self) -> None:
        self.close()

    def gone(self) -> None:
        self.close()

    # -- setting up
    def _init(self, init: tuple) -> None:
        kind, self.src, self.sport, self.dst, self.dport = init
        src, dst = self.src[:6], self.dst[:6]
        self.key = ()                    # (an init has been read)
        if kind == INIT_PDP:
            self._register(INIT_PDP, ("PDP", src, self.sport))
        elif kind == INIT_LISTEN:
            self.rx.clear()
            self._register(INIT_LISTEN, ("LISTEN", src, self.sport))
        elif kind == INIT_CONNECT:
            self._cancel_timer()
            self.timer = asyncio.get_running_loop().create_task(self._find_listener())
        elif kind == INIT_ACCEPT:
            other = self.space.sessions.get(("CONNECT", dst, self.dport, src, self.sport))
            if not other or not other.waiting:
                return self.close()
            self._register(INIT_ACCEPT, ("ACCEPT", src, self.sport, dst, self.dport))
            self.peer, other.peer = other, self
            other.waiting = False
            other._cancel_timer()
            other.link.send(_port_pkt(self.src, self.sport))
            self.link.send(_port_pkt(self.dst, self.dport))
            other.pump()
            self.pump()
        else:
            self.close()

    async def _find_listener(self) -> None:
        listen_key = ("LISTEN", self.dst[:6], self.dport)
        for _ in range(PO_CONNECT_RETRIES + 1):
            listener = self.space.sessions.get(listen_key)
            if listener:
                break
            await asyncio.sleep(0.25)
        else:
            return self.close()
        if self.dead:
            return
        self.timer = None
        self._register(INIT_CONNECT, ("CONNECT", self.src[:6], self.sport, self.dst[:6], self.dport))
        self.waiting = True
        listener.link.send(_port_pkt(self.src, self.sport))
        self.timer = asyncio.get_running_loop().call_later(PO_ACCEPT_TIMEOUT, self._accept_timeout)

    def _accept_timeout(self) -> None:
        if self.waiting:
            self.close()

    def _register(self, mode: int, key: tuple) -> None:
        """A newer socket with the same name replaces the old one (as in the reference)."""
        self._cancel_timer()
        old = self.space.sessions.get(key)
        if old:
            old.close()
        self.mode, self.key = mode, key
        self.space.sessions[key] = self
        if os.environ.get("RCADE_ADHOC_TRACE"):
            log.info("adhoc trace: %s %s:%d in lobby %s", key[0], _mac(key[1]), key[2], self.space.id)
        self.pump()

    # -- traffic
    def pump(self) -> None:
        if self.mode == INIT_PDP:
            self._pump_pdp()
        elif self.mode in (INIT_CONNECT, INIT_ACCEPT) and self.peer and not self.waiting:
            self._pump_ptp()

    def _pump_pdp(self) -> None:
        while not self.dead:
            if not self.need:
                if len(self.rx) < PDP.size:
                    return
                addr, port, size = PDP.unpack(self._take(PDP.size))
                if size > PDP_BLOCK_MAX * 2:
                    return self.close()
                self.target, self.need = ("PDP", addr[:6], port), size
                if size:
                    continue
            if len(self.rx) < self.need:
                return
            data, self.need = self._take(self.need), 0
            to = self.space.sessions.get(self.target)
            if to:                       # (nobody there: dropped, like a lost datagram)
                to.link.send(PDP.pack(self.src[:6], self.sport, len(data)) + data)
            if os.environ.get("RCADE_ADHOC_TRACE"):
                log.info("adhoc trace: %s:%d -> %s:%d %d bytes %s", _mac(self.src[:6]), self.sport,
                         _mac(self.target[1]), self.target[2], len(data), "sent" if to else "nobody there")

    def _pump_ptp(self) -> None:
        while not self.dead:
            if not self.need:
                if len(self.rx) < PTP.size:
                    return
                (size,) = PTP.unpack(self._take(PTP.size))
                if size > PTP_BLOCK_MAX * 2:
                    return self.close()
                self.need = size
                if size:
                    continue
            if len(self.rx) < self.need:
                return
            data, self.need = self._take(self.need), 0
            if self.peer:
                self.peer.link.send(PTP.pack(len(data)) + data)

    # -- the end
    def _cancel_timer(self) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def close(self) -> None:
        """Close this socket, and its other end for a PTP pair."""
        if self.dead:
            return
        self.dead = True
        self.waiting = False
        self.space.po_count -= 1
        self._cancel_timer()
        if self.key and self.space.sessions.get(self.key) is self:
            del self.space.sessions[self.key]
        self.link.close()
        peer, self.peer = self.peer, None
        if peer:
            peer.close()


# ---------------------------------------------------------------- endpoints
def _ws_user(ws: WebSocket) -> dict | None:
    """The desktop app's engine signs in with its Bearer token (no cookie, no
    Origin); a page from this site may use its cookie, as the lobby socket does."""
    from . import auth
    from .lobby import _user_from_ws
    tok = auth.bearer(ws)
    return auth.user_for_token(tok) if tok else _user_from_ws(ws)


@router.websocket("/api/lobbies/{lobby_id}/adhoc/{kind}")
async def adhoc_ws(ws: WebSocket, lobby_id: str, kind: str):
    from .lobby import hub
    user = _ws_user(ws)
    lb = hub.lobbies.get(lobby_id)
    await ws.accept()                    # (accepted first, so the app sees the close code)
    if kind not in KINDS:
        return await ws.close(code=4404)
    if not user:
        return await ws.close(code=4401)
    if not lb or user["id"] not in lb["players"]:
        return await ws.close(code=4403)
    await serve(kind, lobby_id, user["id"], WsStream(ws))


async def tcp_server(kind: str, lobby_id: str, host: str = "127.0.0.1", port: int = 0) -> asyncio.Server:
    """Plain TCP, for tests and PPSSPP's own test client."""
    async def on_conn(reader, writer):
        await serve(kind, lobby_id, 0, TcpStream(reader, writer))
    return await asyncio.start_server(on_conn, host, port)
