"""The story around a game: which systems it came out on (IGDB), where it
started, other versions in this library, and a few facts and port notes from
its Wikipedia article (text under CC BY-SA 4.0, always shown with a link).

IGDB data is cached per IGDB game (one row covers every version of it in the
library); Wikipedia per article. A background filler slowly looks up the
whole library, so the discovery shelves ("Ports you might not know existed",
"Arcade games that came home", "Hidden gems") have something to show.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse

import httpx

from . import db, igdb
from .ra import UA

log = logging.getLogger("rcade.gameinfo")

IGDB_TTL = 120 * 86400
WIKI_TTL = 60 * 86400
WIKI_API = "https://en.wikipedia.org/w/api.php"
ARCADE = 52

# IGDB platform id -> our system id (first system that claims it)
SYSTEM_OF: dict[int, str] = {}
for _sid, _plats in igdb.PLATFORMS.items():
    for _p in _plats:
        SYSTEM_OF.setdefault(_p, _sid)

FIELDS = ("fields name,slug,first_release_date,total_rating,total_rating_count,game_type,parent_game,version_parent,"
          "platforms.name,platforms.abbreviation,release_dates.platform,release_dates.y,release_dates.date,websites.url,websites.type;")


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS igdb_games (igdb_id INTEGER PRIMARY KEY, data TEXT NOT NULL, fetched_at INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS wiki_pages (url TEXT PRIMARY KEY, data TEXT, fetched_at INTEGER NOT NULL)")
    # "I played this before" (kind 'played') / "a childhood favourite" (kind 'loved'), even on other hardware
    c.execute("CREATE TABLE IF NOT EXISTS game_marks (user_id INTEGER NOT NULL, game_id INTEGER NOT NULL, kind TEXT NOT NULL,"
              " created_at INTEGER NOT NULL, PRIMARY KEY (user_id, game_id))")
    # player memories, shared by every version of a game (game_key = normalized title)
    c.execute("CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, game_id INTEGER NOT NULL,"
              " game_key TEXT NOT NULL, text TEXT NOT NULL, created_at INTEGER NOT NULL)")
    c.execute("CREATE INDEX IF NOT EXISTS memories_key ON memories(game_key, created_at)")


def key(title: str) -> str:
    """Same for every version of a game: 'MDK (USA)' on PS1 and 'MDK' on DOS."""
    return igdb._norm(igdb._search_title(title or ""))


# ------------------------------------------------------------------ IGDB

def _shape(r: dict) -> dict:
    """What we keep of an IGDB game: platforms with their first year, the
    origin (earliest release), rating and the Wikipedia link."""
    first: dict[int, tuple[int, int]] = {}   # platform -> (sort key: exact date, or the year's end; year)
    for d in r.get("release_dates") or []:
        p, y = d.get("platform"), d.get("y")
        if not p or not y:
            continue
        k = d.get("date") or int(time.mktime((y, 12, 31, 0, 0, 0, 0, 0, 0)))
        if p not in first or k < first[p][0]:
            first[p] = (k, y)
    plats = []
    for p in r.get("platforms") or []:
        f = first.get(p["id"])
        plats.append({"id": p["id"], "name": p.get("name") or "", "abbr": p.get("abbreviation") or "", "year": f[1] if f else None,
                      "at": f[0] if f else None, "system": SYSTEM_OF.get(p["id"])})
    plats.sort(key=lambda p: (p["at"] or 9e12, p["name"]))
    wiki = next((w["url"] for w in r.get("websites") or [] if w.get("type") == 3 and "en.wikipedia.org" in (w.get("url") or "")), None)
    return {"name": r.get("name"), "slug": r.get("slug"), "platforms": plats,
            "origin": plats[0] if plats and plats[0]["year"] else None,
            "rating": round(r["total_rating"]) if r.get("total_rating") else None,
            "rating_count": r.get("total_rating_count") or 0, "wiki": wiki}


PORT_TYPES = {11, 12}   # IGDB game_type: port, fork


def _merge(child: dict, parent: dict) -> dict:
    """A console port's own IGDB entry plus the original game it ports: the
    platform list and origin come from both, the rest prefers the original."""
    seen = {p["id"]: p for p in parent.get("platforms") or []}
    for p in child.get("platforms") or []:
        if p["id"] not in seen or (p.get("at") or 9e12) < (seen[p["id"]].get("at") or 9e12):
            seen[p["id"]] = p
    plats = sorted(seen.values(), key=lambda p: (p.get("at") or 9e12, p["name"]))
    return {**child, "platforms": plats, "origin": plats[0] if plats and plats[0].get("year") else None,
            "wiki": parent.get("wiki") or child.get("wiki"), "slug": child.get("slug") or parent.get("slug"),
            "rating": child.get("rating") or parent.get("rating"),
            "rating_count": max(child.get("rating_count") or 0, parent.get("rating_count") or 0)}


def _fetch_igdb(ids: list[int]) -> None:
    rows = igdb._query("games", f"{FIELDS} where id = ({','.join(map(str, ids))}); limit {len(ids)};")
    parent_of = {r["id"]: r.get("parent_game") or r.get("version_parent") for r in rows
                 if (r.get("game_type") in PORT_TYPES and r.get("parent_game")) or r.get("version_parent")}
    parents = {}
    if parent_of:
        pids = sorted(set(parent_of.values()))
        parents = {r["id"]: _shape(r) for r in igdb._query("games", f"{FIELDS} where id = ({','.join(map(str, pids))}); limit {len(pids)};")}
    now = int(time.time())
    for r in rows:
        d = _shape(r)
        par = parents.get(parent_of.get(r["id"]))
        if par:
            d = _merge(d, par)
        db.run("INSERT OR REPLACE INTO igdb_games(igdb_id, data, fetched_at) VALUES(?,?,?)", (r["id"], json.dumps(d), now))


def igdb_info(game: dict, fetch: bool = True) -> dict | None:
    """IGDB facts for one of our games (cached). fetch=False: cache only."""
    bt = db.q1("SELECT igdb_id FROM beat_times WHERE game_id=?", (game["id"],))
    if not bt and fetch:
        bt = igdb.cached(game)     # finds the IGDB match (and its times) once
    iid = bt and bt.get("igdb_id")
    if not iid:
        return None
    row = db.q1("SELECT data, fetched_at FROM igdb_games WHERE igdb_id=?", (iid,))
    if (not row or time.time() - row["fetched_at"] > IGDB_TTL) and fetch and igdb.creds():
        try:
            _fetch_igdb([iid])
            row = db.q1("SELECT data, fetched_at FROM igdb_games WHERE igdb_id=?", (iid,))
        except Exception as e:
            log.warning("IGDB details failed for %s: %s", game["title"], e)
    return json.loads(row["data"]) if row else None


# ------------------------------------------------------------------ Wikipedia

_http: httpx.Client | None = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(timeout=15, headers={"User-Agent": UA})
    return _http


PORT_HEAD = re.compile(r"\b(port|ports|version|versions|conversion|re-?release|remaster|edition|home release)\b", re.I)
FACT_HEAD = re.compile(r"\b(development|origins?|design|production|technology|meaning|legacy|trivia|title|name|"
                       r"sales|release|music|audio|soundtrack|history|background|concept)\b", re.I)
SKIP_HEAD = re.compile(r"\b(references|notes|external links|see also|further reading|reception|plot|story|gameplay|synopsis)\b", re.I)
FACT_WORDS = re.compile(r"\b(originally|first|only|named|inspired|meaning|stands for|record|sold|million|secret|cut|"
                        r"scrapped|unused|hidden|banned|rushed|weeks|months|nickname|based on|was going to|"
                        r"intended|earliest|last|never|reused|easter egg)\b", re.I)


def _sections(text: str) -> list[tuple[str, str]]:
    """(heading path, body) for every section of a plain-text extract."""
    out, path = [], ["Intro"]
    parts = re.split(r"\n(={2,} [^=\n]+ ={2,})\n", "\n" + text)
    out.append(("Intro", parts[0].strip()))
    for i in range(1, len(parts), 2):
        h = parts[i].strip("= ").strip()
        level = len(parts[i]) - len(parts[i].lstrip("="))
        path = path[: max(1, level - 1)] + [h]
        out.append((" › ".join(path[1:]) or h, parts[i + 1].strip()))
    return out


def _sentences(body: str) -> list[str]:
    body = re.sub(r"\s+", " ", body)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", body) if s.strip()]


def _trim(body: str, n: int) -> str:
    return " ".join(_sentences(body)[:n])


def _facts(secs: list[tuple[str, str]]) -> list[str]:
    """A few 'did you know' sentences: from development, legacy and the like,
    preferring ones with a number or a telling word, and not too long."""
    cands = []
    for head, body in secs:
        if head == "Intro" or SKIP_HEAD.search(head) or not FACT_HEAD.search(head):
            continue
        for i, s in enumerate(_sentences(body)):
            if not 70 <= len(s) <= 260 or s.count('"') > 2 or s.endswith(":") or re.match(r"^(He|She|They|It|This|These|That)\b", s):
                continue
            score = len(FACT_WORDS.findall(s)) * 2 + (1 if re.search(r"\d", s) else 0) - i * 0.1
            if score >= 2:
                cands.append((score, s))
    cands.sort(key=lambda c: -c[0])
    out: list[str] = []
    for _, s in cands:
        if all(s[:40] != o[:40] for o in out):
            out.append(s)
        if len(out) == 3:
            break
    return out


def wiki_info(url: str | None, fetch: bool = True) -> dict | None:
    if not url:
        return None
    row = db.q1("SELECT data, fetched_at FROM wiki_pages WHERE url=?", (url,))
    if row and time.time() - row["fetched_at"] < WIKI_TTL:
        return json.loads(row["data"]) if row["data"] else None
    if not fetch:
        return json.loads(row["data"]) if row and row["data"] else None
    title = urllib.parse.unquote(url.rsplit("/wiki/", 1)[-1]).replace("_", " ")
    try:
        r = _client().get(WIKI_API, params={"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                                             "titles": title, "format": "json", "formatversion": 2})
        r.raise_for_status()
        page = (r.json().get("query", {}).get("pages") or [{}])[0]
    except Exception as e:
        log.warning("Wikipedia fetch failed for %s: %s", url, e)
        return json.loads(row["data"]) if row and row["data"] else None
    data = None
    if page.get("extract"):
        secs = _sections(page["extract"])
        ports = []
        for head, body in secs:
            if PORT_HEAD.search(head.split(" › ")[-1]) and not SKIP_HEAD.search(head) and len(body) > 80:
                ports.append({"heading": head.split(" › ")[-1], "text": _trim(body, 4)})
        data = {"title": page.get("title"), "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote((page.get("title") or title).replace(" ", "_")),
                "facts": _facts(secs), "ports": ports[:4]}
    db.run("INSERT OR REPLACE INTO wiki_pages(url, data, fetched_at) VALUES(?,?,?)", (url, json.dumps(data) if data else None, int(time.time())))
    return data


# ------------------------------------------------------------------ library cross-reference

_lib: tuple[float, dict[str, list[dict]]] | None = None


def library_by_key() -> dict[str, list[dict]]:
    """Every main game in the library, grouped by key(title) (cached briefly)."""
    global _lib
    if _lib and time.time() - _lib[0] < 600:
        return _lib[1]
    m: dict[str, list[dict]] = {}
    for g in db.q("SELECT id, title, system_id, cover FROM games WHERE dup_of IS NULL"):
        m.setdefault(key(g["title"]), []).append(g)
    _lib = (time.time(), m)
    return m


def on_system(platform_id: int, system_id: str) -> bool:
    """IGDB platform = this system? (PC Engine CD and TurboGrafx CD are one
    console under two names, Neo Geo MVS is arcade hardware, and so on.)"""
    return platform_id in igdb.PLATFORMS.get(system_id, [])


def origin_note(game: dict, info: dict | None) -> str | None:
    """'Started out on DOS in 1997' when the game began somewhere else."""
    o = info and info.get("origin")
    if not o or on_system(o["id"], game["system_id"]):
        return None
    # an "origin" newer than the game itself is a re-release with the original's date missing
    try:
        own = int(str(game.get("year") or "")[:4])
    except ValueError:
        own = None
    from .systems import BY_ID
    sys_year = BY_ID[game["system_id"]].year if game["system_id"] in BY_ID else None
    if not o.get("year") or (own and o["year"] > own) or (sys_year and o["year"] > sys_year + 15):
        return None
    mine = [p for p in info["platforms"] if on_system(p["id"], game["system_id"])]
    if mine and mine[0].get("at") and o.get("at") and mine[0]["at"] - o["at"] < 30 * 86400:
        return None   # came out here within a month: a launch version, not a port
    name = "arcades" if o["id"] in igdb.PLATFORMS["arcade"] else o["name"].replace("PC (Microsoft Windows)", "Windows PC")
    return f"Started out {'in' if o['id'] in igdb.PLATFORMS['arcade'] else 'on'} {name} in {o['year']}"


# ------------------------------------------------------------------ background filler

_filler_started = False


def start_filler() -> None:
    """Look the library up on IGDB a little at a time (only when IGDB is set
    up): a few games a second at most, inside IGDB's rate limit."""
    global _filler_started
    if _filler_started:
        return
    _filler_started = True
    threading.Thread(target=_fill_loop, name="gameinfo-filler", daemon=True).start()


def _fill_loop() -> None:
    time.sleep(60)
    while True:
        try:
            did = _fill_once() if igdb.creds() else 0
        except Exception as e:
            log.warning("gameinfo filler: %s", e)
            did = 0
        time.sleep(0.5 if did else 600)


def _fill_once() -> int:
    # matched games without details, fetched 50 at a time as soon as there are 50
    # (or whatever is left once every game has been searched)
    ids = [r["igdb_id"] for r in db.q("SELECT DISTINCT b.igdb_id FROM beat_times b LEFT JOIN igdb_games i ON i.igdb_id=b.igdb_id"
                                       " WHERE b.igdb_id IS NOT NULL AND i.igdb_id IS NULL LIMIT 50")]
    g = db.q1("SELECT g.id, g.title, g.system_id FROM games g LEFT JOIN beat_times b ON b.game_id=g.id"
              " WHERE b.game_id IS NULL AND g.dup_of IS NULL AND g.cover IS NOT NULL ORDER BY g.id LIMIT 1")
    if ids and (len(ids) == 50 or not g):
        _fetch_igdb(ids)
        return len(ids)
    if g:   # a game never looked up: one IGDB search
        igdb.cached(g)
        return 1
    return 0


def cached_info_for(game_ids: list[int]) -> dict[int, dict]:
    """IGDB facts for many games at once, cache only (for shelves)."""
    if not game_ids:
        return {}
    ph = ",".join("?" * len(game_ids))
    rows = db.q(f"SELECT b.game_id, i.data FROM beat_times b JOIN igdb_games i ON i.igdb_id=b.igdb_id WHERE b.game_id IN ({ph})", tuple(game_ids))
    return {r["game_id"]: json.loads(r["data"]) for r in rows}
