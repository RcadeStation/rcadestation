"""Update notifications and one-click updates.

The server checks GitHub for a newer release every few hours (admins can turn
this off in Settings > Site: it's the only outside request RcadeStation makes
on its own). Admins see "Update available" with the release notes. "Install
update" asks the updater helper (app/updater.py, a second container from the
same image, see docker-compose.yml) to pull the new image and restart
RcadeStation on it. Without the helper, the app shows the manual command.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.request

from . import db
from .config import DATA_DIR

log = logging.getLogger("rcade.updates")

REPO = os.environ.get("RCADE_UPDATE_REPO", "RcadeStation/rcadestation")
UPDATER_URL = os.environ.get("RCADE_UPDATER_URL", "http://rcadestation-updater:8081")
TOKEN_FILE = DATA_DIR / ".updater-token"
CHECK_EVERY = 6 * 3600


def parse_version(v: str) -> tuple:
    """'v0.2.0-beta.3' -> comparable tuple; a release sorts above its pre-releases."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", (v or "").strip())
    if not m:
        return (0, 0, 0, 0, ())
    major, minor, patch, pre = int(m[1]), int(m[2]), int(m[3]), m[4]
    if not pre:
        return (major, minor, patch, 1, ())
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return (major, minor, patch, 0, parts)


def current_version() -> str:
    from .main import VERSION
    return VERSION


def check(force: bool = False) -> dict | None:
    """Ask GitHub for the newest release; remember it. Returns it (or None)."""
    if not force and db.get_setting("update_check", True) is False:
        return None
    cur = current_version()
    want_pre = parse_version(cur)[3] == 0          # on a beta: betas count too
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases?per_page=15",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "RcadeStation-update-check"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            releases = json.loads(r.read())
    except Exception as e:
        log.info("update check failed: %s", e)
        db.set_setting("update_error", str(e)[:200])
        return None
    best = None
    for rel in releases:
        if rel.get("draft") or (rel.get("prerelease") and not want_pre):
            continue
        if best is None or parse_version(rel["tag_name"]) > parse_version(best["tag_name"]):
            best = rel
    db.set_setting("update_error", "")
    db.set_setting("update_checked_at", int(time.time()))
    if not best:
        return None
    latest = {"version": best["tag_name"].lstrip("v"), "title": best.get("name") or best["tag_name"],
              "notes": (best.get("body") or "")[:8000], "url": best.get("html_url"),
              "published": best.get("published_at")}
    db.set_setting("update_latest", latest)
    return latest


def status() -> dict:
    cur = current_version()
    latest = db.get_setting("update_latest") or None
    available = bool(latest) and parse_version(latest["version"]) > parse_version(cur)
    return {
        "current": cur, "latest": latest, "available": available,
        "dismissed": db.get_setting("update_dismissed", "") == (latest or {}).get("version"),
        "check_enabled": db.get_setting("update_check", True) is not False,
        "checked_at": db.get_setting("update_checked_at"), "error": db.get_setting("update_error", ""),
        "updater": updater_status(),
    }


# ---------------------------------------------------------------- updater helper
def token() -> str:
    """Shared secret with the updater helper (it reads the same data volume)."""
    try:
        t = TOKEN_FILE.read_text().strip()
        if t:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(t)
    try:
        os.chmod(TOKEN_FILE, 0o640)
    except OSError:
        pass
    return t


def _call(path: str, method: str = "GET", timeout: float = 4) -> dict | None:
    req = urllib.request.Request(UPDATER_URL + path, method=method, data=b"" if method == "POST" else None,
                                 headers={"X-Rcade-Token": token()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except Exception:
        return None


def updater_status() -> dict | None:
    """The helper's state, or None if there's no helper."""
    return _call("/status")


def install() -> dict | None:
    return _call("/update", "POST", timeout=10)


def start_background():
    token()        # make sure the helper can read it

    def loop():
        time.sleep(60)
        while True:
            try:
                check()
            except Exception as e:
                log.info("update check error: %s", e)
            time.sleep(CHECK_EVERY)
    threading.Thread(target=loop, daemon=True, name="update-check").start()
