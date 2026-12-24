"""Time to beat, from IGDB's official API (api-docs.igdb.com).

IGDB is free to use with a Twitch developer application: the admin enters its
Client ID and Client Secret in Settings › Site. We look a game up by title on
its platform, read its "time to beat" (hastily = main story, normally = main +
extras, completely = completionist, all in seconds) and cache the result per
game, so each game costs at most a few requests, once.
"""
from __future__ import annotations

import difflib
import logging
import re
import unicodedata
import threading
import time
import urllib.parse

import httpx

from . import db
from .ra import UA

log = logging.getLogger("rcade.igdb")

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
API = "https://api.igdb.com/v4/"
FOUND_TTL = 90 * 86400      # times change slowly
MISSING_TTL = 14 * 86400    # try again later: IGDB grows
MIN_COUNT = 3               # fewer submissions than this: not shown

# our system id -> IGDB platform ids
PLATFORMS = {
    "nes": [18, 99], "fds": [51], "snes": [19, 58], "n64": [4], "gb": [33], "gbc": [22], "gba": [24], "nds": [20],
    "vb": [87], "sg1000": [84], "sms": [64], "md": [29], "gg": [35], "segacd": [78], "32x": [30], "saturn": [32],
    "psx": [7], "psp": [38], "ps2": [8], "pce": [86], "tg16": [86], "pcecd": [150], "tgcd": [150], "sgx": [128],
    "pcfx": [274], "ngp": [119], "ngpc": [120], "ws": [57], "wsc": [123], "a2600": [59], "a5200": [66], "a7800": [60],
    "lynx": [61], "jaguar": [62], "coleco": [68], "3do": [50], "arcade": [52, 79, 80], "c64": [15], "vic20": [71],
    "plus4": [94], "amiga": [16], "dos": [13], "c128": [15], "pet": [90], "zxs": [26], "zx81": [373], "cpc": [25],
    "gc": [21], "wii": [5], "wiiu": [41], "dc": [23], "ps3": [9], "xbox": [11], "switch": [130],
}


def platforms(system_id: str) -> list[int]:
    """IGDB platforms of a system (Japan's own machines: their western system's, which list both)."""
    from .systems import by_system
    return by_system(PLATFORMS, system_id, [])


class NotConfigured(Exception):
    pass


_lock = threading.Lock()
_token: tuple[str, float] | None = None   # (access token, expiry)
_last = 0.0                               # time of the last API request (IGDB allows 4 a second)
_http: httpx.Client | None = None


def creds() -> tuple[str, str] | None:
    c = db.get_setting("igdb", {}) or {}
    cid, sec = (c.get("client_id") or "").strip(), (c.get("client_secret") or "").strip()
    return (cid, sec) if cid and sec else None


def reset() -> None:
    """Forget the token (credentials changed)."""
    global _token
    _token = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(timeout=15, headers={"User-Agent": UA})
    return _http


def _auth(cid: str, sec: str) -> str:
    global _token
    if _token and _token[1] > time.time() + 60:
        return _token[0]
    r = _client().post(TOKEN_URL, params={"client_id": cid, "client_secret": sec, "grant_type": "client_credentials"})
    if r.status_code in (400, 401, 403):
        raise NotConfigured("IGDB rejected the Client ID / Secret")
    r.raise_for_status()
    j = r.json()
    _token = (j["access_token"], time.time() + int(j.get("expires_in", 3600)))
    return _token[0]


def _query(endpoint: str, body: str) -> list[dict]:
    global _last, _token
    c = creds()
    if not c:
        raise NotConfigured("IGDB isn't set up")
    with _lock:
        for attempt in range(2):
            wait = _last + 0.3 - time.time()
            if wait > 0:
                time.sleep(wait)
            tok = _auth(*c)
            _last = time.time()
            r = _client().post(API + endpoint, content=body,
                               headers={"Client-ID": c[0], "Authorization": f"Bearer {tok}", "Accept": "application/json"})
            if r.status_code == 401 and attempt == 0:
                _token = None   # expired early: get a new one and retry once
                continue
            if r.status_code == 429 and attempt == 0:
                time.sleep(1.0)
                continue
            r.raise_for_status()
            return r.json()
    return []


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()   # Pokémon -> Pokemon
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", s.lower())          # (USA), [!] and the like
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", s)


def _search_title(title: str) -> str:
    # libretro names write subtitles as "Title - Subtitle"; "The Legend of Zelda, The" style is handled too
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    t = re.sub(r"^(.*), (The|A|An)\b", r"\2 \1", t)
    return t.replace(" - ", ": ").replace('"', "").strip()


def _match(title: str, rows: list[dict]) -> dict | None:
    """The closest name; among equally close ones (remakes and re-releases
    share names) the earliest release, which is the one a ROM is."""
    want = _norm(_search_title(title))
    best, key = None, None
    for r in rows:
        names = [r.get("name", "")] + [a.get("name", "") for a in r.get("alternative_names") or []]
        s = round(max(difflib.SequenceMatcher(None, want, _norm(n)).ratio() for n in names), 3)
        k = (s, -(r.get("first_release_date") or 4e9))
        if key is None or k > key:
            best, key = r, k
    return best if key and key[0] >= 0.75 else None


def _times(ids: list[int]) -> dict | None:
    ids = [i for i in ids if i]
    if not ids:
        return None
    rows = _query("game_time_to_beats", f"fields game_id,hastily,normally,completely,count; where game_id = ({','.join(map(str, ids))}); limit 10;")
    rows = [r for r in rows if r.get("hastily") or r.get("normally") or r.get("completely")]
    if not rows:
        return None
    rows.sort(key=lambda r: ids.index(r["game_id"]) if r.get("game_id") in ids else 99)
    return rows[0]


def lookup(system_id: str, title: str) -> dict | None:
    """IGDB game + its time to beat, or None when IGDB has no match."""
    q = _search_title(title)
    fields = "fields id,name,slug,version_parent,first_release_date,alternative_names.name;"
    plats = platforms(system_id)
    rows = []
    if plats:
        rows = _query("games", f'search "{q}"; {fields} where platforms = ({",".join(map(str, plats))}); limit 25;')
    game = _match(title, rows)
    if not game:   # listed without this platform (or under another): any platform, exact names only
        rows = _query("games", f'search "{q}"; {fields} limit 25;')
        game = _match(title, rows)
    if not game:
        return None
    t = _times([game["id"], game.get("version_parent")])
    return {"igdb_id": game["id"], "igdb_name": game.get("name"), "igdb_slug": game.get("slug"),
            "main": (t or {}).get("hastily"), "extra": (t or {}).get("normally"),
            "complete": (t or {}).get("completely"), "count": (t or {}).get("count")}


def cover(system_id: str, title: str) -> bytes | None:
    """A game's cover from IGDB (for games the libretro thumbnails have no box for), or None.
    Matched as lookup() matches: this system's platforms first, then exact names anywhere."""
    if not creds():
        return None
    q = _search_title(title)
    fields = "fields id,name,first_release_date,alternative_names.name,cover.image_id;"
    plats = platforms(system_id)
    game = None
    if plats:
        game = _match(title, _query("games", f'search "{q}"; {fields} where platforms = ({",".join(map(str, plats))}); limit 25;'))
    if not game:
        game = _match(title, _query("games", f'search "{q}"; {fields} limit 25;'))
    image = ((game or {}).get("cover") or {}).get("image_id")
    if not image:
        return None
    r = _client().get(f"https://images.igdb.com/igdb/image/upload/t_cover_big_2x/{image}.jpg")
    return r.content if r.status_code == 200 and r.content else None


def hltb_url(title: str) -> str:
    return "https://howlongtobeat.com/?q=" + urllib.parse.quote(_search_title(title))


def cached(game: dict) -> dict | None:
    """IGDB's row for one of our games (cached; see beat.py), or None when IGDB
    isn't set up or can't be reached and nothing is cached."""
    row = db.q1("SELECT * FROM beat_times WHERE game_id=?", (game["id"],))
    now = int(time.time())
    if row and now - row["fetched_at"] < (FOUND_TTL if row["igdb_id"] else MISSING_TTL):
        return dict(row)
    if not creds():
        return dict(row) if row else None
    try:
        found = lookup(game["system_id"], game["title"]) or {}
    except Exception as e:
        log.warning("IGDB lookup failed for %s: %s", game["title"], e)
        return dict(row) if row else None
    data = {"game_id": game["id"], "igdb_id": found.get("igdb_id"), "igdb_name": found.get("igdb_name"),
            "igdb_slug": found.get("igdb_slug"), "main": found.get("main"), "extra": found.get("extra"),
            "complete": found.get("complete"), "count": found.get("count"), "fetched_at": now}
    db.run("INSERT OR REPLACE INTO beat_times(game_id, igdb_id, igdb_name, igdb_slug, main, extra, complete, count, fetched_at)"
           " VALUES(:game_id,:igdb_id,:igdb_name,:igdb_slug,:main,:extra,:complete,:count,:fetched_at)", data)
    return data


def trusted(data: dict | None) -> dict | None:
    """IGDB's retro times rest on a handful of submissions and are often off
    (36 hours for Crash Bandicoot): used only when there are a few and they're
    in a sensible order."""
    if not data or not data.get("igdb_id"):
        return None
    vals = [v for v in (data.get("main"), data.get("extra"), data.get("complete")) if v]
    if not vals or (data.get("count") or 0) < MIN_COUNT or vals != sorted(vals):
        return None
    return data
