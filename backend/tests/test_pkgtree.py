"""PS3 packages read as their game folder (pkgtree.py), from a package built here."""
import io
import struct

from app import pkgtree

KLIC = bytes(range(16))


def build(entries, key=pkgtree.KEYS["ps3"], cid="UP0000-NPUB99999_00-TESTGAME00000000"):
    """entries: (name, type, data). Returns the package's bytes."""
    n = len(entries)
    names, datas, table = b"", b"", b""
    name_base = n * 32
    name_offs = []
    for name, _t, _d in entries:
        name_offs.append(name_base + len(names))
        nb = name.encode()
        names += nb + b"\0" * (-len(nb) % 16)
    data_base = name_base + len(names)
    for (name, t, d), no in zip(entries, name_offs):
        table += struct.pack(">IIQQII", no, len(name.encode()), data_base + len(datas), len(d), t, 0)
        datas += d + b"\0" * (-len(d) % 16)
    plain = table + names + datas
    doff = 0xC0
    hdr = bytearray(doff)
    struct.pack_into(">4sHHIIIIQQQ", hdr, 0, b"\x7fPKG", 0x8000, 1, 0xC0, 0, 0, n, doff + len(plain), doff, len(plain))
    hdr[0x30:0x30 + len(cid)] = cid.encode()
    hdr[0x70:0x80] = KLIC
    return bytes(hdr) + pkgtree._decrypt(key, int.from_bytes(KLIC, "big"), 0, plain)


def reader(b):
    return lambda o, n: b[o:o + n]


GAME = [("PARAM.SFO", 0x80000003, b"\0PSF" + b"x" * 60), ("USRDIR", 0x80000004, b""),
        ("USRDIR/EBOOT.BIN", 0x80000101, b"SCE\0" + bytes(range(256)) * 40), ("USRDIR/A.EDAT", 0x80000002, b"NPD\0" * 9)]


def test_game_folder_and_decrypted_reads():
    pkg = build(GAME)
    m = pkgtree.read_package(reader(pkg))
    assert m["tid"] == "NPUB99999" and m["key"] == "ps3"
    paths = [f[0] for f in m["files"]]
    assert paths == sorted(["NPUB99999/PARAM.SFO", "NPUB99999/USRDIR/EBOOT.BIN", "NPUB99999/USRDIR/A.EDAT"])
    r = pkgtree.Reader(io.BytesIO(pkg), m)
    for (name, _t, data) in GAME:
        if data:
            hit = next(f for f in m["files"] if f[0] == "NPUB99999/" + name)
            r.seek(hit[2])
            assert r.read(hit[1]) == data
    # a read starting mid-block
    eb = next(f for f in m["files"] if f[0].endswith("EBOOT.BIN"))
    r.seek(eb[2] + 1001)
    assert r.read(500) == GAME[2][2][1001:1501]


def test_idu_key_and_refusals():
    assert pkgtree.read_package(reader(build(GAME, key=pkgtree.KEYS["idu"])))["key"] == "idu"
    # an SDAT is decrypted when installed: not streamed
    assert pkgtree.read_package(reader(build(GAME + [("USRDIR/B.SDAT", 0x80000009, b"x" * 32)]))) is None
    # no EBOOT.BIN: an update or extra content
    assert pkgtree.read_package(reader(build(GAME[:2]))) is None
    # a name reaching outside the folder
    assert pkgtree.read_package(reader(build(GAME + [("../X", 3, b"x")]))) is None
