"""LAN Play relay for libretro netpacket cores (app/netpacket.py): who gets which packet."""
import json
import struct

from app import netpacket as np


class FakePeer(np.Peer):
    def __init__(self, cid):
        self.ws, self.uid, self.cid, self.queued, self.dead = None, 100 + cid, cid, 0, False
        self.got = []

    def send(self, msg):
        self.got.append(msg)


def room_with(*cids):
    r = np.Room("L", host_uid=100)
    for c in cids:
        r.peers[c] = FakePeer(c)
    return r


def pkt(to, body=b"x"):
    return struct.pack("<H", to) + body


def test_broadcast_reaches_everyone_else_with_the_sender():
    r = room_with(0, 1, 2)
    r.forward(r.peers[1], pkt(0xFFFF, b"hello"))
    assert r.peers[0].got == [struct.pack("<H", 1) + b"hello"]
    assert r.peers[2].got == [struct.pack("<H", 1) + b"hello"]
    assert r.peers[1].got == []


def test_unicast_only_to_its_player():
    r = room_with(0, 1, 2)
    r.forward(r.peers[0], pkt(2, b"cmd"))
    assert r.peers[2].got == [struct.pack("<H", 0) + b"cmd"]
    assert r.peers[1].got == [] and r.peers[0].got == []


def test_bad_packets_dropped():
    r = room_with(0, 1)
    r.forward(r.peers[0], b"\x01")                       # (no destination)
    r.forward(r.peers[0], pkt(1, b"z" * (70 * 1024)))   # (over 64 KB)
    r.forward(r.peers[0], pkt(0, b"self"))              # (to itself)
    r.forward(r.peers[0], pkt(9, b"nobody"))
    assert r.peers[1].got == [] and r.peers[0].got == []


def test_client_ids_host_zero_then_in_order_and_kept():
    r = np.Room("L", host_uid=7)
    assert r.cid_for(7) == 0
    assert r.cid_for(20) == 1
    assert r.cid_for(30) == 2
    assert r.cid_for(20) == 1


def test_host_hears_joins():
    r = room_with(0)
    r.to_host({"t": "join", "id": 3})
    assert json.loads(r.peers[0].got[0]) == {"t": "join", "id": 3}
