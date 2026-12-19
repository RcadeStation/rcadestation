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
    for t in ("boot_results", "boot_runs", "boot_games", "boot_screens", "core_update_log", "games", "play_stats", "device_bench"):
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


R4 = "runner 4, Chromium 1"


def night(at, ms, status="pass", browser=R4, game=3):
    rid = db.run("INSERT INTO boot_runs(started_at, finished_at, trigger, browser) VALUES(?,?, 'nightly', ?)", (at, at + 60, browser))
    rid = db.q1("SELECT MAX(id) id FROM boot_runs")["id"]
    db.run("INSERT INTO boot_results(run_id, system_id, game_id, title, core, status, start_ms, ms_frame, at) VALUES(?,?,?,?,?,?,?,?,?)",
           (rid, "snes", game, "Gamma", "snes9x", status, 1500, ms, at))
    return rid


def test_nightly_adds_random_games():
    assert [g["id"] for g in boottest.random_games("nes", 5, skip=1)] == [2]
    p = boottest.start_run("nightly", None, R4)
    extra = [g for g in p["games"] if g.get("extra")]
    assert [g["game_id"] for g in p["games"] if not g.get("extra")] == [1, 3]
    assert [g["game_id"] for g in extra] == [2]                # gamma is the only snes game: already the regular one
    c = runner()
    url = f"/api/boottest/runs/{p['run_id']}/results"
    assert c.post(url, json={"system_id": "nes", "game_id": 2, "extra": True, "status": "nostart", "shot": PNG, "fp": "00ff"}).status_code == 200
    assert not db.q("SELECT * FROM boot_results")              # not the system's result
    row = db.q1("SELECT * FROM boot_games")
    assert row["game_id"] == 2 and row["status"] == "nostart" and row["shot"] == 1
    f = boottest.SHOT_DIR / "games" / "2.png"
    assert f.is_file()
    assert c.post(url, json={"system_id": "nes", "game_id": 2, "extra": True, "status": "pass", "shot": PNG}).status_code == 200
    assert not f.is_file()                                     # fixed: the old picture goes
    assert c.post(url, json={"system_id": "nes", "game_id": 99, "extra": True, "status": "pass"}).status_code == 400


def test_old_runner_gets_no_random_games():
    p = boottest.start_run("nightly", None, "runner 3, Chromium 1")
    assert not [g for g in p["games"] if g.get("extra")]


def test_test_games_again():
    db.set_setting("boottest_request", {"at": 1, "systems": None, "games": [2, 99]})
    p = runner().post("/api/boottest/plan", json={"version": R4}).json()
    assert [(g["game_id"], g["extra"]) for g in p["games"]] == [(2, True)]
    assert db.q1("SELECT trigger FROM boot_runs")["trigger"] == "games"
    assert db.get_setting("boottest_request") is None


def test_marked_screen_counts_as_not_loaded():
    db.run("INSERT INTO boot_runs(id, started_at, trigger) VALUES(1, 1, 'nightly')")
    for sid, fp in (("nes", "0f0f"), ("snes", "0f0f")):
        db.run("INSERT INTO boot_results(run_id, system_id, status, fp, at) VALUES(1,?,'pass',?,1)", (sid, fp))
    boottest.mark_screen(boottest.ScreenIn(run_id=1, system_id="nes"))
    assert {r["system_id"]: r["status"] for r in db.q("SELECT * FROM boot_results")} == {"nes": "nostart", "snes": "pass"}
    assert "0f0f" in boottest.idle_screens("nes") and "0f0f" not in boottest.idle_screens("snes")
    assert "0f0f" in boottest.idle_screens("famicom")       # Japan's version: the same core, nothing in it


def test_translation_trials_take_japans_own_machines():
    """Japanese games under the Famicom, Super Famicom or Mega-CD are tried with the translator
    at night too; the Mega-CD only once its Japanese BIOS is there."""
    from app.config import BIOS_DIR
    db.set_setting("enabled_systems", ["famicom", "sfc", "megacd"])
    for gid, sid in ((11, "famicom"), (12, "sfc"), (13, "megacd")):
        db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title, region)"
               " VALUES(?, 1, ?, ?, 'g', 'G', 'g', 'Japan')", (gid, sid, f"{sid}.rom"))
    bios = BIOS_DIR / "bios_CD_J.bin"
    bios.unlink(missing_ok=True)
    assert {g["system_id"] for g in boottest.text_games(5, 60)} == {"famicom", "sfc"}
    bios.write_bytes(b"\0" * 16)
    try:
        assert {g["system_id"] for g in boottest.text_games(5, 60)} == {"famicom", "sfc", "megacd"}
    finally:
        bios.unlink()
    boottest.forget_screens("nes")
    assert "0f0f" not in boottest.idle_screens("nes")


def test_numbers_kept_a_year_pictures_for_the_newest_runs():
    now = int(time.time())
    old = night(now - 400 * 86400, 5)
    rids = [night(now - (40 - i) * 86400, 5) for i in range(40)]
    for rid in (rids[0], rids[-1]):
        (boottest.SHOT_DIR / str(rid)).mkdir(parents=True, exist_ok=True)
    boottest._prune(now)
    have = {r["id"] for r in db.q("SELECT id FROM boot_runs")}
    assert old not in have and set(rids) <= have
    assert not (boottest.SHOT_DIR / str(rids[0])).exists() and (boottest.SHOT_DIR / str(rids[-1])).exists()


def test_health_trend():
    now = int(time.time())
    night(now - 20 * 86400, 50, browser="runner 3, Chromium 1")        # measured the old way: not compared
    for i in range(10):
        night(now - (14 - i) * 86400, 4.0 if i != 5 else 12.0)         # one busy night raises no flag
    s = next(x for x in boottest.health(90)["systems"] if x["id"] == "snes")
    assert s["trend"] == "steady" and s["points"][0]["ms"] is None and s["tested"] == 11
    for i in range(3):
        night(now - (3 - i) * 86400, 6.0)
    db.run("INSERT INTO core_update_log(core, at, result) VALUES('snes9x', ?, 'installed')", (now - 3 * 86400,))
    s = next(x for x in boottest.health(90)["systems"] if x["id"] == "snes")
    assert s["trend"] == "slower" and s["base"] == 4.0 and len(s["changes"]) == 1
    night(now, 3.0, game=9)                                            # another game: nothing to compare with yet
    assert next(x for x in boottest.health(90)["systems"] if x["id"] == "snes")["trend"] is None


def test_restarted_runner_ends_its_old_run():
    db.run("INSERT INTO boot_runs(started_at, trigger) VALUES(?, 'manual')", (int(time.time()) - 60,))
    db.set_setting("boottest_request", {"systems": ["snes"]})
    c = runner()
    assert c.post("/api/boottest/plan", json={"version": R4}).json() == {"due": False}
    assert c.post("/api/boottest/plan", json={"version": R4, "fresh": True}).json()["due"]


def test_device_bench_plan_and_runs():
    db.run("INSERT INTO boot_runs(id, started_at, finished_at, trigger) VALUES(7, 1, 2, 'nightly')")
    db.run("INSERT INTO boot_results(run_id, system_id, status, ms_frame, at) VALUES(7, 'nes', 'pass', 0.9, 2)")
    db.run("INSERT INTO boot_results(run_id, system_id, status, ms_frame, at) VALUES(7, 'snes', 'pass', 2.5, 2)")
    plan = boottest.bench_overview()
    assert [s["system_id"] for s in plan["systems"]] == ["snes", "nes"]       # heaviest first
    assert plan["systems"][1]["game_id"] == 1 and plan["runs"] == []
    out = boottest.bench_save(boottest.BenchIn(label="Tablet", device={"os": "Android", "cores": 8},
                                               results=[{"system_id": "snes", "ms": 6.1, "fps": 60},
                                                        {"system_id": "nope", "ms": 1},
                                                        {"system_id": "nes", "error": "x" * 500}]))
    runs = boottest.bench_overview()["runs"]
    assert runs[0]["id"] == out["id"] and runs[0]["label"] == "Tablet" and runs[0]["device"]["cores"] == "8"
    assert [r["system_id"] for r in runs[0]["results"]] == ["snes", "nes"]    # unknown systems dropped
    assert len(runs[0]["results"][1]["error"]) == 200
    # a run saved as it goes: the same id gets the longer list, no second run
    again = boottest.bench_save(boottest.BenchIn(id=out["id"], label="Tablet", device={"os": "Android"},
                                                 results=[{"system_id": "snes", "ms": 6.1}, {"system_id": "nes", "ms": 1.2},
                                                          {"system_id": "gb", "ms": 0.5}]))
    runs = boottest.bench_overview()["runs"]
    assert again["id"] == out["id"] and len(runs) == 1 and len(runs[0]["results"]) == 3
    # an id that's gone (deleted meanwhile) starts a new run
    gone = boottest.bench_save(boottest.BenchIn(id=999, label="Phone", results=[{"system_id": "nes", "ms": 2}]))
    assert gone["id"] != 999 and len(boottest.bench_overview()["runs"]) == 2
    boottest.bench_delete(gone["id"])
    boottest.bench_delete(out["id"])
    assert boottest.bench_overview()["runs"] == []
