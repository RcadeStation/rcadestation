"""Run with: cd backend && python -m pytest tests"""
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.scanner import FolderUnreadable, scan_folder, scan_folders  # noqa: E402
from app.storage import LocalSource  # noqa: E402


def test_converted_game_keeps_its_row_and_saves(tmp_path):
    """bin/cue converted to CHD: the same game, so its saves must survive the scan."""
    d = tmp_path / "Saturn"
    d.mkdir()
    (d / "Astal.cue").write_text('FILE "Astal.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
    (d / "Astal.bin").write_bytes(b"\0" * 2352)
    (d / "Other.chd").write_bytes(b"x")
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'Saturn', 'saturn')", (src,)).lastrowid
    folder = db.q1("SELECT * FROM folders WHERE id=?", (fid,))
    scan_folder(folder, 1)
    before = {r["rel_path"]: r["id"] for r in db.q("SELECT id, rel_path FROM games WHERE folder_id=?", (fid,))}
    assert set(before) == {"Astal.cue", "Other.chd"}
    gid = before["Astal.cue"]
    db.run("INSERT INTO users(id, username, password_hash, created_at) VALUES(900, 'scan-test', 'x', 1)")
    db.run("INSERT INTO saves(user_id, game_id, file_name, sha1, size, updated_at) VALUES(900, ?, 'a.srm', 'abc', 1, 1)", (gid,))

    (d / "Astal.cue").unlink()
    (d / "Astal.bin").unlink()
    (d / "Astal.chd").write_bytes(b"chd")
    added, removed = scan_folder(folder, 2)
    after = {r["rel_path"]: r["id"] for r in db.q("SELECT id, rel_path FROM games WHERE folder_id=?", (fid,))}
    assert after == {"Astal.chd": gid, "Other.chd": before["Other.chd"]}
    assert (added, removed) == (0, 0)
    assert db.q1("SELECT COUNT(*) n FROM saves WHERE game_id=?", (gid,))["n"] == 1
    assert db.q1("SELECT file_name, size FROM games WHERE id=?", (gid,)) == {"file_name": "Astal.chd", "size": 3}

    # a game that's really gone still goes
    (d / "Other.chd").unlink()
    assert scan_folder(folder, 3) == (0, 1)


# ---------------------------------------------------------------- helpers
def library(tmp_path, folders: dict[str, str]) -> dict[str, dict]:
    """A local source in tmp_path with these folders ({folder name: system id})."""
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    out = {}
    for name, sid in folders.items():
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
        fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, ?, ?)", (src, name, sid)).lastrowid
        out[name] = db.q1("SELECT * FROM folders WHERE id=?", (fid,))
    return out


def player(tmp_path) -> int:
    return db.run("INSERT INTO users(username, password_hash, created_at) VALUES(?, 'x', 1)", (f"scan-{tmp_path.name}",)).lastrowid


def keep_data(uid: int, gid: int) -> None:
    """A save, a save state and a favorite: everything a deleted row would take with it."""
    db.run("INSERT INTO saves(user_id, game_id, file_name, sha1, size, updated_at) VALUES(?, ?, 'a.srm', 'abc', 1, 1)", (uid, gid))
    db.run("INSERT INTO states(user_id, game_id, slot, core, size, created_at) VALUES(?, ?, 1, 'genesis_plus_gx', 1, 1)", (uid, gid))
    db.run("INSERT INTO favorites(user_id, game_id, added_at) VALUES(?, ?, 1)", (uid, gid))


def has_data(gid: int) -> bool:
    return all(db.q1(f"SELECT COUNT(*) n FROM {t} WHERE game_id=?", (gid,))["n"] == 1 for t in ("saves", "states", "favorites"))


def games(folder: dict) -> dict[str, int]:
    return {r["rel_path"]: r["id"] for r in db.q("SELECT id, rel_path FROM games WHERE folder_id=?", (folder["id"],))}


# ---------------------------------------------------------------- a folder that can't be read
def test_unreadable_folder_deletes_nothing(tmp_path):
    """A share that's offline (or a folder renamed) isn't an empty folder: its games and
    their saves stay, and the scan says it couldn't read it."""
    f = library(tmp_path, {"SMS": "sms"})["SMS"]
    (tmp_path / "SMS" / "Wonder Boy Unread (USA).sms").write_bytes(b"w" * 64)
    run = scan_folders([f], 10)
    gid = games(f)["Wonder Boy Unread (USA).sms"]
    keep_data(player(tmp_path), gid)

    (tmp_path / "SMS").rename(tmp_path / "SMS-renamed")
    run = scan_folders([f], 11)
    assert games(f) == {"Wonder Boy Unread (USA).sms": gid} and has_data(gid)
    assert run.errors and "SMS" in run.errors[0]
    with pytest.raises(FolderUnreadable):
        scan_folder(f, 12)
    assert games(f) == {"Wonder Boy Unread (USA).sms": gid}

    # back, but empty: now its games really are gone
    (tmp_path / "SMS-renamed" / "Wonder Boy Unread (USA).sms").unlink()
    (tmp_path / "SMS-renamed").rename(tmp_path / "SMS")
    run = scan_folders([f], 13)
    assert games(f) == {} and not run.errors


def test_unreadable_sub_folder_keeps_its_games(tmp_path, monkeypatch):
    f = library(tmp_path, {"NES": "nes"})["NES"]
    for sub, name in (("A", "Ice Climber Sub (Japan).nes"), ("B", "Balloon Fight Sub (Japan).nes"), ("B/C", "Pinball Sub (Japan).nes")):
        (tmp_path / "NES" / sub).mkdir(parents=True, exist_ok=True)
        (tmp_path / "NES" / sub / name).write_bytes(b"n" * 32)
    scan_folders([f], 20)
    before = games(f)
    assert len(before) == 3
    keep_data(player(tmp_path), before["B/Balloon Fight Sub (Japan).nes"])

    real = LocalSource.listdir

    def listdir(self, rel):
        if rel.endswith("NES/B"):
            raise PermissionError(13, "Permission denied", rel)
        return real(self, rel)
    monkeypatch.setattr(LocalSource, "listdir", listdir)
    (tmp_path / "NES" / "A" / "Ice Climber Sub (Japan).nes").unlink()     # really gone: still removed
    run = scan_folders([f], 21)
    assert games(f) == {k: v for k, v in before.items() if k.startswith("B/")}
    assert has_data(before["B/Balloon Fight Sub (Japan).nes"])
    assert run.errors and "B" in run.errors[0]


# ---------------------------------------------------------------- a game moved to another folder
@pytest.mark.parametrize("old_first", [True, False])
def test_game_moved_to_another_folder_keeps_its_row(tmp_path, old_first):
    """Japanese games moved out of the Master System folder into a new Mark III one keep
    their saves, states and favorites, whichever folder the scan reads first."""
    lib = library(tmp_path, {"Master System": "sms", "Mark III": "mark3"})
    old, new = lib["Master System"], lib["Mark III"]
    name = f"Alex Kidd Moved {old_first} (Japan).sms"
    (tmp_path / "Master System" / name).write_bytes(b"a" * 128)
    (tmp_path / "Master System" / "Stays (USA).sms").write_bytes(b"s" * 128)
    scan_folders([old, new], 30)
    gid = games(old)[name]
    keep_data(player(tmp_path), gid)

    os.rename(tmp_path / "Master System" / name, tmp_path / "Mark III" / name)
    run = scan_folders([old, new] if old_first else [new, old], 31)
    assert games(new) == {name: gid} and name not in games(old)
    assert db.q1("SELECT folder_id, system_id, file_name FROM games WHERE id=?", (gid,)) == \
        {"folder_id": new["id"], "system_id": "mark3", "file_name": name}
    assert has_data(gid) and run.moved == 1
    assert "Stays (USA).sms" in games(old)


def test_game_moved_from_a_folder_not_scanned(tmp_path):
    """Only the new folder is scanned (the library watcher scans folders that changed): the
    old row is taken over once its file is really gone from the old folder."""
    lib = library(tmp_path, {"SNES": "snes", "Super Famicom": "sfc", "SNES copies": "snes", "GBA": "gba"})
    name = "Hoshi no Kirby Moved (Japan).zip"     # (a zip: GBA folders take them too)
    (tmp_path / "SNES" / name).write_bytes(b"k" * 256)
    scan_folders(list(lib.values()), 40)
    gid = games(lib["SNES"])[name]
    keep_data(player(tmp_path), gid)

    # a copy (the file is still in the SNES folder) is a game of its own
    (tmp_path / "SNES copies" / name).write_bytes(b"k" * 256)
    scan_folders([lib["SNES copies"]], 41)
    copy = games(lib["SNES copies"])[name]
    assert copy != gid and games(lib["SNES"]) == {name: gid}

    os.rename(tmp_path / "SNES" / name, tmp_path / "Super Famicom" / name)
    (tmp_path / "GBA" / name).write_bytes(b"k" * 256)        # same name and size, another system: not the same game
    run = scan_folders([lib["GBA"], lib["Super Famicom"]], 42)
    assert games(lib["Super Famicom"]) == {name: gid} and has_data(gid) and run.moved == 1
    assert games(lib["GBA"])[name] not in (gid, copy)
    assert games(lib["SNES copies"]) == {name: copy}
