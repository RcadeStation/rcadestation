"""Pass the controller relays. Run with: cd backend && python -m pytest tests"""
import asyncio
import os
import tempfile
import time

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db, relay  # noqa: E402

app = FastAPI()
app.include_router(relay.router)
who = {"id": 1}


def fake_user():
    return db.q1("SELECT id, username, is_admin FROM users WHERE id=?", (who["id"],))


app.dependency_overrides[auth.require_user] = fake_user
client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    c = db.conn()
    c.execute("PRAGMA foreign_keys=OFF")
    for t in ("relay_chat", "relay_turns", "relay_members", "relays", "games", "users"):
        db.run(f"DELETE FROM {t}")
    for i, n in ((1, "ann"), (2, "bob"), (3, "cat")):
        db.run("INSERT INTO users(id, username, password_hash, created_at) VALUES(?,?,?,?)", (i, n, "x", 0))
    db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(1,1,'nes','a.nes','a.nes','Zelda','zelda')")
    db.set_setting("enabled_systems", ["nes"])
    who["id"] = 1
    yield


def as_user(uid):
    who["id"] = uid


def new_relay(**kw):
    r = client.post("/api/relays", json={"game_id": 1, "turn_min": 5, "window_min": 15, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_create_offers_first_turn_to_creator():
    r = new_relay()
    assert r["current"]["status"] == "offered" and r["current"]["user"]["id"] == 1
    assert r["members"][0]["id"] == 1 and r["can_manage"]


def test_bad_options_refused():
    assert client.post("/api/relays", json={"game_id": 1, "turn_min": 7, "window_min": 15}).status_code == 400
    assert client.post("/api/relays", json={"game_id": 99, "turn_min": 5, "window_min": 15}).status_code == 400


def test_full_rotation_carries_the_game():
    rid = new_relay()["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    as_user(3); client.post(f"/api/relays/{rid}/join")
    # only the player whose turn it is can start
    assert client.post(f"/api/relays/{rid}/start").status_code == 409
    as_user(1)
    t = client.post(f"/api/relays/{rid}/start").json()
    assert t["has_state"] is False and t["next"] == "bob" and t["remaining"] == 300
    tid = t["turn"]
    # starting again (coming back) gives the same turn
    assert client.post(f"/api/relays/{rid}/start").json()["turn"] == tid
    assert client.put(f"/api/relays/{rid}/turns/{tid}/state", content=b"STATE-1").status_code == 200
    client.put(f"/api/relays/{rid}/turns/{tid}/save", content=b"SRAM-1", headers={"X-Save-Name": "Zelda.srm"})
    # someone else can't write into this turn
    as_user(2)
    assert client.put(f"/api/relays/{rid}/turns/{tid}/state", content=b"X").status_code == 409
    as_user(1)
    out = client.post(f"/api/relays/{rid}/turns/{tid}/pass", json={}).json()
    assert out["next"] == "bob"
    # bob gets the game ann left
    as_user(2)
    t2 = client.post(f"/api/relays/{rid}/start").json()
    assert t2["has_state"] and t2["has_save"] and t2["save_name"] == "Zelda.srm" and t2["n"] == 2
    got = client.get(f"/api/relays/{rid}/turns/{t2['turn']}/resume/state")
    assert got.content == b"STATE-1"
    # bob passes without saving: progress stays as it was, cat is next
    client.post(f"/api/relays/{rid}/turns/{t2['turn']}/pass", json={})
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["user"]["name"] == "cat" and v["turns"] == 2
    assert [h["user"]["name"] for h in v["history"]] == ["bob", "ann"]


def test_offer_expiry_skips_and_time_limit_ends_turn():
    rid = new_relay()["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    # ann never starts: skipped, bob is offered
    db.run("UPDATE relay_turns SET expires_at=? WHERE relay_id=?", (int(time.time()) - 1, rid))
    asyncio.run(relay._tick_once())
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["user"]["name"] == "bob" and v["history"][0]["status"] == "skipped"
    # bob plays, checkpoints, then vanishes past the deadline: the server ends it with his checkpoint
    as_user(2)
    tid = client.post(f"/api/relays/{rid}/start").json()["turn"]
    client.put(f"/api/relays/{rid}/turns/{tid}/state", content=b"BOB")
    db.run("UPDATE relay_turns SET deadline=?, started_at=? WHERE id=?", (int(time.time()) - relay.GRACE - 5, int(time.time()) - 400, tid))
    asyncio.run(relay._tick_once())
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["user"]["name"] == "ann" and v["progress_at"]
    assert v["history"][0]["reason"] == "time"
    as_user(1)
    t = client.post(f"/api/relays/{rid}/start").json()
    assert client.get(f"/api/relays/{rid}/turns/{t['turn']}/resume/state").content == b"BOB"


def test_leaving_mid_turn_passes_on():
    rid = new_relay()["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    as_user(1)
    client.post(f"/api/relays/{rid}/start")
    v = client.post(f"/api/relays/{rid}/leave").json()
    assert v["current"]["user"]["name"] == "bob" and not v["member"]


def test_solo_relay_comes_back_round_and_join_fills_empty_queue():
    rid = new_relay()["id"]
    t = client.post(f"/api/relays/{rid}/start").json()
    client.post(f"/api/relays/{rid}/turns/{t['turn']}/pass", json={})
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["user"]["name"] == "ann" and v["current"]["n"] == 2
    client.post(f"/api/relays/{rid}/leave")
    assert client.get(f"/api/relays/{rid}").json()["current"] is None
    as_user(3)
    v = client.post(f"/api/relays/{rid}/join").json()
    assert v["current"]["user"]["name"] == "cat"


def test_only_creator_or_admin_manages():
    rid = new_relay()["id"]
    as_user(2)
    assert client.post(f"/api/relays/{rid}/end", json={"beaten": True}).status_code == 403
    db.run("UPDATE users SET is_admin=1 WHERE id=2")
    v = client.post(f"/api/relays/{rid}/end", json={"beaten": True}).json()
    assert v["status"] == "done" and v["current"] is None
    assert client.delete(f"/api/relays/{rid}").status_code == 200


def test_manual_turn_has_no_clock_and_grab_goes_to_first_taker():
    rid = new_relay(mode="manual", next_rule="grab")["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    as_user(3); client.post(f"/api/relays/{rid}/join")
    as_user(1)
    t = client.post(f"/api/relays/{rid}/start").json()
    assert t["remaining"] is None and t["mode"] == "manual" and t["next"] is None
    client.put(f"/api/relays/{rid}/turns/{t['turn']}/state", content=b"ANN")
    # nobody's clock runs out on a manual turn
    asyncio.run(relay._tick_once())
    assert client.get(f"/api/relays/{rid}").json()["current"]["status"] == "playing"
    out = client.post(f"/api/relays/{rid}/turns/{t['turn']}/pass", json={}).json()
    assert out["grab"]
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["status"] == "open"
    # the one who handed off can't grab it back; cat grabs it before bob
    assert client.post(f"/api/relays/{rid}/start").status_code == 409
    as_user(3)
    t3 = client.post(f"/api/relays/{rid}/start").json()
    assert t3["has_state"] and t3["n"] == 2
    as_user(2)
    r = client.post(f"/api/relays/{rid}/start")
    assert r.status_code == 409


def test_grab_nobody_takes_falls_back_to_queue():
    rid = new_relay(next_rule="grab")["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    as_user(1)
    t = client.post(f"/api/relays/{rid}/start").json()
    client.post(f"/api/relays/{rid}/turns/{t['turn']}/pass", json={})
    db.run("UPDATE relay_turns SET expires_at=? WHERE relay_id=? AND status='open'", (int(time.time()) - 1, rid))
    asyncio.run(relay._tick_once())
    v = client.get(f"/api/relays/{rid}").json()
    assert v["current"]["status"] == "offered" and v["current"]["user"]["name"] == "bob"
    # ending the relay during a grab closes it cleanly
    rid2 = new_relay(next_rule="grab")["id"]
    as_user(2); client.post(f"/api/relays/{rid2}/join")
    as_user(1)
    t = client.post(f"/api/relays/{rid2}/start").json()
    client.post(f"/api/relays/{rid2}/turns/{t['turn']}/pass", json={})
    v = client.post(f"/api/relays/{rid2}/end", json={}).json()
    assert v["status"] == "stopped" and v["current"] is None


def test_chat_is_kept_with_system_lines_and_requests():
    rid = new_relay()["id"]
    as_user(2); client.post(f"/api/relays/{rid}/join")
    client.post(f"/api/relays/{rid}/chat", json={"text": "hi all"})
    as_user(1)
    client.post(f"/api/relays/{rid}/start")
    as_user(2)
    assert client.post(f"/api/relays/{rid}/request").status_code == 200
    as_user(3)
    assert client.post(f"/api/relays/{rid}/request").status_code == 409   # not in the queue
    chat = client.get(f"/api/relays/{rid}/chat").json()
    texts = [m["text"] for m in chat]
    assert texts[0] == "ann started the session." and "hi all" in texts and "bob would like a turn." in texts
    assert next(m for m in chat if m["text"] == "hi all")["user"]["name"] == "bob"
