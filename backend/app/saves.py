"""In-game saves (battery RAM, PSP memory-stick packs) with history.

The current save of a game lives in users/<uid>/<gid>/save.srm, as before.
Every distinct copy that reaches the server is also kept in
users/<uid>/<gid>/history/<sha1>.bin (one file per content, shared by the
version rows that point at it), and thinned out over time (see _prune).

Conflicts: a player sends the sha1 of the save it started from (its base).
If the server's current save no longer matches that base, another device
wrote in the meantime. The newest write still becomes current (that device
is playing right now and would keep sending it), but the copy it replaced
is pinned in the history and the game page offers it back.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

from . import db
from .config import USER_DIR

MAX_SIZE = 64 * 1024 * 1024

# how many versions survive pruning: the newest few, then one per hour,
# one per day and one per week as they get older
KEEP_NEWEST = 8
HOURLY_FOR = 48 * 3600
DAILY_FOR = 30 * 86400
WEEKLY_FOR = 26 * 7 * 86400

# another device saved this recently: probably still playing there
ACTIVE_WINDOW = 3 * 60


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS save_versions (id INTEGER PRIMARY KEY,"
              " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
              " game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,"
              " sha1 TEXT NOT NULL, size INTEGER NOT NULL, file_name TEXT NOT NULL, created_at INTEGER NOT NULL,"
              " device_id TEXT, device TEXT,"
              " reason TEXT NOT NULL DEFAULT 'play',"   # play | restored | conflict | blank
              " pinned INTEGER NOT NULL DEFAULT 0,"      # kept through pruning (a conflict's other copy)
              " conflict_with INTEGER)")                 # reason=conflict: the version this write replaced
    c.execute("CREATE INDEX IF NOT EXISTS save_versions_ug ON save_versions(user_id, game_id, created_at)")


def _dir(uid: int, gid: int) -> Path:
    d = USER_DIR / str(uid) / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def current_path(uid: int, gid: int) -> Path:
    return _dir(uid, gid) / "save.srm"


def _blob(uid: int, gid: int, sha: str) -> Path:
    d = _dir(uid, gid) / "history"
    d.mkdir(exist_ok=True)
    return d / f"{sha}.bin"


def _write(p: Path, data: bytes) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


def _uniform(data: bytes) -> bool:
    """All one byte value: what a core writes before the game ever saved."""
    return not data.strip(data[:1])


def current(uid: int, gid: int) -> dict | None:
    return db.q1("SELECT * FROM saves WHERE user_id=? AND game_id=?", (uid, gid))


def _seed(uid: int, gid: int) -> None:
    """A save from before history existed becomes its first version."""
    row = current(uid, gid)
    if not row or db.q1("SELECT 1 FROM save_versions WHERE user_id=? AND game_id=? LIMIT 1", (uid, gid)):
        return
    p = current_path(uid, gid)
    if not p.exists():
        return
    data = p.read_bytes()
    sha = hashlib.sha1(data).hexdigest()
    b = _blob(uid, gid, sha)
    if not b.exists():
        _write(b, data)
    db.run("INSERT INTO save_versions(user_id, game_id, sha1, size, file_name, created_at, device, reason)"
           " VALUES(?,?,?,?,?,?,?,?)", (uid, gid, sha, len(data), row["file_name"], row["updated_at"], None, "play"))


def _newest(uid: int, gid: int) -> dict | None:
    return db.q1("SELECT * FROM save_versions WHERE user_id=? AND game_id=? ORDER BY created_at DESC, id DESC LIMIT 1",
                 (uid, gid))


def _set_current(uid: int, gid: int, data: bytes, sha: str, name: str, now: int) -> None:
    _write(current_path(uid, gid), data)
    db.run("INSERT INTO saves(user_id, game_id, file_name, size, sha1, updated_at) VALUES(?,?,?,?,?,?)"
           " ON CONFLICT(user_id, game_id) DO UPDATE SET file_name=excluded.file_name, size=excluded.size,"
           " sha1=excluded.sha1, updated_at=excluded.updated_at", (uid, gid, name, len(data), sha, now))


def _add_version(uid: int, gid: int, data: bytes, sha: str, name: str, now: int, device_id: str | None,
                 device: str | None, reason: str, conflict_with: int | None = None) -> int:
    b = _blob(uid, gid, sha)
    if not b.exists():
        _write(b, data)
    cur = db.run("INSERT INTO save_versions(user_id, game_id, sha1, size, file_name, created_at, device_id, device,"
                 " reason, conflict_with) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (uid, gid, sha, len(data), name, now, device_id, device, reason, conflict_with))
    return cur.lastrowid


def put(uid: int, gid: int, data: bytes, name: str, base: str | None, device_id: str | None, device: str | None) -> dict:
    """Store a save sent by a player. Returns what the player should know."""
    sha = hashlib.sha1(data).hexdigest()
    now = int(time.time())
    with db.tx():
        _seed(uid, gid)
        row = current(uid, gid)
        if row and row["sha1"] == sha:
            return {"ok": True, "sha1": sha}
        # a blank save never replaces real progress: that's a core that started
        # without the save loaded, not a player who wiped it
        if row and _uniform(data) and current_path(uid, gid).exists() \
                and not _uniform(current_path(uid, gid).read_bytes()):
            return {"ok": True, "sha1": row["sha1"], "ignored": "blank"}
        conflict = None
        replaced = _newest(uid, gid)
        if row and base and base != row["sha1"] and replaced and replaced["sha1"] == row["sha1"]:
            # someone else wrote since this player loaded: keep their copy for good
            db.run("UPDATE save_versions SET pinned=1 WHERE id=?", (replaced["id"],))
            conflict = {"device": replaced["device"] or "another device", "at": replaced["created_at"]}
        _set_current(uid, gid, data, sha, name, now)
        _add_version(uid, gid, data, sha, name, now, device_id, device,
                     "conflict" if conflict else "play", replaced["id"] if conflict else None)
        _prune(uid, gid, now)
    out = {"ok": True, "sha1": sha}
    if conflict:
        out["conflict"] = conflict
    return out


def head(uid: int, gid: int, device_id: str | None = None) -> dict | None:
    """The current save in brief, and whether another device is playing."""
    row = current(uid, gid)
    if not row:
        return None
    v = _newest(uid, gid)
    out = {"sha1": row["sha1"], "updated_at": row["updated_at"], "device": v and v["device"]}
    if v and device_id and v["device_id"] and v["device_id"] != device_id and time.time() - v["created_at"] < ACTIVE_WINDOW:
        out["active_elsewhere"] = v["device"] or "another device"
    return out


def history(uid: int, gid: int) -> dict:
    with db.tx():
        _seed(uid, gid)
    row = current(uid, gid)
    rows = db.q("SELECT id, sha1, size, file_name, created_at, device, reason, pinned, conflict_with FROM save_versions"
                " WHERE user_id=? AND game_id=? ORDER BY created_at DESC, id DESC", (uid, gid))
    cur_id = next((r["id"] for r in rows if row and r["sha1"] == row["sha1"]), None)
    for r in rows:
        r["current"] = r["id"] == cur_id
    # an open conflict: the current save replaced a copy from another device
    conflict = None
    newest = rows[0] if rows else None
    if newest and newest["reason"] == "conflict" and newest["conflict_with"]:
        other = next((r for r in rows if r["id"] == newest["conflict_with"]), None)
        if other and other["sha1"] != newest["sha1"]:
            conflict = {"current": newest["id"], "other": other["id"]}
    return {"current": row and row["sha1"], "versions": rows, "conflict": conflict}


def version(uid: int, gid: int, vid: int) -> tuple[dict, Path] | None:
    v = db.q1("SELECT * FROM save_versions WHERE id=? AND user_id=? AND game_id=?", (vid, uid, gid))
    if not v:
        return None
    p = _blob(uid, gid, v["sha1"])
    return (v, p) if p.exists() else None


def restore(uid: int, gid: int, vid: int, device_id: str | None, device: str | None) -> dict | None:
    found = version(uid, gid, vid)
    if not found:
        return None
    v, p = found
    data = p.read_bytes()
    now = int(time.time())
    with db.tx():
        _seed(uid, gid)
        row = current(uid, gid)
        if not row or row["sha1"] != v["sha1"]:
            # the save being replaced stays in the history: restoring is undoable
            _set_current(uid, gid, data, v["sha1"], v["file_name"], now)
            _add_version(uid, gid, data, v["sha1"], v["file_name"], now, device_id, device, "restored")
        resolve(uid, gid)
        _prune(uid, gid, now)
    return history(uid, gid)


def resolve(uid: int, gid: int) -> None:
    """The player chose: the conflict's other copy goes back to normal pruning."""
    db.run("UPDATE save_versions SET pinned=0, conflict_with=NULL WHERE user_id=? AND game_id=?"
           " AND (pinned=1 OR conflict_with IS NOT NULL)", (uid, gid))


def _prune(uid: int, gid: int, now: int) -> None:
    rows = db.q("SELECT id, sha1, created_at, pinned FROM save_versions WHERE user_id=? AND game_id=?"
                " ORDER BY created_at DESC, id DESC", (uid, gid))
    row = current(uid, gid)
    cur_id = next((r["id"] for r in rows if row and r["sha1"] == row["sha1"]), None)
    keep, buckets = set(), set()
    for i, r in enumerate(rows):
        age = now - r["created_at"]
        if i < KEEP_NEWEST or r["pinned"] or r["id"] == cur_id:
            keep.add(r["id"])
            continue
        if age < HOURLY_FOR:
            b = ("h", r["created_at"] // 3600)
        elif age < DAILY_FOR:
            b = ("d", r["created_at"] // 86400)
        elif age < WEEKLY_FOR:
            b = ("w", r["created_at"] // (7 * 86400))
        else:
            continue
        if b not in buckets:   # newest first: the first of each bucket is its newest
            buckets.add(b)
            keep.add(r["id"])
    drop = [r for r in rows if r["id"] not in keep]
    if not drop:
        return
    db.run(f"DELETE FROM save_versions WHERE id IN ({','.join('?' * len(drop))})", tuple(r["id"] for r in drop))
    kept = {r["sha1"] for r in rows if r["id"] in keep}
    for sha in {r["sha1"] for r in drop} - kept:
        _blob(uid, gid, sha).unlink(missing_ok=True)
