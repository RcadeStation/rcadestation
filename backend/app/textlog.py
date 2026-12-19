"""Translation reports: what the player saw when its text wasn't translated, or a player said
the English was wrong. Each report is the game's picture (as the core drew it) and the
reader's state: every line read with its score, what was asked for and what came back.

The player sends one on its own when Japanese stays on screen and nothing turns it into
English (a line read too unsurely, letters nobody taught, a translation that failed), and
when a player presses "Report a translation problem". They're kept in DATA_DIR/textlog,
one folder a day (report .json and its .png), for fixing the reader: never shown to other
players. The oldest go when there are more than KEEP, or they're older than DAYS.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import db
from .auth import require_admin, require_user
from .config import DATA_DIR

log = logging.getLogger("rcade.textlog")
router = APIRouter(prefix="/api")

ROOT = DATA_DIR / "textlog"
KEEP = 3000                 # reports kept, all days together
DAYS = 30
MAX_PNG = 600_000
MAX_DETAIL = 96_000
AUTO_EVERY = 20             # seconds between a player's automatic reports
USER_EVERY = 5
PER_DAY = 300               # reports a player can send in a day

_lock = threading.Lock()
_last: dict[tuple[int, str], float] = {}
_today: dict[int, tuple[str, int]] = {}
_written = 0


class ReportIn(BaseModel):
    kind: str = "auto"      # auto: the player saw text it couldn't translate; user: a player pressed Report
    reason: str = ""        # why (auto): unread, untaught, waiting, failed
    note: str = ""          # what the player wrote (user)
    png: str = ""           # base64 of the game's picture
    seen: str = ""          # (user) base64 of what the player saw: the picture with the English as drawn
    detail: dict = {}       # the reader's state


@router.post("/games/{gid}/text-report")
def post_report(gid: int, body: ReportIn, user: dict = Depends(require_user)):
    kind = "nightly" if user.get("boottest") else "user" if body.kind == "user" else "auto"
    g = db.q1("SELECT id, title, system_id FROM games WHERE id=?", (gid,))
    if not g:
        raise HTTPException(404, "No such game")
    def picture(b64: str) -> bytes:
        if not b64:
            return b""
        try:
            out = base64.b64decode(b64, validate=True)
        except ValueError:
            raise HTTPException(400, "Bad picture")
        if len(out) > MAX_PNG or not out.startswith(b"\x89PNG"):
            raise HTTPException(400, "Not a screenshot")
        return out
    png, seen = picture(body.png), picture(body.seen)
    detail = json.dumps(body.detail, ensure_ascii=False)
    if len(detail) > MAX_DETAIL:
        raise HTTPException(400, "Too much detail")
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    with _lock:
        if now - _last.get((user["id"], kind), 0) < (USER_EVERY if kind != "auto" else AUTO_EVERY):
            return {"ok": False, "reason": "too soon"}
        d, n = _today.get(user["id"], ("", 0))
        n = n + 1 if d == day else 1
        if n > PER_DAY:
            return {"ok": False, "reason": "enough today"}
        _today[user["id"]] = (day, n)
        _last[(user["id"], kind)] = now
    folder = ROOT / day
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%H%M%S', time.gmtime(now))}-{gid}-{kind}-{int(now * 1000) % 1000:03d}"
    rec = {"at": round(now), "game": gid, "title": g["title"], "system": g["system_id"], "user": user["id"],
           "kind": kind, "reason": re.sub(r"[^\w -]", "", body.reason)[:40], "note": body.note[:500],
           "png": f"{stem}.png" if png else "", "seen": f"{stem}-seen.png" if seen else "", "detail": body.detail}
    (folder / f"{stem}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    if png:
        (folder / f"{stem}.png").write_bytes(png)
    if seen:
        (folder / f"{stem}-seen.png").write_bytes(seen)
    log.info("translation report %s %s: %s %s", kind, rec["reason"] or "-", gid, g["title"])
    _prune()
    return {"ok": True}


def _prune():
    global _written
    _written += 1
    if _written % 25 != 1:
        return
    try:
        days = sorted(p for p in ROOT.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name))
        cutoff = time.strftime("%Y-%m-%d", time.gmtime(time.time() - DAYS * 86400))
        for p in days:
            if p.name < cutoff:
                shutil.rmtree(p, ignore_errors=True)
        reports = sorted(ROOT.glob("*/*.json"))
        for f in reports[:-KEEP] if len(reports) > KEEP else []:
            f.unlink(missing_ok=True)
            f.with_suffix(".png").unlink(missing_ok=True)
            f.with_name(f.stem + "-seen.png").unlink(missing_ok=True)
    except OSError:
        log.exception("pruning translation reports")


@router.get("/admin/text-reports")
def list_reports(days: int = 3, _: dict = Depends(require_admin)):
    """The latest reports, newest first (no pictures: those are beside them on disk)."""
    out = []
    if ROOT.exists():
        for folder in sorted((p for p in ROOT.iterdir() if p.is_dir()), reverse=True)[:max(1, min(days, DAYS))]:
            for f in sorted(folder.glob("*.json"), reverse=True):
                try:
                    r = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
                r.pop("detail", None)
                out.append({**r, "file": f"{folder.name}/{f.name}"})
    return {"reports": out[:500]}

