"""Genres from Wikidata, for the games libretro-database has none for (most PC Engine CD, PC-FX
and Mega-CD games, and the less known PlayStation ones). Wikidata is CC0: its data may be
used freely.

One query a system, through the QLever mirror of Wikidata (the main query service is often
rate-limited), then query.wikidata.org: every game for the system's platforms with its
genres and its names (English, romanized Japanese, aliases, title). Our games are matched by
title. Wikidata's genres are many and mix in themes ("science fiction video game"): each is
mapped to the genre names the rest of the library uses, themes dropped, the most telling
kept (a platformer that's also an action-adventure is a platformer).
"""
from __future__ import annotations

import logging
import re
import unicodedata
import urllib.parse

from .scraper import _cached, http

log = logging.getLogger("rcade.wikidata")

ENDPOINTS = ("https://qlever.cs.uni-freiburg.de/api/wikidata?query=", "https://query.wikidata.org/sparql?format=json&query=")
# Wikidata platform items per system (a system's add-ons and models: PC Engine CD games are
# mostly filed under the PC Engine itself). Japan's own machines without an entry use their
# western system's (the Mega Drive is the Genesis's item, the Mark III is in the Master System's)
PLATFORMS = {
    "pce": ["Q1057377"], "tg16": ["Q1057377"], "sgx": ["Q1057377"],
    "pcecd": ["Q1057377", "Q10854461", "Q13574779", "Q841252"], "tgcd": ["Q1057377", "Q10854461", "Q13574779", "Q841252"],
    "pcfx": ["Q1136902"], "segacd": ["Q1047516"], "saturn": ["Q200912"], "psx": ["Q10677"],
    "nes": ["Q172742"], "fds": ["Q135321", "Q172742"], "gba": ["Q188642"], "gb": ["Q186437"], "n64": ["Q184839"],
    "sg1000": ["Q1136956"], "sms": ["Q209868", "Q1192432"], "md": ["Q10676"], "a2600": ["Q206261"], "coleco": ["Q1046862"], "lynx": ["Q753657"],
    "ngp": ["Q939881"], "ngpc": ["Q1977455"], "wsc": ["Q1048035"],
    "famicom": ["Q491640", "Q172742"], "sfc": ["Q183259"],
}


def _platform_key(system_id: str) -> str | None:
    """The PLATFORMS entry a system uses: its own, else its western system's."""
    from .systems import base_id
    for k in (system_id, base_id(system_id)):
        if k in PLATFORMS:
            return k
    return None
# Wikidata genre (English label, lower case, matched in order) -> the library's genre name
GENRES = [
    (r"fighting", "Fighting"),
    (r"beat 'em up|brawler|hack and slash", "Beat'em Up"),
    (r"run and gun", "Run and Gun"),
    (r"shoot 'em up|scrolling shooter|bullet hell|shmup", "Shoot'em Up"),
    (r"light.gun|rail shooter", "Lightgun Shooter"),
    (r"first-person shooter|third-person shooter|shooter game", "Shooter"),
    (r"platform", "Platform"),
    (r"kart|racing|driving", "Racing"),
    (r"pinball", "Pinball"),
    (r"baseball|soccer|football|basketball|golf|tennis|bowling|boxing|wrestling|hockey|skiing|snowboard|skateboard"
     r"|volleyball|cycling|fishing|hunting|sports", "Sports"),
    (r"action role-playing", "Action role-playing"),
    (r"role-playing|rpg|dungeon crawl|roguelike", "Role-playing (RPG)"),
    (r"strategy|tactic|wargame|war game|4x", "Strategy"),
    (r"survival horror", "Survival Horror"),
    (r"quiz|trivia", "Quiz"),
    (r"mahjong|shogi|go video game|chess|board", "Board"),
    (r"card|solitaire", "Card"),
    (r"pachinko|pachislot|casino|gambling", "Gambling"),
    (r"puzzle|tile-matching|falling block", "Puzzle"),
    (r"rhythm|music|danc", "Music"),
    # (not "action-adventure game": that's the Action rule's, below)
    (r"visual novel|(?<!action-)(?<!action )adventure game|point-and-click|interactive fiction|otome|text adventure", "Adventure"),
    (r"dating sim|life simulation|raising|simulation|simulator|god game|business", "Simulation"),
    (r"interactive (movie|film)|full motion video", "Interactive Movie"),
    (r"educational", "Educational"),
    (r"maze", "Maze"),
    (r"party", "Party"),
    (r"action-adventure|action adventure|action game|metroidvania|stealth", "Action"),
]
_GENRES = [(re.compile(p), g) for p, g in GENRES]


def key(title: str) -> str:
    """A title for matching: accents and tags gone, romanized Japanese long vowels written one
    way (Makyō, Makyou and Makyo meet), "the" and spaces dropped."""
    t = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", t).replace("&", " and ")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    t = re.sub(r"\bthe\b", " ", t).replace("ou", "o").replace("uu", "u")
    return re.sub(r"\s+", "", t)


def best_genre(labels) -> str | None:
    """The library's genre for a game's Wikidata genres: the first rule any of them meets."""
    low = [l.lower() for l in labels]
    for rx, g in _GENRES:
        if any(rx.search(l) for l in low):
            return g
    return None


_resting: dict[str, float] = {}      # a service that said "too many": not asked again until then


def _query(q: str) -> list[dict]:
    import time
    for base in ENDPOINTS:
        if _resting.get(base, 0) > time.time():
            continue
        try:
            r = http().get(base + urllib.parse.quote(q), headers={"Accept": "application/sparql-results+json"}, timeout=120)
            if r.status_code == 200:
                return r.json()["results"]["bindings"]
            if r.status_code == 429:      # (its time to wait, or an hour: QLever's budget is an hour's)
                wait = r.headers.get("retry-after", "")
                _resting[base] = time.time() + (int(wait) if wait.isdigit() else 3600)
            log.info("wikidata %s: %s", base.split("/")[2], r.status_code)
        except Exception as e:      # (one mirror down: the other)
            log.info("wikidata %s: %s", base.split("/")[2], e)
    return []


def genres(system_id: str) -> dict[str, str]:
    """{title key: the library's genre} for a system's games on Wikidata. Wikidata's own genre
    labels are what's cached (a week), so a change to GENRES applies at once."""
    out: dict[str, str] = {}
    for k, labels in _labels(system_id).items():
        g = best_genre(labels)
        if g:
            out[k] = g
    return out


def _items(system_id: str) -> list[list[list[str]]]:
    """Every game Wikidata has for a system: [[its names], [its genre labels]] (cached a week).
    The names are what it was released as anywhere: Dragon's Curse on the TurboGrafx-16 is
    Wonder Boy III: The Dragon's Trap, and Adventure Island on the PC Engine."""
    system_id = _platform_key(system_id)         # (one query and cache for a system and its Japanese version)
    if not system_id:
        return []
    plats = PLATFORMS[system_id]

    def fetch():
        vals = " ".join("wd:" + p for p in plats)
        rows = _query(
            "PREFIX wd: <http://www.wikidata.org/entity/> PREFIX wdt: <http://www.wikidata.org/prop/direct/> "
            "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> PREFIX skos: <http://www.w3.org/2004/02/skos/core#> "
            f"SELECT ?g ?name ?gl WHERE {{ VALUES ?p {{ {vals} }} ?g wdt:P400 ?p. "
            "OPTIONAL { ?g wdt:P136 ?genre. ?genre rdfs:label ?gl. FILTER(LANG(?gl) = \"en\") } "
            "{ ?g rdfs:label ?name } UNION { ?g skos:altLabel ?name } UNION { ?g wdt:P1476 ?name } "
            "FILTER(LANG(?name) IN (\"en\", \"ja-latn\", \"mul\", \"en-gb\", \"en-us\")) }")
        if not rows:
            raise RuntimeError("no answer from Wikidata")     # (not cached: tried again next time)
        labels: dict[str, set] = {}
        names: dict[str, set] = {}
        for r in rows:
            g = r["g"]["value"]
            labels.setdefault(g, set())
            if "gl" in r:
                labels[g].add(r["gl"]["value"])
            names.setdefault(g, set()).add(r["name"]["value"])
        return [[sorted(ns), sorted(labels[g])] for g, ns in names.items()]

    return _cached(f"wikidata-items-{system_id}", fetch) or []


def _labels(system_id: str) -> dict[str, list[str]]:
    """{title key: Wikidata's genre labels} for a system's games."""
    out: dict[str, list[str]] = {}
    for names, labels in _items(system_id):
        if best_genre(labels):        # (a game with only themes is no use)
            for n in names:
                k = key(n)
                if len(k) >= 3:
                    out.setdefault(k, labels)
    return out


def other_names(system_id: str) -> dict[str, list[str]]:
    """{title key: every name of that game} for a system's games on Wikidata."""
    out: dict[str, list[str]] = {}
    for names, _ in _items(system_id):
        for n in names:
            k = key(n)
            if len(k) >= 3:
                out.setdefault(k, names)
    return out


def aka(names: list[str], title: str) -> str:
    """A game's other names, one a line: those that aren't its title (or its title before " - ")."""
    own = {key(title or ""), key((title or "").split(" - ")[0])}
    out, seen = [], set(own)
    for n in names:
        k = key(n)
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return "\n".join(out)


def fill_other_names() -> int:
    """Every game's other names (games.aka), for search: someone looking for Wonder Boy finds
    Dragon's Curse. Systems Wikidata couldn't be asked about yet keep what they have."""
    from . import db
    updates = []
    for sid in [r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games")]:
        if not _platform_key(sid):
            continue
        idx = other_names(sid)
        if not idx:
            continue
        for r in db.q("SELECT id, title, aka FROM games WHERE system_id=?", (sid,)):
            a = aka(_lookup(idx, r["title"]) or [], r["title"])
            if a != (r["aka"] or ""):
                updates.append((a, r["id"]))
    if updates:
        with db.tx() as c:
            c.executemany("UPDATE games SET aka=? WHERE id=?", updates)
    return len(updates)


def _lookup(idx: dict[str, str], title: str) -> str | None:
    """A game's genre in a system's index: by title, or by the title before " - "."""
    t = title or ""
    return idx.get(key(t)) or (idx.get(key(t.split(" - ")[0])) if " - " in t else None)


def fill_genres() -> int:
    """Games with no genre yet: Wikidata's, matched by title (or the title before " - ")."""
    from . import db
    updates = []
    for sid in [r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games WHERE genre IS NULL OR genre=''")]:
        if not _platform_key(sid):
            continue
        idx = genres(sid)
        if not idx:
            continue
        for r in db.q("SELECT id, title FROM games WHERE system_id=? AND (genre IS NULL OR genre='')", (sid,)):
            g = _lookup(idx, r["title"])
            if g:
                updates.append((g, r["id"]))
    if updates:
        with db.tx() as c:
            c.executemany("UPDATE games SET genre=? WHERE id=? AND (genre IS NULL OR genre='')", updates)
    return len(updates)


# libretro-database's genre for many games it knows nothing more about: on the Master System it
# files Phantasy Star (an RPG), R-Type and Fantasy Zone (shoot'em ups) under it
CATCHALL = "Action"


def refine_catchall(dry_run: bool = False) -> int | list[tuple[int, str, str]]:
    """Games with only the catch-all genre: Wikidata's for the same game on the same system, when
    it says something more specific (Phantasy Star: Role-playing). Runs after every metadata pass,
    which puts the catch-all back first, so the result is the same each time."""
    from . import db
    updates = []
    for sid in [r["system_id"] for r in db.q("SELECT DISTINCT system_id FROM games WHERE genre=?", (CATCHALL,))]:
        if not _platform_key(sid):
            continue
        idx = genres(sid)
        if not idx:
            continue
        for r in db.q("SELECT id, title FROM games WHERE system_id=? AND genre=?", (sid, CATCHALL)):
            g = _lookup(idx, r["title"])
            if g and g != CATCHALL:
                updates.append((g, r["id"], r["title"]))
    if dry_run:
        return [(i, t, g) for g, i, t in updates]
    if updates:
        with db.tx() as c:
            c.executemany("UPDATE games SET genre=? WHERE id=? AND genre=?", [(g, i, CATCHALL) for g, i, _ in updates])
    return len(updates)
