"""New games show up on their own: the library folders are watched, as Plex and
Jellyfin do.

Network shares (SMB) don't report changes, so every few minutes each folder's
file list is read (names, sizes and dates only: nothing is opened) and
compared with the last look. A folder that changed is scanned again on its own,
which adds new games (with their artwork), updates changed ones and drops
removed ones.

A folder that can't be read completely is left alone, and so is one that
suddenly reads as empty while it has games: a share that's offline must never
look like a folder whose games were all deleted.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time

from . import db

log = logging.getLogger("rcade.watch")

DEFAULTS = {"enabled": True, "minutes": 5}
CHOICES = (1, 5, 15, 60)
_started = False


def settings() -> dict:
    s = {**DEFAULTS, **(db.get_setting("library_watch", {}) or {})}
    s["enabled"] = bool(s["enabled"])
    s["minutes"] = int(s["minutes"]) if int(s.get("minutes") or 0) in CHOICES else DEFAULTS["minutes"]
    return s


def clean(v: dict) -> dict:
    old = settings()
    m = int(v.get("minutes", old["minutes"]) or 0)
    return {"enabled": bool(v.get("enabled", old["enabled"])), "minutes": m if m in CHOICES else old["minutes"]}


def fingerprint(src, root: str) -> tuple[str, int]:
    """One hash of every file below root (path, size, date) and how many there are.
    Raises if any directory can't be listed."""
    h, n, stack = hashlib.sha1(), 0, [root]
    while stack:
        d = stack.pop()
        for e in sorted(src.listdir(d), key=lambda e: e.name):
            if e.name.startswith("."):
                continue
            if e.is_dir:
                stack.append(e.path)
            else:
                h.update(f"{e.path}\0{e.size}\0{e.mtime}\n".encode("utf-8", "surrogateescape"))
                n += 1
    return h.hexdigest(), n


def check() -> list[int]:
    """Look at every folder once; scan the ones that changed. Returns their ids."""
    from . import scanner
    from .storage import get_source
    if scanner.STATE.running:
        return []
    seen = db.get_setting("watch_fp", {}) or {}
    changed, new_fp = [], {}
    sources = {}
    for f in db.q("SELECT * FROM folders"):
        try:
            src = sources.get(f["source_id"])
            if src is None:
                src = sources[f["source_id"]] = get_source(db.q1("SELECT * FROM sources WHERE id=?", (f["source_id"],)))
            fp, n = fingerprint(src, f["path"])
        except Exception as e:      # offline share, permissions, a folder that went away
            log.info("can't look at %s right now: %s", f["path"] or "/", e)
            continue
        if n == 0 and db.q1("SELECT 1 FROM games WHERE folder_id=? LIMIT 1", (f["id"],)):
            log.info("%s reads as empty but has games: left alone", f["path"] or "/")
            continue
        key = str(f["id"])
        if seen.get(key) != fp:
            changed.append(f["id"])
            new_fp[key] = fp
    if changed and scanner.run_scan(changed, scrape=True):
        log.info("library changed in %d folder(s): scanning them", len(changed))
        db.set_setting("watch_fp", {**seen, **new_fp})
        return changed
    return []


def _loop() -> None:
    time.sleep(90)                  # let the server settle after a start
    while True:
        s = settings()
        if s["enabled"]:
            try:
                check()
            except Exception:
                log.exception("library watch failed")
        time.sleep(s["minutes"] * 60)


def start_background() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="library-watch").start()
