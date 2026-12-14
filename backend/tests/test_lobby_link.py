"""Link cable lobbies. Run with: cd backend && python -m pytest tests"""
import json
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import cores, db, lobby  # noqa: E402

app = FastAPI()
app.include_router(lobby.router)
GAMES = ((1, "gb", "Red"), (2, "gb", "Blue"), (3, "gbc", "Gold"), (4, "nes", "Zelda"))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    db.conn().execute("PRAGMA foreign_keys=OFF")
    for t in ("mp_sessions", "games", "users"):
        db.run(f"DELETE FROM {t}")
    for i, n in ((1, "ann"), (2, "bob"), (3, "cat")):
        db.run("INSERT INTO users(id, username, password_hash, created_at) VALUES(?,?,?,?)", (i, n, "x", 0))
    for i, s, t in GAMES:
        db.run("INSERT INTO games(id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(?,1,?,?,?,?,?)",
               (i, s, t, t, t, t))
    db.set_setting("enabled_systems", ["gb", "gbc", "nes"])
    monkeypatch.setattr(lobby, "link_system", lambda s: s in ("gb", "gbc"))
    monkeypatch.setattr(lobby, "rollback_game", lambda g: True)
    monkeypatch.setattr(lobby, "_user_from_ws", lambda ws: db.q1("SELECT id, username, avatar, is_admin FROM users WHERE id=?",
                                                                (int(ws.query_params["u"]),)))
    lobby.hub.lobbies.clear()
    yield


class Player:
    def __init__(self, client, uid):
        self.cm = client.websocket_connect(f"/api/ws?u={uid}")
        self.ws = self.cm.__enter__()
        self.say("hello", tab=f"tab{uid}")

    def say(self, t, **kw):
        self.ws.send_text(json.dumps({"t": t, **kw}))

    def until(self, t, ok=lambda m: True):
        for _ in range(60):
            m = json.loads(self.ws.receive_text())
            if m["t"] == t and ok(m):
                return m
        raise AssertionError(f"no {t}")


@pytest.fixture
def people():
    with TestClient(app) as client:
        ps = [Player(client, 1), Player(client, 2), Player(client, 3)]
        yield ps
        for p in ps:
            p.cm.__exit__(None, None, None)


def make(ann, **kw):
    ann.say("create", mode="link", game_id=1, max=4, **kw)
    return ann.until("lobby")["lobby"]


def test_two_players_each_with_their_game(people):
    ann, bob, cat = people
    lb = make(ann)
    assert lb["mode"] == "link" and lb["max"] == 2
    ann.say("start")
    assert "second player" in ann.until("error")["msg"]

    bob.say("join", id=lb["id"])
    got = bob.until("lobby", lambda m: len(m["lobby"]["players"]) == 2)["lobby"]
    assert [p["game"]["id"] for p in got["players"]] == [1, 1]      # starts with the host's
    cat.say("join", id=lb["id"])
    assert "full" in cat.until("error")["msg"]

    bob.say("game", game_id=4)
    assert "Game Boy" in bob.until("error")["msg"]
    bob.say("ready", v=True)
    bob.say("game", game_id=3)                                      # a new pick needs a new ready
    got = bob.until("lobby", lambda m: m["lobby"]["players"][1]["game"]["id"] == 3)["lobby"]
    assert got["game"]["id"] == 1 and not got["players"][1]["ready"]
    bob.say("ready", v=True)
    ann.until("lobby", lambda m: len(m["lobby"]["players"]) == 2 and m["lobby"]["players"][1]["ready"])
    ann.say("start")
    a, b = ann.until("start"), bob.until("start")
    assert a["link"] == b["link"] == [1, 3] and a["sync"]
    assert (a["slot"], a["game_id"]) == (0, 1) and (b["slot"], b["game_id"]) == (1, 3)

    bob.say("game", game_id=2)                                      # not while the cable is in
    assert "ended" in bob.until("error")["msg"]
    lobby.hub.activity[1] = {"game_id": 1, "mode": "multiplayer"}
    assert lobby.watch_source(1) is None                            # nobody watches a link game


def test_host_changes_the_lobbys_game_too(people):
    ann = people[0]
    make(ann)
    ann.say("game", game_id=3)
    assert ann.until("lobby", lambda m: m["lobby"]["game"]["id"] == 3)["lobby"]["players"][0]["game"]["id"] == 3


def test_other_systems_refused(people):
    ann = people[0]
    ann.say("create", mode="link", game_id=4)
    assert "Game Boy" in ann.until("error")["msg"]


def test_ordinary_lobbies_unchanged(people):
    ann, bob, _ = people
    ann.say("create", game_id=4, max=3)
    lb = ann.until("lobby")["lobby"]
    assert lb["mode"] == "multiplayer" and lb["max"] == 3 and "game" not in lb["players"][0]
    bob.say("join", id=lb["id"])
    bob.until("lobby")
    bob.say("game", game_id=1)      # guests don't pick here
    bob.say("ready", v=True)
    ann.until("lobby", lambda m: len(m["lobby"]["players"]) == 2 and m["lobby"]["players"][1]["ready"])
    ann.say("start")
    m = bob.until("start")
    assert m["link"] is None and m["game_id"] == 4
    lobby.hub.activity[1] = {"game_id": 4, "mode": "multiplayer"}
    assert lobby.watch_source(1)["source"] == 1


def test_core_without_the_cable(tmp_path, monkeypatch):
    monkeypatch.setattr(cores, "CORES_DIR", tmp_path)
    monkeypatch.setattr(cores, "rollback_core", lambda *a: True)
    assert not cores.link_system("gb")
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "gambatte.json").write_text('{"link": true}')
    assert cores.link_system("gb") and cores.link_system("gbc") and not cores.link_system("nes")


# ---------------------------------------------------------------- saves: both or neither
import hashlib  # noqa: E402
import threading  # noqa: E402

from app import auth, saves  # noqa: E402

as_user = {"id": 1}
app.dependency_overrides[auth.require_user] = lambda: dict(as_user)


def run_for(*players):
    lb = {"players": {u: {"id": u, "slot": i, "game": {"id": g}} for i, (u, g) in enumerate(players)}}

    async def go():
        return lobby._link_start(lb)
    import asyncio
    return asyncio.run(go())


def send(client, run, uid, data, pair, base=None, rtc=None):
    as_user["id"] = uid
    h = {"X-Link-Pair": ",".join(pair), "X-Save-Name": "g.srm"}
    if base:
        h["X-Save-Base"] = base
    if rtc:
        h["X-Save-Rtc"] = str(rtc)
    return client.put(f"/api/link/{run}/save", content=data, headers=h)


key = lobby._save_key
sha = lambda b: hashlib.sha1(b).hexdigest()


@pytest.fixture
def link(monkeypatch, tmp_path):
    monkeypatch.setattr(saves, "USER_DIR", tmp_path)
    monkeypatch.setattr(lobby, "LINK_SAVE_WAIT", 0.05)
    for t in ("saves", "save_versions"):
        db.run(f"DELETE FROM {t}")
    with TestClient(app) as c:
        yield c


def cur(uid, gid):
    r = saves.current(uid, gid)
    return r and saves.current_file(uid, gid).read_bytes()


def test_pair_is_stored_only_when_both_agree(link):
    a0, b0 = b"A0" * 100, b"B0" * 100
    saves.put(1, 1, a0, "a.srm", None, None, None)
    saves.put(2, 3, b0, "b.srm", None, None, None, 1000)
    run = run_for((1, 1), (2, 3))
    a1, b1 = b"A1" * 100, b"B1" * 100
    pair = [key(a1, None), key(b1, 1000)]
    assert send(link, run, 1, a1, pair, sha(a0)).json() == {"stored": False}
    assert (cur(1, 1), cur(2, 3)) == (a0, b0)                      # half a trade changes nothing
    other = [key(b"A2" * 100, None), key(b1, 1000)]
    assert not send(link, run, 2, b1, other, sha(b0), 1000).json()["stored"]     # a different moment
    assert (cur(1, 1), cur(2, 3)) == (a0, b0)
    r = send(link, run, 2, b1, pair, sha(b0), 1000).json()
    assert r["stored"] and r["sha1"] == sha(b1)
    assert (cur(1, 1), cur(2, 3)) == (a1, b1) and saves.current(2, 3)["rtc"] == 1000
    assert send(link, run, 1, a1, pair, sha(a0)).json()["sha1"] == sha(a1)       # asking again: the same answer
    v = saves.history(1, 1)["versions"]
    assert [x["reason"] for x in v] == ["link", "play"]


def test_both_waiting_at_once(link, monkeypatch):
    monkeypatch.setattr(lobby, "LINK_SAVE_WAIT", 5)
    run = run_for((1, 1), (2, 3))
    a, b = b"A1" * 50, b"B1" * 50
    pair = [key(a, None), key(b, None)]
    out = {}
    t = threading.Thread(target=lambda: out.update(send(link, run, 1, a, pair).json()))
    t.start()
    import time
    time.sleep(0.5)
    assert send(link, run, 2, b, pair).json()["stored"]
    t.join(3)
    assert out["stored"] and out["sha1"] == sha(a)


def test_other_people_and_bad_pairs_refused(link):
    run = run_for((1, 1), (2, 3))
    assert send(link, run, 3, b"x", ["-", "-"]).status_code == 404
    assert send(link, "nope", 1, b"x", ["-", "-"]).status_code == 404
    assert send(link, run, 1, b"x" * 10, [key(b"y" * 10, None), "-"]).status_code == 400


def test_blank_half_blocks_both(link):
    a0, b1 = b"A0" * 100, b"B1" * 100
    saves.put(1, 1, a0, "a.srm", None, None, None)
    run = run_for((1, 1), (2, 3))
    blank = b"\xff" * 200
    pair = [key(blank, None), key(b1, None)]
    send(link, run, 1, blank, pair)
    assert send(link, run, 2, b1, pair).status_code == 409
    assert cur(1, 1) == a0 and cur(2, 3) is None


def test_untouched_save_never_replaces_newer_one(link):
    a0, newer = b"A0" * 100, b"A9" * 100
    saves.put(1, 1, a0, "a.srm", None, None, None)
    run = run_for((1, 1), (2, 4))
    saves.put(1, 1, newer, "a.srm", sha(a0), "phone", "Phone")     # played on elsewhere meanwhile
    pair = [key(a0, None), "-"]
    send(link, run, 1, a0, pair, sha(a0))
    assert send(link, run, 2, b"", pair).json()["stored"]
    assert cur(1, 1) == newer


def test_one_failing_half_undoes_the_other(link, monkeypatch):
    a0, b0, a1, b1 = (x * 100 for x in (b"A0", b"B0", b"A1", b"B1"))
    saves.put(1, 1, a0, "a.srm", None, None, None)
    saves.put(2, 3, b0, "b.srm", None, None, None)
    real = saves._set_current

    def broken(uid, *a, **k):
        if uid == 2:
            raise OSError("disk full")
        return real(uid, *a, **k)
    monkeypatch.setattr(saves, "_set_current", broken)
    half = lambda u, g, d, b: {"uid": u, "gid": g, "data": d, "name": "x", "base": sha(b), "rtc": None, "device_id": None, "device": None}
    with pytest.raises(OSError):
        saves.put_pair([half(1, 1, a1, a0), half(2, 3, b1, b0)])
    assert (cur(1, 1), cur(2, 3)) == (a0, b0)       # player 1's file had been written: put back


def test_clock_stays_when_a_writer_does_not_know_it(link):
    saves.put(1, 3, b"s1" * 9, "g.srm", None, None, None, 5000)
    saves.put(1, 3, b"s2" * 9, "g.srm", None, None, None)
    assert saves.current(1, 3)["rtc"] == 5000
    saves.put(1, 3, b"s2" * 9, "g.srm", None, None, None, 6000)
    assert saves.current(1, 3)["rtc"] == 6000


def test_save_from_before_the_link_game_is_kept(link):
    saves.put(1, 1, b"before", "a.srm", None, None, None)
    for i in range(30):
        base = saves.current(1, 1)["sha1"]
        half = {"uid": 1, "gid": 1, "data": b"link%02d" % i, "name": "a", "base": base, "rtc": None, "device_id": None, "device": None}
        saves.put_pair([half, {"data": b""}])
    v = saves.history(1, 1)["versions"]
    assert len(v) < 15 and any(x["reason"] == "play" for x in v)
