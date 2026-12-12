"""Run with: cd backend && python -m pytest tests"""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.uploads import SYNC, _make_cue  # noqa: E402


def disc(tmp: Path, head: bytes, sectors=4, size=2352) -> Path:
    p = tmp / "rip.bin"
    p.write_bytes(head.ljust(size, b"\0") * sectors)
    return p


def test_single_track_disc_gets_a_cue(tmp_path):
    p = disc(tmp_path, SYNC + b"\0\x02\0\x01")
    cue = _make_cue({"title": "Star Control II"}, [p], [("Star Control II (USA, Europe).bin", 0, "x")])
    assert cue.read_text() == 'FILE "rip.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n'
    p = disc(tmp_path, SYNC + b"\0\x02\0\x02")
    assert "MODE2/2352" in _make_cue({"title": "x"}, [p], [("X (USA).bin", 0, "x")]).read_text()
    p = disc(tmp_path, b"CD001", size=2048)
    assert "MODE1/2048" in _make_cue({"title": "x"}, [p], [("X (USA).bin", 0, "x")]).read_text()


def test_disc_with_audio_tracks_needs_its_cue(tmp_path):
    p = disc(tmp_path, SYNC + b"\0\x02\0\x02")
    with pytest.raises(HTTPException) as e:
        _make_cue({"title": "Sonic CD"}, [p], [("Sonic CD (USA) (Track 01).bin", 0, "x")])
    assert "music tracks" in e.value.detail
