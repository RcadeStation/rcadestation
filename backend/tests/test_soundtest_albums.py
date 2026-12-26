"""Sound Test albums: soundtracks of games the library doesn't have."""
import gzip
import io
import os
import struct
import tempfile
import zipfile
from pathlib import Path

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from PIL import Image  # noqa: E402

from app import db, soundtest  # noqa: E402


def vgm(song: str, game: str, system: str, author: str, date: str) -> bytes:
    """A tiny VGM 1.50 with a YM2612 clock and a GD3 tag, gzipped like a .vgz."""
    fields = [song, "", game, "", system, "", author, "", date, "ripper", ""]
    gd3_body = "\0".join(fields).encode("utf-16-le") + b"\0\0"
    head = bytearray(0x40)
    head[0:4] = b"Vgm "
    struct.pack_into("<I", head, 0x08, 0x150)
    struct.pack_into("<I", head, 0x2C, 7670454)            # YM2612
    struct.pack_into("<I", head, 0x18, 44100 * 3)            # 3 s
    struct.pack_into("<I", head, 0x34, 0x40 - 0x34)          # data at 0x40
    data = b"\x66"                                            # end of sound data
    gd3 = b"Gd3 " + struct.pack("<II", 0x100, len(gd3_body)) + gd3_body
    struct.pack_into("<I", head, 0x14, 0x40 + len(data) - 0x14)
    raw = bytes(head) + data + gd3
    struct.pack_into("<I", bytearray(raw), 0x04, len(raw) - 4)
    return gzip.compress(raw)


def pack_zip(tmp: Path) -> Path:
    z = tmp / "langrisser-ii.zip"
    png = io.BytesIO()
    Image.new("RGB", (300, 300), (40, 60, 200)).save(png, "PNG")
    with zipfile.ZipFile(z, "w") as zf:
        for i, s in enumerate(["Opening", "Battle", "Victory"], 1):
            zf.writestr(f"Langrisser II/{i:02d} {s}.vgz",
                        vgm(s, "Langrisser II", "Sega Mega Drive / Genesis", "Noriyuki Iwadare", "1994-08-26"))
        zf.writestr("Langrisser II/Langrisser II.png", png.getvalue())
        zf.writestr("Langrisser II/Langrisser II.m3u", "01 Opening.vgz\n02 Battle.vgz\n03 Victory.vgz\n")
    return z


def test_album_for_a_game_not_in_the_library():
    with tempfile.TemporaryDirectory() as td:
        r = soundtest.add_album([pack_zip(Path(td))], source="vgmrips", url="https://vgmrips.net/packs/pack/x", by="admin")
    gid = r["gid"]
    assert gid < 0 and r["tracks"] == 3 and r["game"] == "Langrisser II"
    a = db.q1("SELECT * FROM soundtest_albums WHERE id=?", (-gid,))
    assert a["system_id"] == "md" and a["year"] == 1994
    assert a["cover"] and (soundtest.MEDIA_DIR / a["cover"]).is_file()
    # it is listed with the soundtracks, and opens like a game's
    lib = soundtest.library(user={"id": 1})["games"]
    me = next(g for g in lib if g["id"] == gid)
    assert me["tracks"] == 3 and me["album"] and me["composers"] == ["Noriyuki Iwadare"]
    page = soundtest.game(gid, user={"id": 1})
    assert page["game"]["album"] and page["game"]["title"] == "Langrisser II"
    assert [t["song"] for t in page["tracks"]] == ["Opening", "Battle", "Victory"]
    assert any(t["gid"] == gid for t in soundtest.search("langrisser", user={"id": 1})["tracks"])
    # sweeping keeps it (no game row, but it is an album); removing it removes the lot
    soundtest.sweep()
    assert soundtest._folder(gid).is_dir()
    soundtest.delete_pack(gid, user={"id": 1, "is_admin": 1})
    assert not soundtest._folder(gid).exists()
    assert not db.q1("SELECT 1 FROM soundtest_albums WHERE id=?", (-gid,))
    assert not (soundtest.MEDIA_DIR / a["cover"]).exists()


def test_album_needs_a_name():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "song.spc"
        p.write_bytes(b"SNES-SPC700 Sound File Data v0.30" + b"\0" * 300)
        try:
            soundtest.add_album([p])
            assert False, "an untagged album without a name was accepted"
        except soundtest.PackError as e:
            assert "name" in str(e)
        assert not db.q1("SELECT 1 FROM soundtest_albums")
        r = soundtest.add_album([p], title="Some Game")
        assert r["game"] == "Some Game"
        soundtest.delete_pack(r["gid"], user={"id": 1, "is_admin": 1})
