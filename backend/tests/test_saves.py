"""Run with: cd backend && python -m pytest tests"""
import os
import shutil
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402

from app import db, saves  # noqa: E402

U, G = 1, 1


@pytest.fixture(autouse=True)
def fresh():
    db.conn().execute("PRAGMA foreign_keys=OFF")   # no user or game rows needed
    db.run("DELETE FROM save_versions")
    db.run("DELETE FROM saves")
    shutil.rmtree(saves.USER_DIR, ignore_errors=True)
    yield


def put(data, base=None, dev="A"):
    return saves.put(U, G, data, "a.srm", base, dev, f"Device {dev}")


def test_versions_and_restore():
    a = put(b"\x01first")
    b = put(b"\x02second", a["sha1"])
    assert "conflict" not in b
    h = saves.history(U, G)
    assert [v["current"] for v in h["versions"]] == [True, False]
    out = saves.restore(U, G, h["versions"][1]["id"], "A", "Device A")
    assert out["current"] == a["sha1"]
    assert saves.current_path(U, G).read_bytes() == b"\x01first"
    # the save it replaced is still there: restoring can be undone
    assert {v["sha1"] for v in out["versions"]} == {a["sha1"], b["sha1"]}


def test_conflict_keeps_both():
    a = put(b"\x01start", dev="A")
    put(b"\x02phone", a["sha1"], dev="B")              # B played on
    c = put(b"\x03laptop", a["sha1"], dev="A")         # A still thinks it's at `a`
    assert c["conflict"]["device"] == "Device B"
    h = saves.history(U, G)
    other = next(v for v in h["versions"] if v["id"] == h["conflict"]["other"])
    assert other["pinned"] and other["device"] == "Device B"
    saves.resolve(U, G)
    assert saves.history(U, G)["conflict"] is None


def test_no_save_yet_conflict():
    put(b"\x02phone", None, dev="B")
    assert put(b"\x03laptop", "none", dev="A")["conflict"]


def test_blank_never_replaces_progress():
    a = put(b"\x01progress")
    r = put(b"\xff" * 64, a["sha1"])
    assert r["ignored"] == "blank" and r["sha1"] == a["sha1"]
    assert saves.current_path(U, G).read_bytes() == b"\x01progress"


def test_prune_thins_old_versions():
    now = 2_000_000_000
    for i in range(200):   # one save every 30 minutes for ~4 days
        t = now - (200 - i) * 1800
        with db.tx():
            sha = f"{i:040x}"
            saves._set_current(U, G, bytes([i]), sha, "a.srm", t)
            saves._add_version(U, G, bytes([i]), sha, "a.srm", t, "A", "A", "play")
    saves._prune(U, G, now)
    rows = saves.history(U, G)["versions"]
    assert rows[0]["current"]
    assert 30 < len(rows) < 60            # newest 8 + hourly for 2 days + daily after
    assert len(os.listdir(saves.current_path(U, G).parent / "history")) == len({r["sha1"] for r in rows})


def test_seed_from_old_save():
    p = saves.current_path(U, G)
    p.write_bytes(b"\x01old")
    db.run("INSERT INTO saves(user_id, game_id, file_name, size, sha1, updated_at) VALUES(1,1,'a.srm',4,'x',5)")
    h = saves.history(U, G)
    assert len(h["versions"]) == 1 and h["versions"][0]["created_at"] == 5
