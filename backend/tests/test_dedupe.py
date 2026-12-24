"""Duplicate check: folder games (every one boots PS3_GAME/USRDIR/EBOOT.BIN) are told apart by title."""
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from app import db, scanner  # noqa: E402


def add(gid, file_name, title, extra=""):
    db.run("INSERT INTO games (id, folder_id, system_id, rel_path, file_name, size, mtime, title, sort_title, extra_files)"
           " VALUES (?, 1, 'ps3', ?, ?, 1, 0, ?, ?, ?)", (gid, f"{gid}/{file_name}", file_name, title, title, extra))


def test_folder_games_are_not_duplicates_of_each_other():
    db.conn().execute("PRAGMA foreign_keys=OFF")
    db.run("DELETE FROM games WHERE system_id='ps3'")
    tree = '{"tree": "x"}'
    add(9001, "EBOOT.BIN", "Tales of Xillia 2", tree)
    add(9002, "EBOOT.BIN", "Persona 5", tree)
    add(9003, "EBOOT.BIN", "Tales of Xillia", tree)
    add(9004, "Tales of Xillia.pkg", "Tales of Xillia")
    scanner.dedupe(["ps3"])
    dup = {r["id"]: r["dup_of"] for r in db.q("SELECT id, dup_of FROM games WHERE system_id='ps3'")}
    assert dup[9001] is None and dup[9002] is None
    # the folder copy and the package are one game: one of them stays
    assert (dup[9003] is None) != (dup[9004] is None)
