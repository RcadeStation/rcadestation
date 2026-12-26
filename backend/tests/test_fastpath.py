import os, tempfile
os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp())
from app import fastpath


def test_private_hosts():
    assert fastpath._private_host("192.168.1.20:8686")
    assert fastpath._private_host("10.0.0.5")
    assert fastpath._private_host("nas.local:8686")
    assert not fastpath._private_host("retro.example.net")
    assert not fastpath._private_host("8.8.8.8:80")
    assert not fastpath._private_host("localhost:8080")
    assert not fastpath._private_host("127.0.0.1:8080")
    assert not fastpath._private_host("rcadestation:8080")
