"""PSP ad hoc servers (adhocctl + aemu postoffice). Run with: cd backend && python -m pytest tests

Fake PSPs build their packets with struct exactly as PPSSPP does (proAdhoc.h,
aemu_postoffice_packets.h). The last test builds PPSSPP's own postoffice
client and its test program and runs them against our server.
"""
import asyncio
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app import adhoc, auth, db, lobby  # noqa: E402

MAC_A, MAC_B, MAC_C = bytes.fromhex("aabbcc112233"), bytes.fromhex("bbccdd112233"), bytes.fromhex("ccddee112233")


@pytest.fixture(autouse=True)
def fresh():
    adhoc.spaces.clear()
    yield
    adhoc.spaces.clear()


def run(coro):
    asyncio.run(asyncio.wait_for(coro, 30))


async def servers(lobby_id):
    ctl = await adhoc.tcp_server("ctl", lobby_id)
    po = await adhoc.tcp_server("po", lobby_id)
    return ctl.sockets[0].getsockname()[1], po.sockets[0].getsockname()[1], (ctl, po)


class Peer:
    """A raw TCP client."""

    @classmethod
    async def open(cls, port):
        self = cls()
        self.r, self.w = await asyncio.open_connection("127.0.0.1", port)
        return self

    def send(self, data):
        self.w.write(data)

    async def recv(self, n, timeout=3):
        return await asyncio.wait_for(self.r.readexactly(n), timeout)

    async def nothing(self, wait=0.3):
        """Nothing arrives (and the connection is still open)."""
        try:
            got = await asyncio.wait_for(self.r.read(1), wait)
        except asyncio.TimeoutError:
            return True
        raise AssertionError(f"unexpected {got!r}")

    async def closed(self, timeout=4):
        return await asyncio.wait_for(self.r.read(1), timeout) == b""

    def close(self):
        self.w.close()


# ---------------------------------------------------------------- adhocctl packets (proAdhoc.h)
def login(mac, name, code):
    return struct.pack("<B6s128s9s", 1, mac, name, code)


def connect(group):
    return struct.pack("<B8s", 2, group)


def chat(text):
    return struct.pack("<B64s", 7, text)


def ip(n):
    return bytes((10, 13, 0, n))


async def ctl_user(port, mac, name, code=b"ULUS10511"):
    p = await Peer.open(port)
    p.send(login(mac, name, code))
    return p


async def expect_connect(p, name, mac, n):
    pkt = await p.recv(1 + 128 + 6 + 4)
    assert pkt == struct.pack("<B128s6s4s", 2, name, mac, ip(n))


def test_ctl_two_players_find_each_other():
    async def main():
        ctl, _, srv = await servers("L1")
        a = await ctl_user(ctl, MAC_A, b"ann")
        b = await ctl_user(ctl, MAC_B, b"bob", b"ULES01408")   # (EU copy: crosslinked to ULUS10511)
        await asyncio.sleep(0.1)
        a.send(b"\x00")                                        # a ping is fine
        a.send(connect(b"ROOM1"))
        assert await a.recv(7) == b"\x06" + MAC_A              # alone: the BSSID is our own
        b.send(connect(b"ROOM1"))
        await expect_connect(a, b"bob", MAC_B, 2)
        await expect_connect(b, b"ann", MAC_A, 1)
        assert await b.recv(7) == b"\x06" + MAC_A              # the founder's

        c = await ctl_user(ctl, MAC_C, b"cat")                 # not in a room: scans
        c.send(b"\x04")
        assert await c.recv(15) == struct.pack("<B8s6s", 4, b"ROOM1", MAC_A)
        assert await c.recv(1) == b"\x05"

        a.send(chat(b"hello there"))
        assert await b.recv(193) == struct.pack("<B64s128s", 7, b"hello there", b"ann")
        await a.nothing()
        await c.nothing()

        b.send(b"\x03")                                        # leaves the room
        assert await a.recv(5) == b"\x03" + ip(2)
        b.send(b"\x04")                                        # and can scan again
        assert await b.recv(15) == struct.pack("<B8s6s", 4, b"ROOM1", MAC_A)
        assert await b.recv(1) == b"\x05"

        b.send(connect(b"ROOM1"))
        await expect_connect(a, b"bob", MAC_B, 2)
        await expect_connect(b, b"ann", MAC_A, 1)
        assert await b.recv(7) == b"\x06" + MAC_A
        a.close()                                              # a dropped connection leaves too
        assert await b.recv(5) == b"\x03" + ip(1)
        for p in (b, c):
            p.close()
        for s in srv:
            s.close()
    run(main())


def test_ctl_other_games_and_lobbies_are_apart():
    async def main():
        ctl1, _, s1 = await servers("L1")
        ctl2, _, s2 = await servers("L2")
        a = await ctl_user(ctl1, MAC_A, b"ann")
        a.send(connect(b"ROOM1"))
        assert await a.recv(7) == b"\x06" + MAC_A
        other_game = await ctl_user(ctl1, MAC_B, b"bob", b"ULUS10000")
        other_lobby = await ctl_user(ctl2, MAC_C, b"cat")
        for p, mac in ((other_game, MAC_B), (other_lobby, MAC_C)):
            p.send(b"\x04")
            assert await p.recv(1) == b"\x05"                  # no rooms
            p.send(connect(b"ROOM1"))
            assert await p.recv(7) == b"\x06" + mac            # a room of their own
        await a.nothing()                                      # never hears of them
        assert {u.ip for u in adhoc.spaces["L2"].users} == {ip(1)}   # (addresses are per lobby)
        for p in (a, other_game, other_lobby):
            p.close()
        for s in (*s1, *s2):
            s.close()
    run(main())


def test_ctl_bad_packets_end_the_login():
    async def main():
        ctl, _, srv = await servers("L1")
        p = await Peer.open(ctl)
        p.send(b"\x02ROOM1\0\0\0")                             # connect before logging in
        assert await p.closed()
        p = await ctl_user(ctl, b"\xff" * 6, b"ann")           # broadcast MAC
        assert await p.closed()
        p = await ctl_user(ctl, MAC_A, b"ann", b"ulus10511")   # lower-case product code
        assert await p.closed()
        p = await ctl_user(ctl, MAC_A, b"ann")
        p.send(connect(b"BAD-NAME"))
        assert await p.closed()
        p = await ctl_user(ctl, MAC_A, b"ann")
        p.send(b"\x03")                                        # leaving without a room
        assert await p.closed()
        await asyncio.sleep(0.1)
        assert "L1" not in adhoc.spaces                        # (an empty lobby space goes away)
        for s in srv:
            s.close()
    run(main())


def test_ctl_lobby_end_tells_players_and_closes():
    async def main():
        ctl, _, srv = await servers("L1")
        a = await ctl_user(ctl, MAC_A, b"ann")
        a.send(connect(b"ROOM1"))
        await a.recv(7)
        adhoc.end_lobby("L1")
        assert await a.recv(193) == struct.pack("<B64s128s", 7, adhoc.SHUTDOWN_MESSAGE, b"")
        assert await a.closed()
        for s in srv:
            s.close()
    run(main())


# ---------------------------------------------------------------- postoffice packets (aemu_postoffice_packets.h)
def po_init(kind, src, sport, dst=b"", dport=0):
    return struct.pack("<i8sH8sH", kind, src, sport, dst, dport)


def pdp(mac, port, data):
    return struct.pack("<8sHI", mac, port, len(data)) + data


def ptp(data):
    return struct.pack("<I", len(data)) + data


def test_pdp_delivered_with_senders_address():
    async def main():
        _, po, srv = await servers("L1")
        _, po2, srv2 = await servers("L2")
        a, b = await Peer.open(po), await Peer.open(po)
        a.send(po_init(0, MAC_A, 12345))
        b.send(po_init(0, MAC_B, 23456))
        stranger = await Peer.open(po2)                      # same MAC and port, other lobby
        stranger.send(po_init(0, MAC_B, 23456))
        await asyncio.sleep(0.1)
        a.send(pdp(MAC_B, 23456, b"\x01\x02\x03"))
        assert await b.recv(17) == pdp(MAC_A, 12345, b"\x01\x02\x03")
        a.send(pdp(MAC_B, 23456, b""))                       # (an empty datagram is a datagram)
        assert await b.recv(14) == pdp(MAC_A, 12345, b"")
        big = bytes(range(256)) * 40
        b.send(pdp(MAC_A, 12345, big)[:5])                   # split anywhere
        await asyncio.sleep(0.05)
        b.send(pdp(MAC_A, 12345, big)[5:])
        assert await a.recv(14 + len(big)) == pdp(MAC_B, 23456, big)
        a.send(pdp(MAC_C, 1, b"nobody"))                     # no such socket: dropped
        await stranger.nothing()

        again = await Peer.open(po)                          # a new socket with the same name
        again.send(po_init(0, MAC_A, 12345))                 # replaces the old one
        assert await a.closed()
        b.send(pdp(MAC_A, 12345, b"hi"))
        assert await again.recv(16) == pdp(MAC_B, 23456, b"hi")

        b.send(pdp(MAC_A, 12345, b"")[:10] + struct.pack("<I", 30_000))   # too big
        assert await b.closed()
        for p in (again, stranger):
            p.close()
        for s in (*srv, *srv2):
            s.close()
    run(main())


def test_ptp_listen_connect_accept_and_close():
    async def main():
        _, po, srv = await servers("L1")
        listen = await Peer.open(po)
        listen.send(po_init(1, MAC_B, 80))
        await asyncio.sleep(0.1)
        conn = await Peer.open(po)
        conn.send(po_init(2, MAC_A, 5000, MAC_B, 80))
        assert await listen.recv(10) == MAC_A + b"\0\0" + struct.pack("<H", 5000)
        acc = await Peer.open(po)
        acc.send(po_init(3, MAC_B, 80, MAC_A, 5000))
        assert await conn.recv(10) == MAC_B + b"\0\0" + struct.pack("<H", 80)
        assert await acc.recv(10) == MAC_A + b"\0\0" + struct.pack("<H", 5000)

        conn.send(ptp(b"ping"))
        assert await acc.recv(8) == ptp(b"ping")
        acc.send(ptp(b"pong!") + ptp(b"x" * 60_000))
        assert await conn.recv(9) == ptp(b"pong!")
        assert await conn.recv(60_004) == ptp(b"x" * 60_000)

        conn.close()                                         # one end closes: so does the other
        assert await acc.closed()
        await listen.nothing()                               # (the listener stays)
        listen.close()
        for s in srv:
            s.close()
    run(main())


def test_ptp_connect_without_listener_or_accept_is_closed(monkeypatch):
    monkeypatch.setattr(adhoc, "PO_CONNECT_RETRIES", 1)
    monkeypatch.setattr(adhoc, "PO_ACCEPT_TIMEOUT", 0.5)

    async def main():
        _, po, srv = await servers("L1")
        conn = await Peer.open(po)
        conn.send(po_init(2, MAC_A, 5000, MAC_B, 80))
        assert await conn.closed()                           # nobody listening
        acc = await Peer.open(po)
        acc.send(po_init(3, MAC_B, 80, MAC_A, 5000))
        assert await acc.closed()                            # nothing to accept

        listen = await Peer.open(po)
        listen.send(po_init(1, MAC_B, 80))
        await asyncio.sleep(0.05)
        conn = await Peer.open(po)
        conn.send(po_init(2, MAC_A, 5000, MAC_B, 80))
        await listen.recv(10)
        assert await conn.closed()                           # never accepted
        listen.close()
        for s in srv:
            s.close()
    run(main())


def test_ptp_connect_waits_for_a_late_listener():
    async def main():
        _, po, srv = await servers("L1")
        conn = await Peer.open(po)
        conn.send(po_init(2, MAC_A, 5000, MAC_B, 80))
        await asyncio.sleep(0.6)
        listen = await Peer.open(po)
        listen.send(po_init(1, MAC_B, 80))
        assert await listen.recv(10) == MAC_A + b"\0\0" + struct.pack("<H", 5000)
        for p in (conn, listen):
            p.close()
        for s in srv:
            s.close()
    run(main())


def test_po_sockets_capped_per_lobby(monkeypatch):
    monkeypatch.setattr(adhoc, "MAX_PO", 2)

    async def main():
        _, po, srv = await servers("L1")
        a, b, c = await Peer.open(po), await Peer.open(po), await Peer.open(po)
        assert await c.closed()
        await a.nothing()
        a.close()
        await asyncio.sleep(0.1)
        d = await Peer.open(po)                              # a freed place can be used again
        await d.nothing()
        for p in (b, d):
            p.close()
        for s in srv:
            s.close()
    run(main())


# ---------------------------------------------------------------- the websocket endpoint
@pytest.fixture
def lobby_app():
    db.conn().execute("PRAGMA foreign_keys=OFF")
    for t in ("sessions", "users"):
        db.run(f"DELETE FROM {t}")
    for i, n in ((1, "ann"), (2, "bob"), (3, "cat")):
        db.run("INSERT INTO users(id, username, password_hash, created_at) VALUES(?,?,?,?)", (i, n, "x", 0))
    lobby.hub.lobbies.clear()
    lobby.hub.lobbies["lb1"] = {"id": "lb1", "players": {1: {"id": 1}, 2: {"id": 2}}}
    app = FastAPI()
    app.include_router(adhoc.router)
    with TestClient(app) as client:
        yield client, {i: auth.desktop_token(i) for i in (1, 2, 3)}
    lobby.hub.lobbies.clear()


def test_websocket_carries_the_stream(lobby_app):
    client, tok = lobby_app
    hdr = lambda i: {"Authorization": f"Bearer {tok[i]}"}   # noqa: E731
    with client.websocket_connect("/api/lobbies/lb1/adhoc/ctl", headers=hdr(1)) as a, \
            client.websocket_connect("/api/lobbies/lb1/adhoc/ctl", headers=hdr(2)) as b:
        a.send_bytes(login(MAC_A, b"ann", b"ULUS10511")[:50])   # (frames needn't match packets)
        a.send_bytes(login(MAC_A, b"ann", b"ULUS10511")[50:] + connect(b"ROOM1"))
        assert a.receive_bytes() == b"\x06" + MAC_A
        b.send_bytes(login(MAC_B, b"bob", b"ULUS10511") + connect(b"ROOM1"))
        assert a.receive_bytes() == struct.pack("<B128s6s4s", 2, b"bob", MAC_B, ip(2))
        got = b""
        while len(got) < 139 + 7:
            got += b.receive_bytes()
        assert got == struct.pack("<B128s6s4s", 2, b"ann", MAC_A, ip(1)) + b"\x06" + MAC_A
    with client.websocket_connect("/api/lobbies/lb1/adhoc/po", headers=hdr(1)) as a, \
            client.websocket_connect("/api/lobbies/lb1/adhoc/po", headers=hdr(2)) as b:
        a.send_bytes(po_init(0, MAC_A, 1))
        b.send_bytes(po_init(0, MAC_B, 2))
        time.sleep(0.2)
        a.send_bytes(pdp(MAC_B, 2, b"data"))
        assert b.receive_bytes() == pdp(MAC_A, 1, b"data")


def test_websocket_only_for_the_lobbys_players(lobby_app):
    client, tok = lobby_app
    cases = (("lb1", "ctl", {"Authorization": f"Bearer {tok[3]}"}, 4403),      # not in the lobby
             ("nope", "po", {"Authorization": f"Bearer {tok[1]}"}, 4403),      # no such lobby
             ("lb1", "ctl", {}, 4401),                                         # not signed in
             ("lb1", "ctl", {"Authorization": "Bearer wrong"}, 4401),
             ("lb1", "xyz", {"Authorization": f"Bearer {tok[1]}"}, 4404))
    for lid, kind, headers, code in cases:
        with client.websocket_connect(f"/api/lobbies/{lid}/adhoc/{kind}", headers=headers) as ws:
            with pytest.raises(WebSocketDisconnect) as e:
                ws.receive_bytes()
            assert e.value.code == code, (lid, kind, headers)


def test_leaving_or_ending_the_lobby_closes_its_streams(lobby_app):
    client, tok = lobby_app
    with client.websocket_connect("/api/lobbies/lb1/adhoc/po", headers={"Authorization": f"Bearer {tok[2]}"}) as b:
        b.send_bytes(po_init(1, MAC_B, 80))
        client.portal.call(lambda: _later(adhoc.drop_player, "lb1", 2))
        with pytest.raises(WebSocketDisconnect):
            b.receive_bytes()
    with client.websocket_connect("/api/lobbies/lb1/adhoc/po", headers={"Authorization": f"Bearer {tok[1]}"}) as a:
        a.send_bytes(po_init(1, MAC_A, 80))
        client.portal.call(lambda: _later(adhoc.end_lobby, "lb1"))
        with pytest.raises(WebSocketDisconnect):
            a.receive_bytes()


async def _later(fn, *args):
    await asyncio.sleep(0.2)          # (once the socket has been set up)
    fn(*args)


# ---------------------------------------------------------------- PPSSPP's own client
PO_SRC = Path.home() / ".cache/rcade-build/native-src/ppsspp-linux/ext/aemu_postoffice"


@pytest.mark.skipif(not (PO_SRC / "client/postoffice.c").exists() or not shutil.which("gcc") or not shutil.which("g++"),
                    reason="needs PPSSPP's aemu_postoffice sources and a C compiler")
def test_real_postoffice_client(tmp_path):
    """Build the upstream client and its own test (client/test.c, pointed at our
    port) and run it against our server: PDP sends, socket replacement,
    PTP listen/connect/accept in both directions, data and closes."""
    src = tmp_path / "client"
    shutil.copytree(PO_SRC / "client", src)
    shutil.copy(PO_SRC / "aemu_postoffice_packets.h", tmp_path)
    test_c = (src / "test.c").read_text().replace("#define SERVER_PORT 27313", '#define SERVER_PORT atoi(getenv("PO_PORT"))')
    (src / "test.c").write_text(test_c)
    flags = ["-g", "-O1", "-w", "-I", str(src)]
    objs = []
    for f in ("log_impl_stdc.c", "test.c", "postoffice.c", "sock_impl_linux.c", "postoffice_mem_stdc.c",
              "mutex_impl_cpp.cpp", "delay_impl_cpp.cpp"):
        o = str(src / (f + ".o"))
        subprocess.run(["g++" if f.endswith(".cpp") else "gcc", *flags, "-c", str(src / f), "-o", o], check=True)
        objs.append(o)
    exe = str(src / "test.out")
    subprocess.run(["g++", *objs, "-o", exe, "-lpthread"], check=True)

    loop = asyncio.new_event_loop()
    started = threading.Event()
    box = {}

    async def host():
        box["srv"] = await adhoc.tcp_server("po", "interop")
        box["port"] = box["srv"].sockets[0].getsockname()[1]
        started.set()
        await asyncio.Event().wait()

    threading.Thread(target=loop.run_forever, daemon=True).start()
    hosting = asyncio.run_coroutine_threadsafe(host(), loop)
    assert started.wait(5)
    try:
        r = subprocess.run([exe], env={**os.environ, "PO_PORT": str(box["port"])}, capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr[-3000:]
    finally:
        hosting.cancel()
        loop.call_soon_threadsafe(loop.stop)
