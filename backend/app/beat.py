"""How long a game takes to beat, for the game card.

Sources, best first (each tile takes the first one that has it):
  - RetroAchievements (official API, API_GetGameProgression): median time to
    beat the game and to master it, from players' tracked play sessions.
    Needs a RetroAchievements web API key: the viewer's own (Settings › Account)
    or the site's (Settings › Site).
  - IGDB time to beat (igdb.py), only when its numbers look trustworthy.
Plus always a link to HowLongToBeat's search (it has no public API).
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
import time

from . import db, igdb, ra

log = logging.getLogger("rcade.beat")

RA_TTL = 30 * 86400        # medians move slowly; RetroAchievements asks apps to cache
RA_MISS_TTL = 7 * 86400    # no set / no match: look again in a week (its game list is cached a week too)
RA_MIN = 5                 # fewer players than this: not shown


def ra_creds(user_id: int) -> tuple[str, str] | None:
    c = ra.creds(user_id)
    if c:
        return c
    s = db.get_setting("ra_site", {}) or {}
    if s.get("username") and s.get("key"):
        return s["username"], s["key"]
    return None


ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}   # not X: Mega Man X


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()   # Pokémon -> Pokemon
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", s.lower()).replace("&", "and")
    s = re.sub(r"^the\s+|,\s*the\b", " ", s)                                  # "The X" = "X, The" = "X"
    s = re.sub(r"\b(ii|iii|iv|v|vi|vii|viii|ix)\b", lambda m: ROMAN[m.group(1)], s)   # Castlevania II = 2
    return re.sub(r"[^a-z0-9]+", "", s)


_title_maps: dict[int, tuple[float, dict[str, int]]] = {}


def _title_map(console: int, index: dict) -> dict[str, int]:
    """{normalized title: RA game id} for one console; each " | " alternate name counts."""
    hit = _title_maps.get(console)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    out: dict[str, int] = {}
    for info in index.values():
        t = info.get("title") or ""
        if "~" in t or "[Subset" in t:   # hacks, homebrew, prototypes and bonus sets
            continue
        for part in t.split(" | "):
            out.setdefault(_norm(part), info["id"])
    _title_maps[console] = (time.time(), out)
    return out


def _ra_game_id(game: dict, c: tuple[str, str], hasher=None) -> int | None:
    console = ra.CONSOLE.get(game["system_id"])
    if console is None:
        return None
    index = ra.hash_index(console, *c)   # cached a week
    h = (game.get("ra_hash") or "").lower()
    if h in index:
        return index[h]["id"]
    # by title: RetroAchievements names games much like the No-Intro sets we use
    rid = _title_map(console, index).get(_norm(igdb._search_title(game["title"])))
    if rid:
        return rid
    # last: the ROM's own hash (cartridges; reads the file, like the achievements panel)
    if not h and hasher:
        h = (hasher() or "").lower()
        if h in index:
            return index[h]["id"]
    return None


def _ra_progress(game: dict, c: tuple[str, str] | None, hasher=None) -> dict | None:
    row = db.q1("SELECT * FROM ra_progress WHERE game_id=?", (game["id"],))
    now = int(time.time())
    if row and now - row["fetched_at"] < (RA_TTL if row["ra_id"] else RA_MISS_TTL):
        return json.loads(row["data"]) if row["data"] else None
    if not c:
        return json.loads(row["data"]) if row and row["data"] else None
    try:
        rid = _ra_game_id(game, c, hasher)
        data = None
        if rid:
            p = ra.api("API_GetGameProgression.php", *c, i=rid)
            data = {k: p.get(k) for k in ("ID", "Title", "NumDistinctPlayers",
                                          "TimesUsedInBeatMedian", "TimesUsedInHardcoreBeatMedian", "MedianTimeToBeat", "MedianTimeToBeatHardcore",
                                          "TimesUsedInCompletionMedian", "TimesUsedInMasteryMedian", "MedianTimeToComplete", "MedianTimeToMaster")}
    except Exception as e:
        log.warning("RetroAchievements times failed for %s: %s", game["title"], e)
        return json.loads(row["data"]) if row and row["data"] else None
    db.run("INSERT OR REPLACE INTO ra_progress(game_id, ra_id, data, fetched_at) VALUES(?,?,?,?)",
           (game["id"], rid, json.dumps(data) if data else None, now))
    return data


def _best(p: dict, pairs) -> tuple[int, int] | None:
    """(seconds, players) from the median with the most players behind it."""
    opts = [(p.get(t) or 0, p.get(n) or 0) for t, n in pairs]
    opts = [o for o in opts if o[0] and o[1] >= RA_MIN]
    return max(opts, key=lambda o: o[1]) if opts else None


def beat_times(game: dict, user_id: int, hasher=None) -> dict:
    out = {"hltb_url": igdb.hltb_url(game["title"])}
    tiles: dict[str, dict] = {}
    p = _ra_progress(game, ra_creds(user_id), hasher)
    if p:
        b = _best(p, [("MedianTimeToBeat", "TimesUsedInBeatMedian"), ("MedianTimeToBeatHardcore", "TimesUsedInHardcoreBeatMedian")])
        m = _best(p, [("MedianTimeToComplete", "TimesUsedInCompletionMedian"), ("MedianTimeToMaster", "TimesUsedInMasteryMedian")])
        ra_url = f"https://retroachievements.org/game/{p['ID']}"
        if b:
            tiles["main"] = {"sec": b[0], "players": b[1], "src": "ra", "url": ra_url}
        if m and (not b or m[0] >= b[0]):
            tiles["complete"] = {"sec": m[0], "players": m[1], "src": "ra", "url": ra_url, "note": "all achievements"}
    ig = igdb.trusted(igdb.cached(game))
    if ig:
        url = f"https://www.igdb.com/games/{ig['igdb_slug']}" if ig.get("igdb_slug") else None
        for k in ("main", "extra", "complete"):
            if ig.get(k) and k not in tiles:
                tiles[k] = {"sec": ig[k], "players": ig.get("count"), "src": "igdb", "url": url}
    # mixed sources can disagree: main + extra must sit between the other two
    e = tiles.get("extra")
    if e and ((tiles.get("main") and e["sec"] < tiles["main"]["sec"]) or (tiles.get("complete") and e["sec"] > tiles["complete"]["sec"])):
        del tiles["extra"]
    if not tiles:
        return {**out, "status": "no_times"}
    return {**out, "status": "ok", "tiles": tiles}
