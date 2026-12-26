"""Metadata and artwork from libretro's open databases (no API keys).

* Artwork: libretro-thumbnails (boxart, in-game snap, title screen)
* Metadata: libretro-database metadat (genre, year, developer, publisher, players)
* Arcade: the FBNeo DAT maps romset zips to real titles

Indexes are cached in $DATA/cache for a week; images are resized to WebP.
"""
from __future__ import annotations

import io
import json
import logging
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import httpx
from PIL import Image

from . import db
from .config import CACHE_DIR, MEDIA_DIR
from .names import display_title, norm, pick_best, sort_key, strip_tags, thumb_filename, with_region
from .systems import BY_ID, by_system

log = logging.getLogger("rcade.scrape")

RAW_DB = "https://raw.githubusercontent.com/libretro/libretro-database/master/"
RAW_THUMB = "https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/{kind}/{name}.png"
MIRROR_THUMB = "https://thumbnails.libretro.com/{system}/{kind}/{name}.png"
# systems whose artwork sets overlap (try the sibling when our own set has nothing); Japan's own
# machines share their western system's set, and so its siblings (by_system)
SIBLINGS = {"gb": ["gbc"], "gbc": ["gb"], "fds": ["nes"], "nes": ["fds"], "sms": ["sg1000"], "sg1000": ["sms"],
            "ngp": ["ngpc"], "ngpc": ["ngp"], "ws": ["wsc"], "wsc": ["ws"], "pce": ["tg16", "sgx"], "tg16": ["pce", "sgx"], "sgx": ["pce", "tg16"], "pcecd": ["tgcd"], "tgcd": ["pcecd"]}
TREE = "https://api.github.com/repos/libretro-thumbnails/{repo}/git/trees/master?recursive=1"
TTL = 7 * 86400
KINDS = {"cover": ("Named_Boxarts", 600), "snap": ("Named_Snaps", 640), "title_img": ("Named_Titles", 640)}
META_FIELDS = {"genre": "genre", "releaseyear": "year", "developer": "developer",
               "publisher": "publisher", "maxusers": "players"}

_http: httpx.Client | None = None


def http() -> httpx.Client:
    """Plain client for downloads (never sends credentials)."""
    global _http
    if _http is None:
        _http = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "RcadeStation (self-hosted; https://github.com/RcadeStation/rcadestation)"},
                             limits=httpx.Limits(max_connections=32, max_keepalive_connections=32))
    return _http


def github_headers() -> dict:
    """Optional GitHub token, only for api.github.com (raises the listing rate limit)."""
    tok = (db.get_setting("github_token") or "").strip()
    return {"Authorization": f"Bearer {tok}"} if valid_github_token(tok) else {}


def valid_github_token(tok: str) -> bool:
    return bool(re.fullmatch(r"(ghp_|gho_|ghu_|ghs_|github_pat_)[A-Za-z0-9_]{20,255}", tok or ""))


def _cached(name: str, fetch) -> object:
    p = CACHE_DIR / (re.sub(r"[^A-Za-z0-9_.-]+", "_", name) + ".json")
    if p.exists() and time.time() - p.stat().st_mtime < TTL:
        return json.loads(p.read_text())
    try:
        data = fetch()
    except Exception as e:
        log.warning("fetch %s failed: %s", name, e)
        if p.exists():
            return json.loads(p.read_text())
        return None
    p.write_text(json.dumps(data))
    return data


def thumb_index(repo_name: str) -> dict[str, list[str]]:
    """{kind: [names]} for a libretro-thumbnails repo."""
    repo = repo_name.replace(" ", "_")

    def fetch():
        r = http().get(TREE.format(repo=repo), headers=github_headers())
        if r.status_code in (401, 403) and github_headers():   # bad token: try anonymously
            r = http().get(TREE.format(repo=repo))
        r.raise_for_status()
        out: dict[str, list[str]] = {}
        for t in r.json().get("tree", []):
            path = t["path"]
            if t["type"] != "blob" or not path.endswith(".png") or "/" not in path:
                continue
            kind, name = path.split("/", 1)
            out.setdefault(kind, []).append(name[:-4])
        return out

    return _cached("thumbs-" + repo, fetch) or {}


def _parse_dat(text: str) -> list[dict]:
    games, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("game (") or s == "game (":
            cur = {}
        elif s == ")" and cur is not None:
            games.append(cur)
            cur = None
        elif cur is not None:
            # (quoted, name "Tetris (World)", or a bare word or number: maxusers' users 2)
            m = re.match(r'^(\w+)\s+(?:"(.*)"|(\S+))$', s)
            if m:
                cur[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
            elif s.startswith("rom ("):
                m = re.search(r"name\s+(\S+)", s)
                if m:
                    cur["rom"] = m.group(1)
    return games


def metadata_index(db_name: str) -> dict[str, dict]:
    """{full name: {genre, year, developer, publisher, players}}"""
    def fetch():
        out: dict[str, dict] = {}
        for folder, field in META_FIELDS.items():
            url = RAW_DB + "metadat/" + folder + "/" + urllib.parse.quote(db_name) + ".dat"
            r = http().get(url)
            if r.status_code != 200:
                continue
            for g in _parse_dat(r.text):
                name = g.get("comment") or g.get("name")
                # (the maxusers folder's records say users 2, unquoted: neither that name nor a bare
                # value was read, so no game had a player count; the link cable lobby needs it)
                val = g.get(folder) or (g.get("users") if folder == "maxusers" else None)
                if name and val:
                    out.setdefault(name, {})[field] = val
        return out

    return _cached("meta3-" + db_name, fetch) or {}      # (meta3: unquoted values, player counts, read since)


def full_metadata(db_name: str) -> dict[str, dict]:
    """metadat/<System>.dat (PS1, PS2, PSP): rich per-game records keyed by both the
    database name and the disc file name stem."""
    def fetch():
        r = http().get(RAW_DB + "metadat/" + urllib.parse.quote(db_name) + ".dat")
        if r.status_code != 200:
            return {}
        out: dict[str, dict] = {}
        cur, rom, in_rom = None, None, False
        for line in r.text.splitlines():
            st = line.strip()
            if st.startswith("game ("):
                cur, rom, in_rom = {}, None, False
            elif st.startswith("rom (") and cur is not None:
                m = re.search(r'name "([^"]+)"', st)
                rom = m.group(1) if m else rom
                in_rom = not st.endswith(")")
            elif in_rom:
                if st == ")":
                    in_rom = False
                else:
                    m = re.match(r'^name\s+"(.*)"$', st)
                    if m and not rom:
                        rom = m.group(1)
            elif st == ")" and cur is not None and line.startswith(")"):
                info = {k2: cur[k1] for k1, k2 in (("genre", "genre"), ("releaseyear", "year"), ("developer", "developer"),
                                                   ("publisher", "publisher"), ("users", "players"), ("description", "description"))
                        if cur.get(k1)}
                for key in filter(None, (cur.get("name"), rom.rsplit(".", 1)[0] if rom else None)):
                    out.setdefault(key, info)
                cur = None
            elif cur is not None:
                m = re.match(r'^(\w+)\s+"(.*)"$', st)
                if m:
                    cur[m.group(1)] = m.group(2).replace('\\"', '"')
        return out

    return _cached("full-" + db_name, fetch) or {}


def arcade_index() -> dict[str, dict]:
    """{romset: {name, year, publisher}} from the FBNeo DAT."""
    def fetch():
        r = http().get(RAW_DB + "metadat/fbneo-split/" + urllib.parse.quote("FBNeo - Arcade Games") + ".dat")
        r.raise_for_status()
        out = {}
        for g in _parse_dat(r.text):
            rom = g.get("rom", "")
            if rom:
                out[rom.rsplit(".", 1)[0].lower()] = {"name": g.get("name"), "year": g.get("releaseyear"),
                                                     "publisher": g.get("publisher")}
        return out

    return _cached("fbneo-arcade", fetch) or {}


_REGION = re.compile(r"\((USA|Japan|Europe|World|Korea|Germany|France|Spain|Italy|Brazil|Asia|Australia)\b[^)]*\)")


def _loose(name: str) -> tuple[str, str]:
    """A database name's title and region, its other tags dropped: "Final Fantasy VII (USA)
    (Disc 1 of 3)" and "Final Fantasy VII (USA) (Disc 1)" meet; so do Rev 1 and the original."""
    m = _REGION.search(name or "")
    return norm(re.sub(r"\s*[\(\[].*$", "", name or "")), m.group(1) if m else ""


class MetaIndex:
    """A system's metadata, found by the exact database name or, when that fails (the PlayStation
    database names discs "Disc 1 of 3", the art lists "Disc 1"), by title and region, then by
    title alone. Each loose key keeps the first record that has a genre."""
    def __init__(self, meta: dict[str, dict]):
        self.meta = meta
        self.loose: dict[tuple[str, str], dict] = {}
        for name, info in meta.items():
            t, r = _loose(name)
            if not t:
                continue
            for k in ((t, r), (t, "")):
                if k not in self.loose or (info.get("genre") and not self.loose[k].get("genre")):
                    self.loose[k] = info

    def get(self, *names: str | None) -> dict | None:
        """The exact record, its missing fields (often the genre: the genre list spells names
        its own way) filled from the loose matches."""
        out: dict = {}
        for n in names:
            if n and n in self.meta:
                out = dict(self.meta[n])
                break
        for n in names:
            if not n:
                continue
            t, r = _loose(n)
            for info in (self.loose.get((t, r)), self.loose.get((t, ""))):
                for k, v in (info or {}).items():
                    out.setdefault(k, v)
        return out or None


_ROMAN = {"ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii"}


def _numbers(k: str) -> set[str]:
    """A title's numbers (2, 3, II, VII...); not release numbers or years (5584, 1994)."""
    return {str(int(w)) if w.isdigit() else w for w in k.split() if (w.isdigit() and int(w) < 100) or w in _ROMAN}


def _sequel(a: str, b: str) -> bool:
    """Two normalised names that are the same but for their numbers: another game of the
    series ("Tales of Xillia" / "Tales of Xillia 2"), or another disk of it, never a match."""
    words = lambda k: [w for w in k.split() if not ((w.isdigit() and int(w) < 100) or w in _ROMAN)]
    return words(a) == words(b) and _numbers(a) != _numbers(b)


class Matcher:
    def __init__(self, names: set[str]):
        self.exact = {n.lower(): n for n in names}
        self.by_norm: dict[str, list[str]] = {}
        self.by_short: dict[str, list[str]] = {}
        self.by_token: dict[str, set[str]] = {}
        for n in names:
            k = norm(n)
            self.by_norm.setdefault(k, []).append(n)
            self.by_short.setdefault(_short(n), []).append(n)
        for k in self.by_norm:
            for w in set(k.split()):
                self.by_token.setdefault(w, set()).add(k)

    def match(self, stem: str) -> str | None:
        hit = self.exact.get(stem.lower())
        if hit:
            return hit
        k = norm(stem)
        if k in self.by_norm:
            return pick_best(self.by_norm[k], stem)
        sk = _short(stem)
        if sk and sk in self.by_short and len(sk) > 3:
            same = [n for n in self.by_short[sk] if not _sequel(norm(n), k)]
            if same:
                return pick_best(same, stem)
        return self._contains(k, stem) or self._fuzzy(k, stem)

    def _fuzzy(self, k: str, stem: str) -> str | None:
        """Last resort: close spelling (typos, missing words). Strict cutoff."""
        import difflib
        if len(k) < 5:
            return None
        hits = [h for h in difflib.get_close_matches(k, list(self.by_norm), n=3, cutoff=0.86) if not _sequel(h, k)]
        return pick_best(self.by_norm[hits[0]], stem) if hits else None

    def _contains(self, k: str, stem: str) -> str | None:
        """Every word of the file's title appears in the database title
        ("Base Wars" -> "Cyber Stadium Series - Base Wars"). Fewest extra words wins."""
        words = set(k.split())
        if not words or (len(words) == 1 and len(k) < 6):
            return None
        pools = [self.by_token.get(w, set()) for w in words]
        if not all(pools):
            return None
        cands = {c for c in set.intersection(*sorted(pools, key=len)) if not _sequel(c, k)}
        if not cands:
            return None
        best = min(cands, key=lambda c: (len(c.split()) - len(words), len(c)))
        extra = len(best.split()) - len(words)
        if extra > max(3, len(words)):
            return None
        return pick_best(self.by_norm[best], stem)


def _short(name: str) -> str:
    """Title without its subtitle: 'Castlevania - Symphony of the Night' -> 'castlevania symphony...' is kept,
    but used as a fallback key with punctuation-separated parts dropped beyond the first two words."""
    t = strip_tags(name)
    t = re.split(r"\s+[-:]\s+|: ", t)[0]
    return norm(t)


def fetch_thumb(repo_name: str, kind: str, name: str, _depth: int = 0) -> bytes | None:
    """Download one libretro thumbnail: GitHub first, libretro's own server as a
    fallback, retrying when throttled."""
    # GitHub's CDN can keep serving a stale 404 for one spelling of a URL (left
    # over from throttling during a big scrape), so try equivalent spellings.
    plain = urllib.parse.quote(thumb_filename(name), safe="()!',&+;=@~")
    strict = urllib.parse.quote(thumb_filename(name), safe="")
    repo = repo_name.replace(" ", "_")
    urls = [RAW_THUMB.format(repo=repo, kind=kind, name=plain),
            RAW_THUMB.format(repo=repo, kind=kind, name=strict),
            MIRROR_THUMB.format(system=urllib.parse.quote(repo_name), kind=kind, name=plain)]
    for attempt in range(4):
        for url in urls:
            try:
                r = http().get(url)
            except httpx.HTTPError:
                continue
            if r.status_code == 200 and r.content[:4] == b"\x89PNG":
                return r.content
            # libretro-thumbnails stores alternate names as git symlinks: the "file"
            # is just the name of the real image ("Bee 52 (USA) (Unl).png")
            if r.status_code == 200 and len(r.content) < 400 and r.content.strip().lower().endswith(b".png") and _depth < 2:
                target = r.content.strip().decode("utf-8", "replace").rsplit("/", 1)[-1][:-4]
                if target and target != name:
                    return fetch_thumb(repo_name, kind, target, _depth + 1)
                return None
            if r.status_code == 404:
                continue
        time.sleep(1.5 * (attempt + 1))  # throttled or flaky: back off and retry
    return None


def _save_image(data: bytes, dest, max_h: int) -> bool:
    try:
        im = Image.open(io.BytesIO(data))
        im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
        if im.height > max_h:
            im = im.resize((max(1, round(im.width * max_h / im.height)), max_h), Image.LANCZOS)
        dest.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest, "WEBP", quality=86, method=4)
        return True
    except Exception as e:
        log.debug("bad image for %s: %s", dest, e)
        return False


_kind_matchers: dict[tuple, "Matcher"] = {}


def _kind_matcher(repo_name: str, kind: str, names: list[str]) -> "Matcher":
    key = (repo_name, kind, len(names))
    m = _kind_matchers.get(key)
    if m is None:
        m = _kind_matchers[key] = Matcher(set(names))
    return m


_GENERIC = re.compile(r"^(?:game|disc\s*\d+)$", re.I)


def game_stem(file_name: str, rel_path: str | None) -> str:
    """The name to look a game up by: its file name, or its folder's for a generically
    named file kept one game per folder (Nintendont's "Title/game.iso")."""
    stem = file_name.rsplit(".", 1)[0]
    parts = (rel_path or "").replace("\\", "/").split("/")
    if _GENERIC.match(stem) and len(parts) > 1:
        return parts[-2]
    return stem


def _find_art(name: str | None, stem: str, kind: str, thumb_sets: dict, repo_name: str, system_id: str):
    """(repo, thumbnail name) for a game, or None. Tries the exact database name,
    then any same-title name in this kind, then fuzzy matching, then sibling systems."""
    names = thumb_sets.get(kind, set())
    if name and name in names:
        return repo_name, name
    m = _kind_matcher(repo_name, kind, sorted(names))
    for probe in ([name] if name else []) + [stem]:
        hit = m.match(probe) if probe else None
        if hit:
            return repo_name, hit
    for sib in by_system(SIBLINGS, system_id, []):
        sname = BY_ID[sib].thumbs
        sset = thumb_index(sname).get(kind, [])
        sm = _kind_matcher(sname, kind, sset)
        for probe in ([name] if name else []) + [stem]:
            hit = sm.match(probe) if probe else None
            if hit:
                return sname, hit
    return None


def _scrape_stem(g) -> str:
    """The name a game is matched by: its file's, or for a folder game (PS3_GAME/USRDIR/EBOOT.BIN)
    its title, or for a file with a name that says nothing (Ikaruga/game.iso) its folder's."""
    keys = g.keys() if hasattr(g, "keys") else g
    if "extra_files" in keys and '"tree"' in (g["extra_files"] or "") and g["title"]:
        from .names import region_of
        top = (g["rel_path"] or "").split("/")[0]
        return top if region_of(top) else g["title"]   # ("Folklore (USA) (En,Fr)": the region helps)
    return game_stem(g["file_name"], g["rel_path"] if "rel_path" in keys else None)


def _has_cover(game_id: int) -> bool:
    r = db.q1("SELECT cover FROM games WHERE id=?", (game_id,))
    return bool(r and r["cover"])


def scrape_system(system_id: str, game_ids: list[int] | None = None, force: bool = False, progress=None) -> int:
    sysd = BY_ID[system_id]
    where = "system_id=?" + ("" if force else " AND scraped_at IS NULL")
    args: list = [system_id]
    if game_ids:
        where += f" AND id IN ({','.join('?' * len(game_ids))})"
        args += game_ids
    games = db.q(f"SELECT id, file_name, rel_path, title, region, extra_files FROM games WHERE {where}", tuple(args))
    if not games:
        return 0

    thumbs = thumb_index(sysd.thumbs)
    meta = metadata_index(sysd.thumbs) if system_id != "arcade" else {}
    for k, v in full_metadata(sysd.thumbs).items():
        meta.setdefault(k, {}).update({kk: vv for kk, vv in v.items() if kk not in meta.get(k, {})})
    arcade = arcade_index() if system_id == "arcade" else {}
    names = set(meta)
    for lst in thumbs.values():
        names.update(lst)
    matcher = Matcher(names)
    index = MetaIndex(meta)
    thumb_sets = {k: set(v) for k, v in thumbs.items()}
    out_dir = MEDIA_DIR / system_id

    def work(g):
        stem = with_region(_scrape_stem(g), g["region"])     # (Japan) from its header too
        upd = {"scraped_at": int(time.time())}
        romset = stem
        if system_id == "arcade":
            a = arcade.get(stem.lower())
            if a and a.get("name"):
                upd["title"] = display_title(a["name"])
                upd["sort_title"] = sort_key(upd["title"])
                upd["year"] = a.get("year")
                upd["publisher"] = a.get("publisher")
                stem = a["name"]
        name = matcher.match(stem)
        if name:
            upd["matched_name"] = name
            for k, v in (index.get(name, stem) or {}).items():
                upd[k] = v
        if system_id == "arcade":   # genre, players, hardware and series from FBNeo itself
            from .arcade_meta import fields
            upd.update(fields(romset))
        if name:
            for col, (kind, max_h) in KINDS.items():
                got = _find_art(name, stem, kind, thumb_sets, sysd.thumbs, system_id)
                if got:
                    repo_name, cand = got
                    data = fetch_thumb(repo_name, kind, cand)
                    if data:
                        dest = out_dir / f"{g['id']}_{col}.webp"
                        if _save_image(data, dest, max_h):
                            upd[col] = f"{system_id}/{dest.name}?v={int(time.time())}"
        else:
            # no database match at all: try the box art lists directly (ours, then siblings)
            got = _find_art(None, stem, "Named_Boxarts", thumb_sets, sysd.thumbs, system_id)
            if got:
                repo_name, cand = got
                data = fetch_thumb(repo_name, "Named_Boxarts", cand)
                if data:
                    dest = out_dir / f"{g['id']}_cover.webp"
                    if _save_image(data, dest, KINDS["cover"][1]):
                        upd["cover"] = f"{system_id}/{dest.name}?v={int(time.time())}"
                        upd["matched_name"] = cand
        if "cover" not in upd and not _has_cover(g["id"]):
            # no box in the libretro thumbnails (their PS3 set has few): IGDB's cover
            try:
                from . import igdb
                data = igdb.cover(system_id, g["title"] or display_title(name or stem))
                dest = out_dir / f"{g['id']}_cover.webp"
                if data and _save_image(data, dest, KINDS["cover"][1]):
                    upd["cover"] = f"{system_id}/{dest.name}?v={int(time.time())}"
            except Exception as e:
                log.info("IGDB cover for %s: %s", g["title"], e)
        return g["id"], upd

    done = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for gid, upd in ex.map(work, games):
            cols = ", ".join(f"{k}=?" for k in upd)
            db.run(f"UPDATE games SET {cols} WHERE id=?", (*upd.values(), gid))
            done += 1
            if progress is not None:
                progress.folder = f"{sysd.short}: {done}/{len(games)}"
    return done


def refresh_metadata(progress=None) -> int:
    """Re-match every game against the metadata databases (genre, year, developer,
    publisher, players, description) without downloading any images."""
    changed = 0
    for sid in [r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games")]:
        if sid not in BY_ID or sid == "arcade":
            continue
        sysd = BY_ID[sid]
        meta = metadata_index(sysd.thumbs)
        for k, v in full_metadata(sysd.thumbs).items():
            meta.setdefault(k, {}).update({kk: vv for kk, vv in v.items() if kk not in meta.get(k, {})})
        if not meta:
            continue
        thumbs = thumb_index(sysd.thumbs)
        names = set(meta)
        for lst in thumbs.values():
            names.update(lst)
        matcher = Matcher(names)
        index = MetaIndex(meta)
        rows = db.q("SELECT id, file_name, rel_path, title, extra_files, matched_name, region FROM games WHERE system_id=?", (sid,))
        updates = []
        for i, g in enumerate(rows):
            stem = with_region(_scrape_stem(g), g["region"])
            name = None if stem in meta or g["matched_name"] in meta else matcher.match(stem)
            info = index.get(stem, g["matched_name"], name)
            if info:
                updates.append((info.get("genre"), info.get("year"), info.get("developer"), info.get("publisher"),
                                info.get("players"), info.get("description"), g["id"]))
            if progress is not None and i % 200 == 0:
                progress.folder = f"{sysd.short}: details {i}/{len(rows)}"
        with db.tx() as c:
            c.executemany("UPDATE games SET genre=COALESCE(?,genre), year=COALESCE(?,year), developer=COALESCE(?,developer),"
                          " publisher=COALESCE(?,publisher), players=COALESCE(?,players), description=COALESCE(?,description)"
                          " WHERE id=?", updates)
        changed += len(updates)
    return changed + genre_passes()


def genre_passes() -> int:
    """Genres beyond each game's own database record: the same game's on another system, then
    Wikidata's (CC0), for games with none and for those with only the catch-all "Action". After
    a metadata refresh and after every scrape, so games added later get them too."""
    changed = genres_from_other_systems()
    try:
        from .wikidata import fill_genres, fill_other_names, refine_catchall
        changed += fill_genres()
        changed += refine_catchall()
        fill_other_names()        # (and the names the games had elsewhere, for search)
    except Exception:
        log.exception("genres from Wikidata")
    return changed


def genres_from_other_systems() -> int:
    """A game the databases give no genre on one system takes it from the same game on another
    (Ys III on the PC Engine CD from its Super Nintendo version): matched by title."""
    known: dict[str, str] = {}
    for r in db.q("SELECT title, matched_name, genre FROM games WHERE genre IS NOT NULL AND genre<>'' ORDER BY system_id"):
        for t in (r["title"], r["matched_name"]):
            k = _loose(t or "")[0]
            if k and len(k) >= 4:
                known.setdefault(k, r["genre"])
    updates = []
    for r in db.q("SELECT id, title, matched_name FROM games WHERE genre IS NULL OR genre=''"):
        for t in (r["title"], r["matched_name"]):
            g = known.get(_loose(t or "")[0])
            if g:
                updates.append((g, r["id"]))
                break
    if updates:
        with db.tx() as c:
            c.executemany("UPDATE games SET genre=? WHERE id=? AND (genre IS NULL OR genre='')", updates)
    return len(updates)


def scrape_missing_art(progress=None) -> int:
    """Retry every game that has no box art."""
    fixed = 0
    for r in db.q("SELECT system_id, GROUP_CONCAT(id) ids FROM games WHERE cover IS NULL GROUP BY system_id"):
        if r["system_id"] not in BY_ID:
            continue
        ids = [int(x) for x in r["ids"].split(",")]
        try:
            scrape_system(r["system_id"], ids, force=True, progress=progress)
        except Exception:
            log.exception("art retry failed for %s", r["system_id"])
    return fixed


def scrape_missing(progress=None, force: bool = False):
    systems = [r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games")]
    for s in systems:
        if s in BY_ID:
            try:
                scrape_system(s, force=force, progress=progress)
            except Exception:
                log.exception("scrape failed for %s", s)
    genre_passes()      # (newly added games: the genres a metadata refresh would give them)


# ---- a public picture of a game's box (Discord's Rich Presence in the desktop app) ----
_public: dict[int, tuple[float, str | None]] = {}


def public_cover(gid: int) -> str | None:
    """The libretro-thumbnails box art of a game, at its public address: what the desktop app
    shows friends on Discord (the server's own copy is behind the sign-in, and its address
    stays private). None if libretro has no box for it."""
    hit = _public.get(gid)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    g = db.q1("SELECT id, system_id, file_name, rel_path, title, region, extra_files, matched_name FROM games WHERE id=?", (gid,))
    url = None
    if g and g["system_id"] in BY_ID:
        from urllib.parse import quote
        sysd = BY_ID[g["system_id"]]
        try:
            thumbs = {k: set(v) for k, v in thumb_index(sysd.thumbs).items()}
            stem = with_region(_scrape_stem(g), g["region"])
            got = _find_art(g["matched_name"], stem, "Named_Boxarts", thumbs, sysd.thumbs, g["system_id"])
            if got:
                repo, name = got
                # (GitHub's copy: the thumbnails.libretro.com mirror lags behind and misses many)
                url = RAW_THUMB.format(repo=quote(repo.replace(" ", "_")), kind="Named_Boxarts", name=quote(name))
        except Exception as e:      # (no index yet, GitHub away): no picture this time
            log.info("public cover for %s: %s", gid, e)
    _public[gid] = (time.time(), url)
    return url
