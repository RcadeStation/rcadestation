"""Run with: cd backend && python -m pytest tests"""
import base64
import os
import tempfile
import time

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import boottest, db  # noqa: E402
from app.main import app  # noqa: E402

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 32).decode()


@pytest.fixture(autouse=True)
def fresh():
    db.conn().execute("PRAGMA foreign_keys=OFF")
    for t in ("boot_results", "boot_runs", "games", "play_stats"):
        db.run(f"DELETE FROM {t}")
    db.set_setting("enabled_systems", ["nes", "snes", "psx"])
    db.set_setting("boottest", None)
    db.set_setting("boottest_request", None)
    for gid, sid, title in [(1, "nes", "Alpha"), (2, "nes", "Beta"), (3, "snes", "Gamma"), (4, "gba", "Off")]:
        db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(?,?,?,?,?,?,?)",
               (gid, 1, sid, f"{title}.rom", f"{title}.rom", title, title.lower()))
    yield


def runner():
    c = TestClient(app)
    c.headers["X-Rcade-Token"] = boottest.token()
    return c


def test_picks_most_played_then_pinned():
    assert boottest.pick("nes")["id"] == 1                     # first by title
    db.run("INSERT INTO play_stats(user_id, game_id, seconds, launches, last_played) VALUES(1, 2, 500, 1, 0)")
    assert boottest.pick("nes")["id"] == 2                     # most played
    assert boottest.pick("nes", {"nes": 1}) == {"id": 1, "title": "Alpha", "pinned": True}
    assert boottest.pick("nes", {"nes": 3})["id"] == 2         # a pin from another system is ignored


def test_only_enabled_systems_with_games():
    assert boottest._systems() == ["nes", "snes"]              # psx has no games, gba isn't enabled


def test_nightly_schedule():
    db.set_setting("boottest", {"hour": 4})
    t = time.localtime()
    four = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 4, 0, 0, 0, 0, -1))
    assert boottest.due(four - 60) is None or boottest.due(four - 60) == "nightly"   # yesterday's slot may still be open
    assert boottest.due(four + 60) == "nightly"
    assert boottest.due(four + 7 * 3600) is None               # too long after the slot: wait for the next night
    db.run("INSERT INTO boot_runs(started_at, finished_at, trigger) VALUES(?,?, 'nightly')", (four + 10, four + 20))
    assert boottest.due(four + 60) is None                     # tonight's run is done
    db.set_setting("boottest", {"hour": 4, "enabled": False})
    db.set_setting("boottest_request", {"systems": None})
    assert boottest.due(four + 60) == "manual"                 # Run now works even when nightly runs are off


def test_runner_needs_token():
    c = TestClient(app)
    assert c.post("/api/boottest/plan", json={}).status_code == 403
    c.headers["X-Rcade-Token"] = "nope"
    assert c.post("/api/boottest/plan", json={}).status_code == 403


def test_run_flow():
    c = runner()
    db.set_setting("boottest", {"enabled": False})
    assert c.post("/api/boottest/plan", json={}).json() == {"due": False}
    db.set_setting("boottest_request", {"systems": ["snes"]})
    p = c.post("/api/boottest/plan", json={"version": "test"}).json()
    assert p["due"] and p["trigger"] == "manual"
    assert [g["system_id"] for g in p["games"]] == ["snes"]
    assert c.post("/api/boottest/plan", json={}).json() == {"due": False}       # one run at a time
    rid = p["run_id"]
    r = c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "snes", "game_id": 3, "status": "pass",
                                                          "start_ms": 1200, "fps": 59.9, "frames": 600, "shot": PNG})
    assert r.status_code == 200
    assert (boottest.SHOT_DIR / str(rid) / "snes.png").is_file()
    assert c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "snes", "status": "weird"}).status_code == 400
    assert c.post(f"/api/boottest/runs/{rid}/finish").status_code == 200
    assert c.post(f"/api/boottest/runs/{rid}/finish").status_code == 409
    row = db.q1("SELECT * FROM boot_results WHERE run_id=?", (rid,))
    assert row["title"] == "Gamma" and row["core"] == "snes9x" and row["shot"] == 1


def test_browser_session_is_read_only():
    c = TestClient(app)
    c.cookies.set("rcade_session", "bt." + boottest.token())
    st = c.get("/api/status").json()
    assert st["user"]["username"] == "Boot test" and not st["user"]["is_admin"]
    assert c.put("/api/me/prefs", json={}).status_code == 403
    assert c.post("/api/games/1/playtime", json={"seconds": 10}).status_code == 403
    assert c.get("/api/admin/boottest").status_code == 403
    c.cookies.set("rcade_session", "bt.wrong")
    assert c.get("/api/status").json()["user"] is None


def test_stale_run_is_closed():
    now = int(time.time())
    db.run("INSERT INTO boot_runs(started_at, trigger) VALUES(?, 'nightly')", (now - boottest.STALE_RUN - 10,))
    boottest._close_stale(now)
    assert db.q1("SELECT finished_at FROM boot_runs")["finished_at"] == now
