"""Every system listed on a new server, and uploads to systems with no folder yet.
Run with: cd backend && python -m pytest tests"""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import api_library, auth, db  # noqa: E402
from app.libfolders import folder_name, library_folder  # noqa: E402
from app.systems import BY_ID, SYSTEMS  # noqa: E402

app = FastAPI()
app.include_router(api_library.router)
app.dependency_overrides[auth.require_user] = lambda: {"id": 1, "username": "ann", "is_admin": 1}
client = TestClient(app)
PLAYABLE = {s.id for s in SYSTEMS if s.available}


@pytest.fixture(autouse=True)
def fresh(tmp_path):
    c = db.conn()
    c.execute("PRAGMA foreign_keys=OFF")
    for t in ("games", "folders", "sources", "settings"):
        db.run(f"DELETE FROM {t}")
    yield tmp_path


def listed():
    return {s["id"]: s for s in client.get("/api/systems").json()}


def test_new_server_lists_every_playable_system_empty():
    got = listed()
    playable = {k for k, v in got.items() if not v.get("shelved")}
    assert playable == PLAYABLE
    assert all(v["games"] == 0 for v in got.values() if not v.get("shelved"))


def test_switch_off_lists_only_systems_with_games():
    db.set_setting("show_all_systems", False)
    assert {k for k, v in listed().items() if not v.get("shelved")} == set()


def test_admin_disabled_system_stays_hidden(tmp_path):
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'nes', 'nes')", (src,))
    db.set_setting("enabled_systems", [])          # has a folder, but switched off
    got = listed()
    assert "nes" not in got and "snes" in got


def test_counts_only_enabled_systems(tmp_path):
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'NES', 'nes')", (src,)).lastrowid
    db.run("INSERT INTO games(folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(?,'nes','a.nes','a.nes','A','a')", (fid,))
    db.set_setting("enabled_systems", ["nes"])
    got = listed()
    assert got["nes"]["games"] == 1 and got["snes"]["games"] == 0


def test_new_folder_goes_beside_the_others(tmp_path):
    (tmp_path / "roms" / "NES").mkdir(parents=True)
    (tmp_path / "roms" / "SNES").mkdir(parents=True)
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'share', ?)", (str(tmp_path),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'roms/NES', 'nes')", (src,))
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'roms/SNES', 'snes')", (src,))
    f = library_folder(BY_ID["gb"])
    assert f["source_id"] == src and f["path"] == "roms/" + folder_name(BY_ID["gb"])
    assert (tmp_path / f["path"]).is_dir()
    assert "gb" in db.get_setting("enabled_systems", [])
    assert library_folder(BY_ID["gb"])["id"] == f["id"]          # reused, not made twice


def test_read_only_library_falls_back_to_uploads(tmp_path):
    ro = tmp_path / "ro"
    (ro / "NES").mkdir(parents=True)
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'ro', ?)", (str(ro),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'NES', 'nes')", (src,))
    os.chmod(ro, 0o555)
    try:
        if os.access(ro, os.W_OK):
            pytest.skip("running as root: can't make a read-only folder")
        f = library_folder(BY_ID["gba"])
        up = db.q1("SELECT * FROM sources WHERE id=?", (f["source_id"],))
        assert up["name"] == "Uploads" and Path(up["path"], f["path"]).is_dir()
    finally:
        os.chmod(ro, 0o755)


def test_folder_names_are_safe():
    for s in SYSTEMS:
        n = folder_name(s)
        assert n and not any(ch in n for ch in '/\\:*?"<>|'), n
