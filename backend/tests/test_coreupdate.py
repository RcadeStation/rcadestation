"""Run with: cd backend && python -m pytest tests"""
import json
import os
import shutil
import tempfile
import time

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import boottest, coreupdate, db  # noqa: E402
from app.config import CORES_DIR  # noqa: E402
from app.main import app  # noqa: E402

OLD = "a" * 40
NEW = "b" * 40


def put_core(d, core, tag, source=None):
    (d / "reports").mkdir(parents=True, exist_ok=True)
    for f in (f"{core}-wasm.data", f"{core}-legacy-wasm.data"):
        (d / f).write_bytes(tag.encode() * 2048)
    rep = {"core": core, "rcade": True, **({"source": source} if source else {})}
    (d / "reports" / f"{core}.json").write_text(json.dumps(rep))


@pytest.fixture(autouse=True)
def fresh():
    db.conn().execute("PRAGMA foreign_keys=OFF")
    for t in ("boot_results", "boot_runs", "games", "play_stats", "core_updates", "core_update_log"):
        db.run(f"DELETE FROM {t}")
    for k in ("boottest", "boottest_request", "coreupdate", "coreupdate_test", "coreupdate_check_request",
              "coreupdate_last_check"):
        db.set_setting(k, None)
    db.set_setting("enabled_systems", ["nes", "snes"])
    for d in (CORES_DIR, coreupdate.CANDIDATE_DIR, coreupdate.PREVIOUS_DIR):
        shutil.rmtree(d, ignore_errors=True)
    put_core(CORES_DIR, "fceumm", "old", OLD)
    put_core(CORES_DIR, "snes9x", "old")             # an older build: no source in its report
    (CORES_DIR / "ppsspp-thread-wasm.data").write_bytes(b"old" * 2048)       # threads-only PSP core
    (CORES_DIR / "reports" / "ppsspp.json").write_text(json.dumps({"core": "ppsspp", "fixes": "rcade", "source": OLD}))
    for gid, sid, title in [(1, "nes", "Alpha"), (2, "snes", "Gamma")]:
        db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(?,?,?,?,?,?,?)",
               (gid, 1, sid, f"{title}.rom", f"{title}.rom", title, title.lower()))
    yield


def runner():
    c = TestClient(app)
    c.headers["X-Rcade-Token"] = boottest.token()
    return c


def upload(c, core, source, tag="new"):
    data = (tag.encode() * 2048)
    rep = json.dumps({"core": core, "rcade": True, "source": source}).encode()
    return c.post(f"/api/coreupdate/candidate/{core}", data={"source": source},
                  files={"normal": ("n", data), "legacy": ("l", data), "report": ("r", rep)})


def start_candidate_run(c):
    assert c.post("/api/coreupdate/test").json()["cores"]
    p = c.post("/api/boottest/plan", json={}).json()
    assert p["due"] and p["trigger"] == "candidate"
    return p


def test_plan_lists_installed_cores():
    c = runner()
    db.set_setting("coreupdate_last_check", int(time.time()))   # (run inside the nightly window too)
    assert c.post("/api/coreupdate/plan", json={}).json() == {"due": False}
    db.set_setting("coreupdate_check_request", {"at": 1})
    p = c.post("/api/coreupdate/plan", json={"version": "t"}).json()
    assert p["due"]
    assert {x["core"]: x["installed"] for x in p["cores"]} == {"fceumm": OLD, "snes9x": None, "ppsspp": OLD}
    assert {x["core"]: x["kind"] for x in p["cores"]}["ppsspp"] == "thread"
    assert c.post("/api/coreupdate/plan", json={}).json() == {"due": False}     # once per request


def test_builder_needs_token():
    assert TestClient(app).post("/api/coreupdate/plan", json={}).status_code == 403


def test_passing_candidate_is_installed():
    c = runner()
    assert upload(c, "fceumm", NEW).status_code == 200
    assert upload(c, "mednafen_vb", NEW).status_code == 400          # not an installed patched core
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    p = start_candidate_run(c)
    assert [g["system_id"] for g in p["games"]] == ["nes"]          # only systems using the candidate
    assert coreupdate.under_test() == ["fceumm"]

    # only the test browser gets the candidate
    ver = coreupdate.candidate_version("fceumm")
    bt = TestClient(app)
    bt.cookies.set("rcade_session", "bt." + boottest.token())
    r = bt.get(f"/ejsv/{ver}/data/cores/fceumm-wasm.data")
    assert r.status_code == 200 and r.content.startswith(b"new")
    assert TestClient(app).get(f"/ejsv/{ver}/data/cores/fceumm-wasm.data").status_code == 404
    assert bt.get(f"/ejsv/{ver}/data/cores/snes9x-wasm.data").content.startswith(b"old")   # not a candidate
    assert coreupdate.candidate_version("fceumm") in \
        __import__("app.api_library", fromlist=["x"])._ejs_path({"boottest": True}, "fceumm")
    assert "cand-" not in __import__("app.api_library", fromlist=["x"])._ejs_path({"id": 5}, "fceumm")

    rid = p["run_id"]
    c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "pass", "exact": True})
    c.post(f"/api/boottest/runs/{rid}/finish")
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"new")
    assert (coreupdate.PREVIOUS_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    assert coreupdate.installed_source("fceumm") == NEW
    assert coreupdate.candidates() == [] and coreupdate.under_test() == []
    assert db.q1("SELECT result FROM core_update_log ORDER BY id DESC LIMIT 1")["result"] == "installed"
    # the candidate run doesn't count as the systems' own status
    assert all(s["latest"] is None for s in boottest.overview()["systems"])


def test_failing_candidate_is_dropped():
    c = runner()
    upload(c, "fceumm", NEW)
    rid = start_candidate_run(c)["run_id"]
    c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "blank"})
    c.post(f"/api/boottest/runs/{rid}/finish")
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    row = coreupdate._row("fceumm")
    assert row["rejected"] == NEW and row["candidate"] is None
    assert not (coreupdate.CANDIDATE_DIR / "fceumm-wasm.data").exists()
    db.set_setting("coreupdate_check_request", {"at": 1})
    p = c.post("/api/coreupdate/plan", json={}).json()
    assert {x["core"]: x["rejected"] for x in p["cores"]}["fceumm"] == NEW      # not rebuilt until upstream moves


def test_exactness_regression_rejects():
    c = runner()
    # the installed build was exact in last night's run
    db.run("INSERT INTO boot_runs(id, started_at, finished_at, trigger) VALUES(50, 1, 2, 'nightly')")
    db.run("INSERT INTO boot_results(run_id, system_id, core, status, at, exact) VALUES(50, 'nes', 'fceumm', 'pass', 1, 1)")
    upload(c, "fceumm", NEW)
    rid = start_candidate_run(c)["run_id"]
    c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "pass", "exact": False})
    c.post(f"/api/boottest/runs/{rid}/finish")
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    assert "exact" in db.q1("SELECT note FROM core_update_log WHERE result='rejected'")["note"]


def test_untested_candidate_is_rejected_and_stale_run_abandoned():
    c = runner()
    upload(c, "snes9x", NEW)
    rid = start_candidate_run(c)["run_id"]
    c.post(f"/api/boottest/runs/{rid}/finish")            # nothing reported
    assert coreupdate._row("snes9x")["rejected"] == NEW
    upload(c, "snes9x", "c" * 40)
    rid = start_candidate_run(c)["run_id"]
    db.run("UPDATE boot_runs SET started_at=1 WHERE id=?", (rid,))
    boottest._close_stale(10 ** 10)
    row = coreupdate._row("snes9x")
    assert row["candidate"] is None and row["rejected"] == NEW      # dropped, but not held against it


def test_revert_swaps_builds():
    c = runner()
    upload(c, "fceumm", NEW)
    rid = start_candidate_run(c)["run_id"]
    c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "pass"})
    c.post(f"/api/boottest/runs/{rid}/finish")
    coreupdate.revert("fceumm")
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    assert (coreupdate.PREVIOUS_DIR / "fceumm-wasm.data").read_bytes().startswith(b"new")
    row = coreupdate._row("fceumm")
    assert row["installed"] == OLD and row["rejected"] == NEW


def test_thread_core_candidate():
    db.set_setting("enabled_systems", ["psp"])
    db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(9,1,'psp','p.iso','p.iso','Psp','psp')")
    c = runner()
    rep = json.dumps({"core": "ppsspp", "fixes": "rcade", "source": NEW}).encode()
    assert c.post("/api/coreupdate/candidate/ppsspp", data={"source": NEW},
                  files={"normal": ("n", b"x" * 4096), "legacy": ("l", b"x" * 4096), "report": ("r", rep)}).status_code == 400
    assert c.post("/api/coreupdate/candidate/ppsspp", data={"source": NEW},
                  files={"thread": ("t", b"new" * 2048), "report": ("r", rep)}).status_code == 200
    p = start_candidate_run(c)
    assert [g["system_id"] for g in p["games"]] == ["psp"]
    ver = coreupdate.candidate_version("ppsspp")
    bt = TestClient(app)
    bt.cookies.set("rcade_session", "bt." + boottest.token())
    assert bt.get(f"/ejsv/{ver}/data/cores/ppsspp-thread-wasm.data").content.startswith(b"new")
    c.post(f"/api/boottest/runs/{p['run_id']}/results", json={"system_id": "psp", "game_id": 9, "status": "pass"})
    c.post(f"/api/boottest/runs/{p['run_id']}/finish")
    assert (CORES_DIR / "ppsspp-thread-wasm.data").read_bytes().startswith(b"new")
    assert (coreupdate.PREVIOUS_DIR / "ppsspp-thread-wasm.data").read_bytes().startswith(b"old")
    assert coreupdate.installed_source("ppsspp") == NEW


def test_slower_candidate_is_rejected():
    c = runner()
    upload(c, "fceumm", NEW)
    rid = start_candidate_run(c)["run_id"]
    assert c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "pass", "fps": 60,
                  "ms_frame": 6.5, "base_ms": 4.0, "base_fps": 60}).status_code == 200
    c.post(f"/api/boottest/runs/{rid}/finish")
    assert (CORES_DIR / "fceumm-wasm.data").read_bytes().startswith(b"old")
    assert "slower" in db.q1("SELECT note FROM core_update_log WHERE result='rejected'")["note"]


def test_speed_noise_is_tolerated():
    assert coreupdate._slower({"ms_frame": 4.8, "base_ms": 4.0, "fps": 60, "base_fps": 60}) == ""    # +20%
    assert coreupdate._slower({"ms_frame": 1.9, "base_ms": 1.0, "fps": 60, "base_fps": 60}) == ""    # +90% but < 1 ms
    assert coreupdate._slower({"ms_frame": 4.0, "base_ms": 4.0, "fps": 55, "base_fps": 60})          # frame rate dropped
    assert coreupdate._slower({"ms_frame": None, "base_ms": None, "fps": 60, "base_fps": None}) == ""


def test_patch_change_is_part_of_the_build_key():
    c = runner()
    assert c.post("/api/coreupdate/candidate/fceumm", data={"source": OLD, "patch": "abc123"},
                  files={"normal": ("n", b"new" * 2048), "legacy": ("l", b"new" * 2048),
                         "report": ("r", json.dumps({"core": "fceumm", "rcade": True, "source": OLD, "patch": "abc123"}).encode())}
                  ).status_code == 200
    assert coreupdate._row("fceumm")["candidate"] == OLD + "@abc123"
    rid = start_candidate_run(c)["run_id"]
    c.post(f"/api/boottest/runs/{rid}/results", json={"system_id": "nes", "game_id": 1, "status": "pass"})
    c.post(f"/api/boottest/runs/{rid}/finish")
    db.set_setting("coreupdate_check_request", {"at": 1})
    p = {x["core"]: x for x in c.post("/api/coreupdate/plan", json={}).json()["cores"]}
    assert p["fceumm"]["installed"] == OLD and p["fceumm"]["patch"] == "abc123"
