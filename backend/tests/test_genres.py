"""Run with: cd backend && python -m pytest tests"""
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from app import db, wikidata  # noqa: E402


def test_catchall_action_takes_wikidatas_specific_genre(monkeypatch):
    """libretro-database files Phantasy Star (Master System) under "Action": Wikidata's genre for
    the same game on the same system replaces that catch-all, and only that."""
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'genre-test', '/nowhere')").lastrowid
    fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'SMS', 'sms')", (src,)).lastrowid

    def add(title, genre):
        return db.run("INSERT INTO games(folder_id, system_id, rel_path, file_name, size, mtime, title, sort_title, genre)"
                      " VALUES(?, 'sms', ?, ?, 1, 1, ?, ?, ?)", (fid, title + ".sms", title + ".sms", title, title.lower(), genre)).lastrowid
    ps = add("Phantasy Star (Japan)", "Action")
    rtype = add("R-Type", "Action")
    shinobi = add("Shinobi", "Action")            # Wikidata says "action game" too: stays
    golf = add("Great Golf", "Sports")             # not the catch-all: never touched
    unknown = add("Nobody Knows This", "Action")   # not on Wikidata: stays
    idx = {"phantasystar": "Role-playing (RPG)", "rtype": "Shoot'em Up", "shinobi": "Action", "greatgolf": "Racing"}
    monkeypatch.setattr(wikidata, "genres", lambda sid: idx if sid == "sms" else {})
    monkeypatch.setitem(wikidata.PLATFORMS, "sms", ["Q0"])

    assert sorted(t for _, t, _ in wikidata.refine_catchall(dry_run=True)) == ["Phantasy Star (Japan)", "R-Type"]
    assert wikidata.refine_catchall() == 2
    genre = lambda gid: db.q1("SELECT genre FROM games WHERE id=?", (gid,))["genre"]
    assert (genre(ps), genre(rtype), genre(shinobi), genre(golf), genre(unknown)) == \
        ("Role-playing (RPG)", "Shoot'em Up", "Action", "Sports", "Action")
    assert wikidata.refine_catchall() == 0     # the same result each time


def test_wikidata_labels_map_to_the_librarys_genres():
    bg = wikidata.best_genre
    assert bg(["action-adventure game"]) == "Action"           # not Adventure: "adventure game" is inside it
    assert bg(["action adventure game"]) == "Action"
    assert bg(["action-adventure game", "platform game"]) == "Platform"
    assert bg(["adventure game"]) == "Adventure"
    assert bg(["graphic adventure game", "point-and-click adventure game"]) == "Adventure"
    assert bg(["role-playing video game"]) == "Role-playing (RPG)"
    assert bg(["action role-playing game"]) == "Action role-playing"
    assert bg(["shoot 'em up", "science fiction video game"]) == "Shoot'em Up"
    assert bg(["science fiction video game"]) is None            # a theme, not a genre


def test_a_wikidata_service_that_says_too_many_rests(monkeypatch):
    """A 429 (QLever's hourly budget, Wikimedia's limit): that service isn't asked again until
    its retry time; the other still is."""
    import time
    asked = []

    class R:
        def __init__(self, code, headers=None):
            self.status_code, self.headers = code, headers or {}

        def json(self):
            return {"results": {"bindings": [{"ok": 1}]}}

    class C:
        def get(self, url, **kw):
            asked.append(url.split("/")[2])
            return R(429, {"retry-after": "1000"}) if "qlever" in url else R(429)

    monkeypatch.setattr(wikidata, "http", lambda: C())
    monkeypatch.setattr(wikidata, "_resting", {})
    assert wikidata._query("SELECT 1") == []
    assert asked == ["qlever.cs.uni-freiburg.de", "query.wikidata.org"]
    assert wikidata._query("SELECT 1") == [] and len(asked) == 2        # both resting: nothing asked
    rest = wikidata._resting
    assert 990 < rest[wikidata.ENDPOINTS[0]] - time.time() <= 1000       # its own retry-after
    assert 3590 < rest[wikidata.ENDPOINTS[1]] - time.time() <= 3600      # none given: an hour
