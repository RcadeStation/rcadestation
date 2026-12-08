"""Library scanner: walks the folders the admin mapped to systems.

No naming rules are imposed. A folder is whatever the admin said it is;
files are matched by extension, and disc images are grouped:
  * a .cue owns the .bin/.wav files it references
  * a .m3u owns the discs it lists
  * "Game (Disc 1).chd", "Game (Disc 2).chd" ... become one game with a
    generated playlist
"""
from __future__ import annotations

import json
import logging
import posixpath
import re
import threading
import time
from collections import defaultdict

from . import db
from .names import display_title, region_of, sort_key
from .storage import Entry, get_source
from .systems import ARCADE_BIOS_SETS, BY_ID

log = logging.getLogger("rcade.scan")

# "(Disc 2)", "(CD 2 of 3)", and the dashed "Game - Disc 2" (before any tags)
DISC_RE = re.compile(r"\s*(?:\((?:disc|disk|cd)\s*(\d+)(?:\s*of\s*\d+)?\)"
                     r"|\s-\s(?:disc|disk|cd)\s*(\d+)(?=\s*(?:[(\[.]|$)))", re.I)


def _disc_no(m: re.Match) -> int:
    return int(m.group(1) or m.group(2))


# Sets sold as one box whose discs carry their own titles, so no "(Disc N)".
# (title before the tags) -> (set title, order of the discs). A number order
# uses the trailing volume number; a list names the discs in play order.
LIGHTSPAN = r"16 Tales|Every Child Can Succeed|Head to Toe|Science Is Elementary|Story Lane Theater|Write Away|Math Gallery - Collection"
DISC_SETS = [
    (re.compile(r"^(Arc the Lad Collection) - (.+)$", re.I),
     ["arc the lad", "arc the lad ii", "arc the lad iii", "arc arena - monster tournament", "the making of arc the lad"]),
    (re.compile(rf"^({LIGHTSPAN}) (\d+)$", re.I), None),   # Lightspan multi-disc programs
]


def _disc_slot(name: str):
    """(set key, display stem, play order) of a disc that belongs to a set, else None."""
    stem = _stem(name)
    d = DISC_RE.search(stem)
    disc = _disc_no(d) if d else 0
    bare = DISC_RE.sub("", stem)
    cut = re.search(r"\s*[(\[]", bare)
    title, tags = (bare[:cut.start()], bare[cut.start():]) if cut else (bare, "")
    for rx, order in DISC_SETS:
        m = rx.match(title.strip())
        if not m:
            continue
        part = m.group(2)
        if order is None:
            idx = int(part)
        elif part.lower() in order:
            idx = order.index(part.lower())
        else:
            idx = len(order)
        return m.group(1).lower(), m.group(1) + tags, (idx, disc)
    if d:
        # everything before the disc number: later tags often differ per disc
        return stem[:d.start()].strip().lower(), bare, (0, disc)
    return None
CUE_FILE_RE = re.compile(r'^\s*FILE\s+"?(.+?)"?\s+(?:BINARY|MOTOROLA|WAVE|MP3|AIFF)\s*$', re.I | re.M)


class ScanState:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.phase = "idle"
        self.folder = ""
        self.found = 0
        self.added = 0
        self.removed = 0
        self.started_at = 0
        self.finished_at = 0
        self.error = ""
        self.hidden_dups = 0

    def snapshot(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "lock"}


STATE = ScanState()


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


def group_files(src, files: list[Entry], exts: set[str], disc: bool, system_id: str) -> list[dict]:
    """Turn a flat file list into game records."""
    by_path = {f.path: f for f in files}
    owned: set[str] = set()
    games: list[dict] = []

    def add(main: Entry, extra: list[str], title_stem: str | None = None):
        size = main.size + sum(by_path[p].size for p in extra if p in by_path)
        games.append({"main": main, "extra": extra, "size": size, "stem": title_stem or _stem(main.name)})

    if disc:
        # m3u first: it owns everything it lists (and their cue bins)
        for f in files:
            if _ext(f.name) == "m3u":
                try:
                    lines = [l.strip() for l in src.read_text(f.path).splitlines()]
                except OSError:
                    continue
                d = posixpath.dirname(f.path)
                parts = []
                for l in lines:
                    if not l or l.startswith("#"):
                        continue
                    p = posixpath.normpath(posixpath.join(d, l.replace("\\", "/")))
                    if p in by_path:
                        parts.append(p)
                if not parts:
                    continue
                owned.add(f.path)
                owned.update(parts)
                # cue sheets inside the m3u own their bins too
                for p in list(parts):
                    if _ext(p) == "cue":
                        parts.extend(_cue_tracks(src, by_path[p], by_path))
                owned.update(parts)
                add(f, parts)
        # cue sheets
        for f in files:
            if _ext(f.name) == "cue" and f.path not in owned:
                tracks = _cue_tracks(src, f, by_path)
                owned.add(f.path)
                owned.update(tracks)
                games.append({"main": f, "extra": tracks, "size": f.size + sum(by_path[t].size for t in tracks),
                              "stem": _stem(f.name)})
        # ccd owns img/sub
        for f in files:
            if _ext(f.name) == "ccd" and f.path not in owned:
                base = _stem(f.path)
                extra = [p for p in (base + ".img", base + ".sub") if p in by_path]
                owned.add(f.path)
                owned.update(extra)
                add(f, extra)

    skip = {"m3u", "bin", "img", "sub", "wav", "cue", "ccd"} if disc else set()
    singles = [f for f in files if f.path not in owned and _ext(f.name) in exts and _ext(f.name) not in skip]

    if disc:
        # Collapse "(Disc N)" siblings (and the boxed sets above) into one multi-disc game
        sets: dict[tuple, list[tuple]] = defaultdict(list)
        rest = []
        for g in games:
            slot = _disc_slot(g["main"].name) if _ext(g["main"].name) != "m3u" else None
            if slot:
                sets[(posixpath.dirname(g["main"].path), slot[0])].append((slot[2], g["main"], g["extra"], slot[1]))
            else:
                rest.append(g)
        for f in singles:
            slot = _disc_slot(f.name)
            if slot:
                sets[(posixpath.dirname(f.path), slot[0])].append((slot[2], f, [], slot[1]))
            else:
                rest.append({"main": f, "extra": [], "size": f.size, "stem": _stem(f.name)})
        games = rest
        for _key, discs in sets.items():
            discs.sort(key=lambda x: x[0])
            first = discs[0][1]
            if len(discs) == 1:  # a lone "(Disc 2)" is just a game
                games.append({"main": first, "extra": discs[0][2], "stem": _stem(first.name),
                              "size": sum(by_path[p].size for p in [first.path] + discs[0][2] if p in by_path)})
                continue
            extra = []
            for i, (_n, e, ex, _s) in enumerate(discs):
                if i:
                    extra.append(e.path)
                extra.extend(ex)
            g = {"main": first, "extra": extra, "stem": discs[0][3], "multi": [e.path for _, e, _, _ in discs],
                 "size": sum(by_path[p].size for p in [first.path] + extra if p in by_path)}
            games.append(g)
    else:
        games = [{"main": f, "extra": [], "size": f.size, "stem": _stem(f.name)} for f in singles]

    out = []
    for g in games:
        stem = g["stem"]
        if "[bios]" in stem.lower():
            continue
        if system_id == "arcade" and stem.lower() in ARCADE_BIOS_SETS:
            continue
        out.append(g)
    return out


def _cue_tracks(src, cue: Entry, by_path: dict) -> list[str]:
    try:
        text = src.read_text(cue.path, 256 * 1024)
    except OSError:
        return []
    d = posixpath.dirname(cue.path)
    out = []
    for m in CUE_FILE_RE.finditer(text):
        p = posixpath.normpath(posixpath.join(d, m.group(1).replace("\\", "/")))
        if p in by_path:
            out.append(p)
        else:  # case-insensitive fallback
            low = p.lower()
            for k in by_path:
                if k.lower() == low:
                    out.append(k)
                    break
    return out


def scan_folder(folder: dict, scan_id: int) -> tuple[int, int]:
    system = BY_ID.get(folder["system_id"])
    if not system:
        return 0, 0
    src_row = db.q1("SELECT * FROM sources WHERE id=?", (folder["source_id"],))
    src = get_source(src_row)
    root = folder["path"]
    exts = set(system.exts)
    files = []
    for e in src.walk(root):
        rel = posixpath.relpath(e.path, root) if root else e.path
        files.append(Entry(e.name, rel, False, e.size, e.mtime))
    games = group_files(_Rel(src, root), files, exts, system.disc, system.id)

    existing = {r["rel_path"]: r for r in db.q("SELECT id, rel_path, size, title FROM games WHERE folder_id=?", (folder["id"],))}
    added = 0
    with db.tx() as c:
        for g in games:
            main: Entry = g["main"]
            stem = g["stem"]
            row = existing.get(main.path)
            extra = json.dumps({"files": g["extra"], "multi": g.get("multi")})
            if row:
                c.execute("UPDATE games SET extra_files=?, size=?, mtime=?, seen_scan=? WHERE id=?",
                          (extra, g["size"], main.mtime, scan_id, row["id"]))
                # a disc that just became a set: it takes the set's title (unless
                # someone renamed it), and gets matched again under that name
                title = display_title(stem)
                if g.get("multi") and row["title"] != title and row["title"] == display_title(_stem(main.name)):
                    c.execute("UPDATE games SET title=?, sort_title=?, matched_name=NULL, scraped_at=NULL WHERE id=?",
                              (title, sort_key(title), row["id"]))
            else:
                title = display_title(stem)
                c.execute(
                    "INSERT INTO games(folder_id, system_id, rel_path, extra_files, file_name, size, mtime, title,"
                    " sort_title, region, seen_scan, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (folder["id"], system.id, main.path, extra, main.name, g["size"], main.mtime, title,
                     sort_key(title), region_of(stem), scan_id, int(time.time())))
                added += 1
        cur = c.execute("DELETE FROM games WHERE folder_id=? AND seen_scan<>?", (folder["id"], scan_id))
        removed = cur.rowcount
    return added, removed


class _Rel:
    """View of a source rooted at a sub-folder."""
    def __init__(self, src, root):
        self.src, self.root = src, root

    def read_text(self, rel, limit=1 << 20):
        return self.src.read_text(posixpath.join(self.root, rel) if self.root else rel, limit)


def run_scan(folder_ids: list[int] | None = None, scrape: bool = True) -> bool:
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True
    t = threading.Thread(target=_scan_thread, args=(folder_ids, scrape), daemon=True, name="scan")
    t.start()
    return True


def _scan_thread(folder_ids, scrape):
    s = STATE
    s.phase, s.found, s.added, s.removed, s.error = "scanning", 0, 0, 0, ""
    s.started_at, s.finished_at = int(time.time()), 0
    try:
        scan_id = int(time.time() * 1000)
        folders = db.q("SELECT * FROM folders" + (f" WHERE id IN ({','.join('?' * len(folder_ids))})" if folder_ids else ""),
                       tuple(folder_ids or ()))
        for f in folders:
            s.folder = f["path"] or "/"
            try:
                a, r = scan_folder(f, scan_id)
                s.added += a
                s.removed += r
            except Exception as e:  # keep going with other folders
                log.exception("scan failed for %s", f["path"])
                s.error = f"{f['path']}: {e}"
        s.found = db.q1("SELECT COUNT(*) n FROM games")["n"]
        s.hidden_dups = dedupe()
        if scrape:
            from . import scraper
            s.phase = "scraping"
            scraper.scrape_missing(progress=s)
    except Exception as e:
        log.exception("scan failed")
        s.error = str(e)
    finally:
        s.phase, s.folder = "idle", ""
        s.finished_at = int(time.time())
        s.running = False


def run_scrape_only() -> bool:
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True

    def work():
        from . import scraper
        STATE.phase, STATE.error = "scraping", ""
        STATE.started_at, STATE.finished_at = int(time.time()), 0
        try:
            scraper.scrape_missing(progress=STATE)
        except Exception as e:
            log.exception("scrape failed")
            STATE.error = str(e)
        finally:
            STATE.found = db.q1("SELECT COUNT(*) n FROM games")["n"]
            STATE.phase, STATE.folder = "idle", ""
            STATE.finished_at = int(time.time())
            STATE.running = False

    threading.Thread(target=work, daemon=True, name="scrape").start()
    return True


# ---- duplicates (1G1R) ------------------------------------------------------
NO_DEDUPE = {"arcade"}   # arcade "duplicates" are parent/clone sets; clones may need their parent


def dedupe(system_ids: list[str] | None = None) -> int:
    """Mark every non-preferred version of a game as a duplicate. Returns how many are hidden."""
    from .names import norm, variant_rank
    where = "" if not system_ids else f" WHERE system_id IN ({','.join('?' * len(system_ids))})"
    rows = db.q(f"SELECT id, system_id, file_name FROM games{where}", tuple(system_ids or ()))
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["system_id"] in NO_DEDUPE:
            continue
        stem = DISC_RE.sub("", _stem(r["file_name"]))
        key = norm(stem)
        if key:
            groups.setdefault((r["system_id"], key), []).append({**r, "stem": stem})
    updates = []
    hidden = 0
    for members in groups.values():
        members.sort(key=lambda m: variant_rank(m["stem"]))
        keep = members[0]["id"]
        updates.append((None, keep))
        for m in members[1:]:
            updates.append((keep, m["id"]))
            hidden += 1
    with db.tx() as c:
        if system_ids:
            c.execute(f"UPDATE games SET dup_of=NULL{where}", tuple(system_ids))
        else:
            c.execute("UPDATE games SET dup_of=NULL")
        c.executemany("UPDATE games SET dup_of=? WHERE id=?", updates)
    return hidden


def run_metadata_refresh() -> bool:
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True

    def work():
        from . import scraper
        STATE.phase, STATE.error = "scraping", ""
        STATE.started_at, STATE.finished_at = int(time.time()), 0
        try:
            STATE.added = scraper.refresh_metadata(progress=STATE)
        except Exception as e:
            log.exception("metadata refresh failed")
            STATE.error = str(e)
        finally:
            STATE.phase, STATE.folder = "idle", ""
            STATE.finished_at = int(time.time())
            STATE.running = False

    threading.Thread(target=work, daemon=True, name="meta").start()
    return True


def run_art_fix() -> bool:
    """Background: retry artwork for every game that has no cover."""
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True

    def work():
        from . import scraper
        STATE.phase, STATE.error = "scraping", ""
        STATE.started_at, STATE.finished_at = int(time.time()), 0
        before = db.q1("SELECT COUNT(*) n FROM games WHERE cover IS NULL")["n"]
        try:
            scraper.scrape_missing_art(progress=STATE)
        except Exception as e:
            log.exception("art fix failed")
            STATE.error = str(e)
        finally:
            after = db.q1("SELECT COUNT(*) n FROM games WHERE cover IS NULL")["n"]
            STATE.added = before - after   # covers found
            STATE.found = db.q1("SELECT COUNT(*) n FROM games")["n"]
            STATE.phase, STATE.folder = "idle", ""
            STATE.finished_at = int(time.time())
            STATE.running = False

    threading.Thread(target=work, daemon=True, name="artfix").start()
    return True
