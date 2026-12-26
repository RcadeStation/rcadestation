import zlib
import os, tempfile
os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp())

from app.filecrc import _variants


def test_n64_byte_orders_give_the_big_endian_crc():
    z64 = b"\x80\x37\x12\x40" + bytes(range(60))
    v64 = bytearray(z64); v64[0::2], v64[1::2] = z64[1::2], z64[0::2]
    n64 = bytearray(z64); n64[0::4], n64[1::4], n64[2::4], n64[3::4] = z64[3::4], z64[2::4], z64[1::4], z64[0::4]
    want = zlib.crc32(z64)
    assert want in _variants(z64, "a.z64")
    assert want in _variants(bytes(v64), "a.v64")
    assert want in _variants(bytes(n64), "a.n64")


def test_headers_are_left_out():
    body = bytes(range(256)) * 64
    assert zlib.crc32(body) in _variants(b"NES\x1a" + bytes(12) + body, "a.nes")
    assert zlib.crc32(body) in _variants(bytes(512) + body, "a.smc")
    assert zlib.crc32(body) in _variants(b"LYNX" + bytes(60) + body, "a.lnx")
    assert _variants(body, "a.gba") == [zlib.crc32(body)]
