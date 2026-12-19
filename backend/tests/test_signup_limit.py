"""Open sign-up: at most a few new accounts an hour from one address."""
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db  # noqa: E402
from app.main import app  # noqa: E402


def test_one_address_makes_five_accounts_an_hour_then_waits():
    db.set_setting("registration_mode", "open")
    auth._signups.clear()
    c = TestClient(app)
    h = {"cf-connecting-ip": "203.0.113.7"}
    for i in range(auth.SIGNUPS_PER_HOUR):
        r = c.post("/api/auth/register", headers=h, json={"username": f"limit{i}", "password": "a-long-password", "email": f"limit{i}@example.invalid"})
        assert r.status_code == 200, r.text
    r = c.post("/api/auth/register", headers=h, json={"username": "limit-extra", "password": "a-long-password", "email": "x@example.invalid"})
    assert r.status_code == 429
    # another address isn't held up
    r = c.post("/api/auth/register", headers={"cf-connecting-ip": "203.0.113.8"}, json={"username": "other", "password": "a-long-password", "email": "o@example.invalid"})
    assert r.status_code == 200, r.text


def test_a_name_already_taken_doesnt_count():
    db.set_setting("registration_mode", "open")
    auth._signups.clear()
    c = TestClient(app)
    h = {"cf-connecting-ip": "203.0.113.9"}
    assert c.post("/api/auth/register", headers=h, json={"username": "taken", "password": "a-long-password", "email": "t@example.invalid"}).status_code == 200
    for _ in range(auth.SIGNUPS_PER_HOUR + 2):
        r = c.post("/api/auth/register", headers=h, json={"username": "taken", "password": "a-long-password", "email": "t2@example.invalid"})
        assert r.status_code != 429
    assert len(auth._signups["203.0.113.9"]) == 1
