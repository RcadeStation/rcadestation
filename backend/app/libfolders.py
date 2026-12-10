"""Where a contributed game is saved.

A system normally has a library folder mapped in setup. With every system
listed (setting "show_all_systems"), people can add games to systems that
have no folder yet: the first upload makes one, named after the system,
beside the other system folders (the parent most of them share), so the
library stays tidy. With no writable place at all it goes to an "Uploads"
source inside the data folder.
"""
from __future__ import annotations

import logging
import posixpath
import re
import threading
from collections import Counter

from . import db
from .config import DATA_DIR
from .storage import get_source

log = logging.getLogger("rcade.libfolders")
_lock = threading.Lock()


def folder_name(s) -> str:
    """'Sega Genesis / Mega Drive' -> 'Sega Genesis - Mega Drive' (safe on SMB and every OS)."""
    n = re.sub(r'\s*[/\\:*?"<>|]+\s*', " - ", s.name).strip(" .-")
    return n or s.id


def _existing(sid: str) -> dict | None:
    return db.q1("SELECT f.*, (SELECT COUNT(*) FROM games g WHERE g.folder_id=f.id) n FROM folders f"
                 " WHERE f.system_id=? ORDER BY n DESC LIMIT 1", (sid,))


def _candidates() -> list[tuple[int, str]]:
    """(source id, parent path) places to put a new system folder, best first:
    where most system folders already live, then other sources' roots."""
    rows = db.q("SELECT source_id, path FROM folders")
    seen = Counter((r["source_id"], posixpath.dirname(r["path"].strip("/"))) for r in rows)
    out = [k for k, _n in seen.most_common()]
    for r in db.q("SELECT id FROM sources ORDER BY id"):
        if not any(sid == r["id"] for sid, _p in out):
            out.append((r["id"], ""))
    return out


def _uploads_source() -> int:
    root = DATA_DIR / "library"
    r = db.q1("SELECT id FROM sources WHERE kind='local' AND path=?", (str(root),))
    if r:
        return r["id"]
    root.mkdir(parents=True, exist_ok=True)
    return db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'Uploads', ?)", (str(root),)).lastrowid


def library_folder(s) -> dict:
    """The folder to save a new game for system `s` in, made if there isn't one."""
    f = _existing(s.id)
    if f:
        return f
    with _lock:
        f = _existing(s.id)
        if f:
            return f
        name = folder_name(s)
        places = _candidates() + [(None, "")]
        for source_id, parent in places:
            if source_id is None:
                source_id = _uploads_source()
            row = db.q1("SELECT * FROM sources WHERE id=?", (source_id,))
            rel = posixpath.join(parent, name) if parent else name
            if db.q1("SELECT 1 FROM folders WHERE source_id=? AND path=?", (source_id, rel)):
                continue        # that name already belongs to another system
            try:
                src = get_source(row)
                if not src.writable(rel):
                    continue
                src.makedirs(rel)
            except Exception as e:
                log.info("can't make %s in source %s: %s", rel, source_id, e)
                continue
            db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?,?,?)", (source_id, rel, s.id))
            enabled = set(db.get_setting("enabled_systems", []) or [])
            if s.id not in enabled:
                db.set_setting("enabled_systems", sorted(enabled | {s.id}))
            log.info("new library folder for %s: source %s, %s", s.id, source_id, rel)
            return _existing(s.id)
    raise RuntimeError(f"no writable place for a {s.name} folder")
