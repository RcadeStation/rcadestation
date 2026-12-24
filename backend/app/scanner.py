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

from . import db, trees
from .names import display_title, game_title, region_of, sort_key, with_region
from . import romregion
from .storage import Entry, get_source
from .systems import ARCADE_BIOS_SETS, BY_ID, family

log = logging.getLogger("rcade.scan")

# "(Disc 2)", "(CD 2 of 3)", and the dashed "Game - Disc 2" (before any tags);
# also lettered and Roman-numeral discs, "(Disc B)", "(Disc II)" (PC-FX sets)
_DISC_ID = r"(\d+|[A-D]|IV|I{1,3})"
DISC_RE = re.compile(rf"\s*(?:\((?:disc|disk|cd)\s*{_DISC_ID}(?:\s*of\s*\d+)?\)"
                     rf"|\s-\s(?:disc|disk|cd)\s*{_DISC_ID}(?=\s*(?:[(\[.]|$)))", re.I)
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4}


def _disc_no(m: re.Match) -> int:
    d = (m.group(1) or m.group(2)).upper()
    return int(d) if d.isdigit() else _ROMAN.get(d) or ord(d) - ord("A") + 1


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


def _same_game(path: str) -> str:
    """A game file's path without its extension, for finding it again in another form."""
    d, name = posixpath.split(path)
    return posixpath.join(d, _stem(name)).lower()


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


def group_files(src, files: list[Entry], exts: set[str], disc: bool, system_id: str) -> list[dict]:
    """Turn a flat file list into game records."""
    by_path = {f.path: f for f in files}
    owned: set[str] = set()
    games: list[dict] = []
    if system_id in ("ps3", "wiiu"):      # whole folders (trees.py); their files aren't games of their own
        games, owned = trees.find(src, files, by_path)

    def add(main: Entry, extra: list[str], title_stem: str | None = None):
        size = main.size + sum(by_path[p].size for p in extra if p in by_path)
        games.append({"main": main, "extra": extra, "size": size, "stem": title_stem or _stem(main.name)})

    if system_id == "ps3":
        # a digital game: its .pkg, with the licence (.rap, named by the package's content id)
        raps = {_stem(posixpath.basename(f.path)).upper(): f.path for f in files if _ext(f.name) == "rap"}
        for f in files:
            if _ext(f.name) != "pkg" or f.path in owned:
                continue
            cid = _pkg_content_id(src, f.path)
            if not cid:
                continue
            extra = [raps[cid.upper()]] if cid.upper() in raps else []
            owned.add(f.path)
            owned.update(extra)
            meta = trees.pkg_info(src, f)
            if meta:
                # streamed by the app as the folder RPCS3 would install (pkgtree.py)
                add(f, extra)
                games[-1].update(tree=f.path, iso=meta["tid"], iso_files=[tuple(x) for x in meta["files"]], serial=meta["tid"],
                                 pkg={k: meta[k] for k in ("cid", "key", "klic", "data_offset")})
            else:
                add(f, extra)

    if system_id == "switch":
        for main, extra in _switch_groups(src, files):
            owned.add(main.path)
            owned.update(extra)
            add(main, extra)
        owned.update(f.path for f in files if _ext(f.name) in SWITCH_EXTS)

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
        # (grouped above: Switch games with their updates and DLC)
        games = games + [{"main": f, "extra": [], "size": f.size, "stem": _stem(f.name)} for f in singles]

    out = []
    for g in games:
        stem = g["stem"]
        if "[bios]" in stem.lower():
            continue
        if system_id == "arcade" and stem.lower() in ARCADE_BIOS_SETS:
            continue
        out.append(g)
    return out


def _pkg_content_id(src, rel: str) -> str | None:
    """A PS3 package's content id (UP0700-NPUB31136_00-TALESOFXILLIA1DC), None if it isn't one."""
    try:
        h = src.read_bytes(rel, 0x60)
    except OSError:
        return None
    if len(h) < 0x54 or h[:4] != b"\x7fPKG":
        return None
    cid = h[0x30:0x54].split(b"\0")[0].decode("ascii", "replace")
    return cid if re.fullmatch(r"[A-Z]{2}\d{4}-[A-Z]{4}\d{5}_\d{2}-[A-Z0-9_]{16}", cid) else None


SWITCH_EXTS = {"nsp", "xci", "nsz", "xcz"}
SWITCH_TID_RE = re.compile(r"\[(0100[0-9A-Fa-f]{12})\]")
SWITCH_NOT_BASE_RE = re.compile(r"\((update|dlc)\)|\[(upd|update|dlc)\]", re.I)


def _switch_tid(src, f: Entry) -> int | None:
    """A Switch file's title id: from its name ([0100...]), else from the ticket inside an
    .nsp (its name is the rights id, the title id first)."""
    m = SWITCH_TID_RE.search(f.name)
    if m:
        return int(m.group(1), 16)
    if _ext(f.name) not in ("nsp", "nsz"):
        return None
    try:
        h = src.read_bytes(f.path, 0x4000)
    except OSError:
        return None
    if len(h) < 16 or h[:4] != b"PFS0":
        return None
    n, strsize = int.from_bytes(h[4:8], "little"), int.from_bytes(h[8:12], "little")
    strs = h[16 + 24 * n:16 + 24 * n + strsize]
    for name in strs.split(b"\0"):
        if name.lower().endswith(b".tik") and len(name) >= 20:
            try:
                return int(name[:16], 16)
            except ValueError:
                return None
    return None


def _switch_groups(src, files: list[Entry]) -> list[tuple[Entry, list[str]]]:
    """Switch games, each with its updates and DLC (by title id: a base game's ends in 000,
    its update's in 800, its DLC's just above, so all share the id with the low 13 bits
    cleared). Updates and DLC without their game here aren't games of their own."""
    bases: list[tuple[Entry, int | None]] = []
    addons: list[tuple[Entry, int | None]] = []
    for f in files:
        if _ext(f.name) not in SWITCH_EXTS:
            continue
        tid = _switch_tid(src, f)
        if (tid is not None and tid & 0x1FFF) or SWITCH_NOT_BASE_RE.search(f.name):
            addons.append((f, tid))
        else:
            bases.append((f, tid))
    out = []
    taken: set[str] = set()
    for b, tid in bases:
        extra = []
        stem = re.split(r"[\[(]", _stem(b.name))[0].strip().lower()
        for a, atid in addons:
            if a.path in taken:
                continue
            if tid is not None and atid is not None:
                ok = atid & ~0x1FFF == tid
            else:
                # (no ids to go by: the same title before any brackets)
                ok = bool(stem) and re.split(r"[\[(]", _stem(a.name))[0].strip().lower() == stem
            if ok:
                extra.append(a.path)
                taken.add(a.path)
        out.append((b, extra))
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


class FolderUnreadable(Exception):
    """A library folder that couldn't be listed at all: nothing in it is removed."""


class ScanRun:
    """One scan of one or more folders. Games that are no longer found are removed only
    when the run is over (finish): a game moved to another folder of the run is found
    there first and keeps its row (and so its saves, states, favorites and play time),
    whichever of the two folders is scanned first.

    Games that can't have been seen are never removed: those of a folder that couldn't
    be listed (it isn't in `listed`), and those inside a sub-folder that couldn't."""

    def __init__(self, scan_id: int):
        self.scan_id = scan_id
        self.listed: dict[int, list[str]] = {}   # folder id -> its sub-folders that couldn't be listed
        self.errors: list[str] = []
        self.moved = 0                            # games taken over from another folder

    def kept(self, folder_id: int, rel_path: str) -> bool:
        """Is this game inside a sub-folder that couldn't be listed?"""
        return any(rel_path.startswith(d + "/") for d in self.listed.get(folder_id, ()))

    def gone(self, folder_id: int, rel_path: str) -> bool:
        """Was this game's folder listed in this run without it?"""
        return folder_id in self.listed and not self.kept(folder_id, rel_path)

    def finish(self) -> int:
        """Remove the games of the listed folders that weren't found. Returns how many."""
        removed = 0
        with db.tx() as c:
            for fid in self.listed:
                rows = c.execute("SELECT id, rel_path FROM games WHERE folder_id=? AND seen_scan<>?", (fid, self.scan_id)).fetchall()
                gone = [(r["id"],) for r in rows if not self.kept(fid, r["rel_path"])]
                c.executemany("DELETE FROM games WHERE id=?", gone)
                removed += len(gone)
        return removed


def _missing_on_disk(folder_id: int, rel_path: str) -> bool:
    """Is a game's file gone from a folder that can be read? (False when it can't be told.)"""
    f = db.q1("SELECT * FROM folders WHERE id=?", (folder_id,))
    if not f:
        return False
    try:
        src = get_source(db.q1("SELECT * FROM sources WHERE id=?", (f["source_id"],)))
        root = f["path"]
        return bool(src.exists(root)) and not src.exists(posixpath.join(root, rel_path) if root else rel_path)
    except Exception:
        return False


def scan_folder(folder: dict, scan_id: int, run: ScanRun | None = None) -> tuple[int, int]:
    """List one folder's games: (added, removed). Part of a run (scan_folders), the
    removing waits for the run's end and `removed` is 0. Raises FolderUnreadable if
    the folder can't be listed."""
    system = BY_ID.get(folder["system_id"])
    if not system:
        return 0, 0
    own = run is None
    run = run or ScanRun(scan_id)
    src_row = db.q1("SELECT * FROM sources WHERE id=?", (folder["source_id"],))
    src = get_source(src_row)
    root = folder["path"]
    exts = set(system.exts)
    files, failed = [], []
    try:
        for e in src.walk(root, failed):
            rel = posixpath.relpath(e.path, root) if root else e.path
            files.append(Entry(e.name, rel, False, e.size, e.mtime))
    except OSError as e:
        raise FolderUnreadable(f"couldn't read the folder ({e}); its games were kept") from e
    failed = [posixpath.relpath(d, root) if root else d for d in failed]
    if failed:
        log.warning("%s: couldn't read %s; the games in there were kept", root or "/", ", ".join(failed))
        run.errors.append(f"{root or '/'}: couldn't read {len(failed)} sub-folder{'s' if len(failed) > 1 else ''}"
                          f" ({', '.join(failed[:3])}); the games in there were kept")
    run.listed[folder["id"]] = failed
    games = group_files(_Rel(src, root), files, exts, system.disc, system.id)
    if system.id in ("ps3", "wiiu"):
        trees.store_lists(folder["id"], files, [r for g in games if g.get("iso") is None for r in (g.get("tree"), g.get("update"))])
        for g in games:
            if g.get("iso") is not None:
                trees.store_iso(folder["id"], g["tree"], g["iso_files"])

    existing = {r["rel_path"]: r for r in db.q("SELECT id, rel_path, size, title, region FROM games WHERE folder_id=?", (folder["id"],))}
    # a cartridge whose name doesn't say where it's from: its header does (read once: "" after)
    header = {}
    if romregion.reads(system.id):
        for g in games:
            row = existing.get(g["main"].path)
            if region_of(g["stem"]) is None and (row is None or row["region"] is None):
                header[g["main"].path] = romregion.header_region(system.id, src, posixpath.join(root, g["main"].path) if root else g["main"].path)
    # A game whose file changed form (bin/cue converted to CHD, a zip unpacked) keeps
    # its row: same folder, same name, another extension. A new row would lose its
    # saves, states and play history, which are deleted along with the old one.
    found = {g["main"].path for g in games}
    moved = {_same_game(p): r for p, r in existing.items() if p not in found and not run.kept(folder["id"], p)}
    # So does a game moved here from another folder of the same system (or its other
    # version: the Master System's and the Mark III's), found by file name and size: if
    # its old folder was listed in this run without it, or its file is gone from there.
    elsewhere = None

    def from_elsewhere(main: Entry, size: int) -> dict | None:
        nonlocal elsewhere
        if elsewhere is None:
            fam = sorted(family(system.id))
            elsewhere = {}
            for r in db.q(f"SELECT id, folder_id, rel_path, file_name, size, title, region FROM games WHERE system_id IN"
                          f" ({','.join('?' * len(fam))}) AND folder_id<>? AND seen_scan<>?", (*fam, folder["id"], scan_id)):
                elsewhere.setdefault((r["file_name"], r["size"]), []).append(r)
        for r in elsewhere.get((main.name, size), []):
            if r.get("taken") or run.kept(r["folder_id"], r["rel_path"]):    # (in a sub-folder that couldn't be read)
                continue
            if run.gone(r["folder_id"], r["rel_path"]) or _missing_on_disk(r["folder_id"], r["rel_path"]):
                r["taken"] = True
                return r
        return None

    # (decided before writing: looking at another folder's files can take a while on a share)
    plan = []
    for g in games:
        main: Entry = g["main"]
        row, how = existing.get(main.path), ""
        if not row and (row := moved.pop(_same_game(main.path), None)):
            how = "renamed"
        if not row and (row := from_elsewhere(main, g["size"])):
            how = "moved"
        plan.append((g, row, how))

    added = 0
    with db.tx() as c:
        for g, row, how in plan:
            main: Entry = g["main"]
            stem = g["stem"]
            if how == "renamed":
                c.execute("UPDATE games SET rel_path=?, file_name=? WHERE id=?", (main.path, main.name, row["id"]))
            elif how == "moved":
                c.execute("UPDATE games SET folder_id=?, system_id=?, rel_path=?, file_name=? WHERE id=?",
                          (folder["id"], system.id, main.path, main.name, row["id"]))
                run.moved += 1
                log.info("%s moved to %s: game %d keeps its saves", main.name, root or "/", row["id"])
            extra = {"files": g["extra"], "multi": g.get("multi")}
            if g.get("tree") is not None:        # a folder game (trees.py)
                extra.update(tree=g["tree"], update=g.get("update"), serial=g.get("serial"))
                if g.get("iso") is not None:      # (the folder is inside that ISO: isotree.py)
                    extra["iso"] = g["iso"]
                if g.get("pkg"):                  # (... or inside a PS3 package: pkgtree.py)
                    extra["pkg"] = g["pkg"]
            extra = json.dumps(extra)
            hreg = header.get(main.path) if row is None or row["region"] is None else None
            if row:
                c.execute("UPDATE games SET extra_files=?, size=?, mtime=?, seen_scan=? WHERE id=?",
                          (extra, g["size"], main.mtime, scan_id, row["id"]))
                if hreg is not None:          # found before its header was read: its region now
                    c.execute("UPDATE games SET region=? WHERE id=?", (hreg, row["id"]))
                    if hreg == "Japan" and row["title"] == game_title(stem):     # (unless renamed) its Japanese name, matched again
                        t = game_title(with_region(stem, hreg))
                        c.execute("UPDATE games SET title=?, sort_title=?, matched_name=NULL, scraped_at=NULL WHERE id=?",
                                  (t, sort_key(t), row["id"]))
                # a disc that just became a set: it takes the set's title (unless
                # someone renamed it), and gets matched again under that name
                title = game_title(stem)
                if g.get("multi") and row["title"] != title and row["title"] == game_title(_stem(main.name)):
                    c.execute("UPDATE games SET title=?, sort_title=?, matched_name=NULL, scraped_at=NULL WHERE id=?",
                              (title, sort_key(title), row["id"]))
            else:
                title = game_title(with_region(stem, hreg))
                c.execute(
                    "INSERT INTO games(folder_id, system_id, rel_path, extra_files, file_name, size, mtime, title,"
                    " sort_title, region, seen_scan, added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (folder["id"], system.id, main.path, extra, main.name, g["size"], main.mtime, title,
                     sort_key(title), region_of(stem) or hreg, scan_id, int(time.time())))
                added += 1
    return added, (run.finish() if own else 0)


class _Rel:
    """View of a source rooted at a sub-folder."""
    def __init__(self, src, root):
        self.src, self.root = src, root

    def read_text(self, rel, limit=1 << 20):
        return self.src.read_text(posixpath.join(self.root, rel) if self.root else rel, limit)

    def read_bytes(self, rel, limit=1 << 20):
        return self.src.read_bytes(posixpath.join(self.root, rel) if self.root else rel, limit)

    def open(self, rel):
        return self.src.open(posixpath.join(self.root, rel) if self.root else rel)


def run_scan(folder_ids: list[int] | None = None, scrape: bool = True) -> bool:
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True
    t = threading.Thread(target=_scan_thread, args=(folder_ids, scrape), daemon=True, name="scan")
    t.start()
    return True


def scan_folders(folders: list[dict], scan_id: int, progress=None) -> ScanRun:
    """Scan folders as one run (see ScanRun): games no longer found anywhere are removed
    at the end. `progress` (the scan state) gets the folder, added and removed counts."""
    run = ScanRun(scan_id)
    for f in folders:
        if progress is not None:
            progress.folder = f["path"] or "/"
        try:
            a, _ = scan_folder(f, scan_id, run)
            if progress is not None:
                progress.added += a
        except FolderUnreadable as e:   # an offline share, a renamed folder: its games stay
            log.warning("scan of %s: %s", f["path"] or "/", e)
            run.errors.append(f"{f['path'] or '/'}: {e}")
        except Exception as e:  # keep going with other folders
            log.exception("scan failed for %s", f["path"])
            run.errors.append(f"{f['path'] or '/'}: {e}")
    removed = run.finish()
    if progress is not None:
        progress.removed += removed
    return run


def _scan_thread(folder_ids, scrape):
    s = STATE
    s.phase, s.found, s.added, s.removed, s.error = "scanning", 0, 0, 0, ""
    s.started_at, s.finished_at = int(time.time()), 0
    try:
        scan_id = int(time.time() * 1000)
        folders = db.q("SELECT * FROM folders" + (f" WHERE id IN ({','.join('?' * len(folder_ids))})" if folder_ids else ""),
                       tuple(folder_ids or ()))
        run = scan_folders(folders, scan_id, s)
        if run.errors:
            s.error = "; ".join(run.errors)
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
# File names that say nothing about the game (each game in its own folder: "Ikaruga/game.iso"):
# such a game is known by its folder's name.
GENERIC_STEMS = {"game", "disc", "disk", "default", "image", "rom", "boot", "main", "iso", "cd", "dvd", "gdi"}


def _dedupe_name(r: dict) -> str:
    stem = _stem(r["file_name"])
    folder, _, _ = (r.get("rel_path") or "").replace("\\", "/").rpartition("/")
    if folder and re.sub(r"[^a-z]", "", stem.lower()) in GENERIC_STEMS:
        return folder.rpartition("/")[2]
    return stem


def dedupe(system_ids: list[str] | None = None) -> int:
    """Mark every non-preferred version of a game as a duplicate. Returns how many are hidden."""
    from .names import japan_only, norm, variant_rank
    where = "" if not system_ids else f" WHERE system_id IN ({','.join('?' * len(system_ids))})"
    rows = db.q(f"SELECT id, system_id, rel_path, file_name, region, title, extra_files FROM games{where}", tuple(system_ids or ()))
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["system_id"] in NO_DEDUPE:
            continue
        # a folder game is named by its title: its file is the same in every game (PS3_GAME/USRDIR/EBOOT.BIN)
        name = r["title"] if '"tree"' in (r["extra_files"] or "") and r["title"] else _dedupe_name(r)
        stem = with_region(DISC_RE.sub("", name), r["region"])
        key = norm(stem)
        if key and japan_only(stem):
            key += "|japan"     # can be played in English (live translation, any system): kept beside the other versions
        if key:
            groups.setdefault((r["system_id"], key), []).append({**r, "stem": stem, "name": name})
    updates = []
    hidden = 0
    for members in groups.values():
        # (equal versions: by name, so "(Disc 1)" is the one kept, the one Play starts)
        members.sort(key=lambda m: (variant_rank(m["stem"]), m["name"].lower()))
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


def mark_japanese_titles() -> int:
    """Once: games found before Japanese releases said so in their title get "(Japan)"
    (unless someone renamed them)."""
    if db.get_setting("titles_japan_v1"):
        return 0
    from .names import japan_only
    rows = db.q("SELECT id, file_name, title FROM games WHERE system_id <> 'arcade' AND file_name LIKE '%(%'")
    upd = []
    for r in rows:
        stem = _stem(r["file_name"])
        if japan_only(stem) and r["title"] == display_title(stem):
            t = game_title(stem)
            upd.append((t, sort_key(t), r["id"]))
    with db.tx() as c:
        c.executemany("UPDATE games SET title=?, sort_title=? WHERE id=?", upd)
    db.set_setting("titles_japan_v1", True)
    dedupe()
    return len(upd)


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
