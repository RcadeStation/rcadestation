"""PS3 games kept as a plain ISO of the game's folder (app/isotree.py).
Run with: cd backend && python -m pytest tests"""
import io
import struct

from app import isotree, trees

S = 2048


def _rec(name: bytes, lba: int, size: int, is_dir: bool) -> bytes:
    n = 33 + len(name)
    n += n % 2
    r = bytearray(n)
    r[0] = n
    struct.pack_into("<I", r, 2, lba)
    struct.pack_into(">I", r, 6, lba)
    struct.pack_into("<I", r, 10, size)
    struct.pack_into(">I", r, 14, size)
    r[25] = 2 if is_dir else 0
    r[32] = len(name)
    r[33:33 + len(name)] = name
    return bytes(r)


def make_iso(tree: dict) -> bytes:
    """A small ISO 9660 image with a Joliet tree (long names) of `tree` ({name: bytes or dict})."""
    sectors: dict[int, bytes] = {}
    nxt = [20]

    def alloc(n: int) -> int:
        at = nxt[0]
        nxt[0] += max(1, (n + S - 1) // S)
        return at

    def build(d: dict, joliet: bool) -> tuple[int, int]:
        kids = []
        for name, v in sorted(d.items()):
            if isinstance(v, dict):
                lba, size = build(v, joliet)
                kids.append((name, lba, size, True))
            else:
                lba = alloc(len(v))
                sectors[lba] = v
                kids.append((name, lba, len(v), False))
        enc = (lambda s: s.encode("utf-16-be")) if joliet else (lambda s: s.upper()[:8].encode() + (b"" if "." not in s else b"." + s.rsplit(".", 1)[1].upper().encode()) + (b"" if kids and False else b""))
        body = b"".join(_rec(enc(nm) + (b"" if dr or joliet else b";1"), lba, size, dr) for nm, lba, size, dr in kids)
        size = S
        at = alloc(size)
        sectors[at] = _rec(b"\0", at, size, True) + _rec(b"\1", at, size, True) + body
        return at, size

    root9660 = build(tree, False)
    rootj = build(tree, True)
    img = bytearray(nxt[0] * S)
    for lba, data in sectors.items():
        img[lba * S:lba * S + len(data)] = data
    for s, kind, root in ((16, 1, root9660), (17, 2, rootj)):
        vd = bytearray(S)
        vd[0] = kind
        vd[1:6] = b"CD001"
        vd[6] = 1
        struct.pack_into("<I", vd, 80, nxt[0])
        if kind == 2:
            vd[88:91] = b"%/E"
        vd[156:190] = _rec(b"\0", root[0], root[1], True)
        img[s * S:(s + 1) * S] = vd
    img[18 * S] = 255
    img[18 * S + 1:18 * S + 6] = b"CD001"
    return bytes(img)


SFO = b"\0PSF" + b"\0" * 60
GAME = {
    "God of War III Long Name": {
        "PS3_DISC.SFB": b".SFB" + b"\0" * 20,
        "PS3_GAME": {"PARAM.SFO": SFO, "USRDIR": {"EBOOT.BIN": b"SCE\0" + b"x" * 5000, "a_long_file_name.dat": b"data!" * 1000}},
    },
    "UPDATE": {"patch.pkg": b"\x7fPKG"},
}


def reader(img: bytes):
    f = io.BytesIO(img)

    def read(o, n):
        f.seek(o)
        return f.read(n)
    return read


def test_finds_the_game_folder_with_long_names():
    img = make_iso(GAME)
    read = reader(img)
    root, files = isotree.game(read)
    assert root == "God of War III Long Name"
    names = [p for p, _n, _o in files]
    assert names == ["PS3_DISC.SFB", "PS3_GAME/PARAM.SFO", "PS3_GAME/USRDIR/EBOOT.BIN", "PS3_GAME/USRDIR/a_long_file_name.dat"]
    for p, n, o in files:
        want = GAME["God of War III Long Name"]
        for part in p.split("/"):
            want = want[part]
        assert img[o:o + n] == want


def test_a_real_disc_image_is_left_alone():
    img = bytearray(make_iso(GAME))
    img[0:4] = struct.pack(">I", 1)         # a PS3 disc's region table: RPCS3 boots it as it is
    assert isotree.game(reader(bytes(img))) is None


def test_the_tar_reads_out_of_the_image():
    img = make_iso(GAME)
    _root, files = isotree.game(reader(img))

    class Src:
        def open(self, path):
            assert path == "games/gow.iso"
            return io.BytesIO(img)
    tar = b"".join(trees.tar_stream(Src(), "games/gow.iso", files))
    import tarfile
    t = tarfile.open(fileobj=io.BytesIO(tar))
    assert t.extractfile("PS3_GAME/USRDIR/EBOOT.BIN").read() == GAME["God of War III Long Name"]["PS3_GAME"]["USRDIR"]["EBOOT.BIN"]
    assert t.extractfile("PS3_GAME/USRDIR/a_long_file_name.dat").read() == b"data!" * 1000
