"""How complete each system's library is, against the full list of official
releases for the system's home region (No-Intro / Redump DATs from
libretro-database, the same source the scraper uses for metadata).

"Official" means retail releases: betas, prototypes, demos, kiosk/promo
builds, unlicensed and pirate carts, homebrew ("aftermarket"), digital-only
re-releases and later collections are left out. Revisions and multi-region
dumps of the same game count once, by title.

Japan's own machines (the Super Famicom of the Super Nintendo, systems.py
variant_of) share their western system's list: each is measured against
Japan's own releases on it, the western system against North America's.
"""
from __future__ import annotations

import re
import urllib.parse

from . import db
from .names import norm
from .scraper import RAW_DB, _cached, http
from .systems import BY_ID, base_id

# The region whose releases a system's library is measured against. Systems
# that were only sold in Japan use Japan; everything else uses North America.
# (Japan's own machines: Japan, see _home.)
HOME_REGION = {"pce": "Japan", "pcecd": "Japan", "fds": "Japan", "sg1000": "Japan", "sgx": "Japan", "pcfx": "Japan", "ws": "Japan", "wsc": "Japan", "ngp": "Japan"}
REGION_NAME = {"USA": "North American", "Japan": "Japanese"}
# no meaningful release list (arcade boards, home computers)
SKIP = {"arcade", "c64", "vic20", "plus4", "amiga", "ps2", "c128", "pet", "zxs", "zx81", "cpc",
        "ps3", "gc", "wii", "wiiu", "dc", "xbox"}   # (desktop-app systems: lists to check first)

_EXCLUDE = re.compile(
    r"\((?:[^)]*\b(?:Beta|Proto|Demo|Sample|Unl|Pirate|Kiosk|Promo|Program|Aftermarket|Homebrew|Test|Debug|Competition|BIOS|"
    r"Enhancement Chip|Sega Channel|Virtual Console|Switch Online|Collection|Evercade|Steam|GameCube|Wii|Mini|Digital|Hack|"
    r"Alt|Arcade)\b[^)]*)\)", re.I)
# demo and sampler discs that Redump names without a "(Demo)" tag
_DEMO_NAME = re.compile(r"\b(?:Demo (?:CD|Disc|Disk)|Sampler|Service Disc|Demo Disc|Playable Preview|Taster|Jampack|PlayStation Underground|Kiosk|Promotion|Pizza Hut|Collector's CD|PlayStation Picks|Boot Disc|Killer Demos|Wherever, Whenever)\b", re.I)
_BLOCK = re.compile(r"^game \((.*?)^\)", re.M | re.S)
_NAME = re.compile(r'^\s*name "(.*)"\s*$', re.M)
_ROM = re.compile(r'rom \( name "([^"]*)"')


def _base(name: str) -> str:
    return re.sub(r"\s*[\(\[].*$", "", name).strip()


def _key(title: str) -> str:
    """The match key of a title. Titles in other scripts (Greek, Cyrillic,
    Hebrew) have no ASCII left after norm(): they use their own
    lower-cased text, so each stays a title of its own."""
    return norm(title) or re.sub(r"\s+", " ", title).strip().lower()


# words a library's names drop or add freely: "Princess Tomato in (the) Salad
# Kingdom", "Wheel of Fortune (Featuring Vanna White)" stays apart by its other words
_FILLER = {"the", "in", "featuring"}


def _keys(title: str) -> set[str]:
    """Match keys for a title, spaces and filler words ignored ("3-D WorldRunner"
    is "3D World Runner"): the whole title; tagged "^", its main part (before
    " - "); tagged "~", its subtitle. Also each of these without a maker's name in
    front ("Hudson's Adventure Island"). How they may meet: see _owned."""
    t = re.sub(r"\bAD&D\b", "Advanced Dungeons & Dragons", title)
    t = re.sub(r"\bBros\b\.?", "Brothers", t)
    t = re.sub(r"^(.*), (L'|Le|La|Les|Der|Die|Das)\s*$", r"\2\1", t)   # "Empereur, L'"
    names = [t]
    # the maker's name in front, when two words (or one long one) are left
    owner = re.match(r"^[\w.]+(?: [\w.]+)?'s (.+)$", t)
    if owner and (" " in owner.group(1).strip() or len(owner.group(1)) >= 8):
        names.append(owner.group(1))
    out = set()
    for n in names:
        main, _, sub = n.partition(" - ")
        for tag, part in (("", n), ("^", main), ("~", sub)):
            k = _squash(part)
            if k and (tag != "^" or sub):
                out.add(tag + k)
    return out


def _squash(part: str) -> str:
    return "".join(w for w in _key(part).split() if w not in _FILLER)


_ROMLINE = re.compile(r'rom \( name "([^"]*)" size (\d+)[^)]*?\bsha1 ([0-9A-Fa-f]{40})')


def _japans_own(system_id: str) -> bool:
    """Japan's own machine of a western system (the Super Famicom)."""
    return base_id(system_id) != system_id


def _home(system_id: str) -> str:
    return "Japan" if _japans_own(system_id) else HOME_REGION.get(system_id, "USA")


def _in_region(system_id: str, name: str) -> bool:
    """Is this dump ("Game (USA, Europe) (Rev 1)") from the region the system is measured against?"""
    # Japan's own machine: Japan's own releases (a World or USA cartridge is the western system's)
    if _japans_own(system_id):
        return bool(re.match(r"^\((?![^)]*\b(?:USA|World)\b)[^)]*\bJapan\b[^)]*\)", name[len(_base(name)):].strip()))
    return bool(re.match(rf"^\((?:[^)]*\b(?:{_home(system_id)}|World)\b[^)]*)\)", name[len(_base(name)):].strip()))


def _entries(system_id: str) -> list[tuple[str, list[tuple[str, int, str]]]] | None:
    """The official home-region releases as (title, [(rom file name, size, sha1)]),
    or None if there's no list for this system."""
    s = BY_ID.get(system_id)
    if not s or base_id(system_id) in SKIP or not s.thumbs:
        return None
    text = _dat_text(s)
    if not text:
        return None
    out = []
    for blk in _BLOCK.findall(text):
        m = _NAME.search(blk)
        if not m:
            continue
        name = m.group(1)
        if not _in_region(system_id, name):
            continue
        if _EXCLUDE.search(name) or _DEMO_NAME.search(name) or _EXCLUDE.search(" ".join(_ROM.findall(blk))):
            continue
        out.append((_base(name), [(n, int(sz), h.lower()) for n, sz, h in _ROMLINE.findall(blk)]))
    return out or None


def _dat_text(s) -> str:
    def fetch():
        for folder in ("no-intro", "redump"):
            r = http().get(RAW_DB + "metadat/" + folder + "/" + urllib.parse.quote(s.thumbs) + ".dat")
            if r.status_code == 200:
                return r.text
        return ""
    return _cached(f"dat-{s.thumbs}", fetch) or ""


def releases(system_id: str) -> dict[str, str] | None:
    """{match key: title} of the official home-region releases, or None if there's no
    list for this system."""
    ent = _entries(system_id)
    if not ent:
        return None
    out: dict[str, str] = {}
    for title, _ in ent:
        out.setdefault(norm(title), title)
    return out or None


def release_files(system_id: str, title: str) -> list[tuple[str, int, str]]:
    """Every known good single-file dump (name, size, sha1) of a release, by its title."""
    key = norm(title)
    return [r for t, roms in _entries(system_id) or [] if norm(t) == key and len(roms) == 1 for r in roms]


def release_dumps(system_id: str, title: str) -> list[tuple[str, list[tuple[str, int, str]]]]:
    """Every known good dump of a release, any number of files (a disc's cue
    sheet and tracks), as (dump name, [(file name, size, sha1)])."""
    key = norm(title)
    s = BY_ID.get(system_id)
    text = _dat_text(s) if s and s.thumbs else ""
    out = []
    for blk in _BLOCK.findall(text or ""):
        m = _NAME.search(blk)
        if m and norm(_base(m.group(1))) == key and _in_region(system_id, m.group(1)):
            out.append((m.group(1), [(n, int(sz), h.lower()) for n, sz, h in _ROMLINE.findall(blk)]))
    return out


def is_missing(system_id: str, title: str) -> bool:
    """On the system's release list and not in the library."""
    rel = releases(system_id) or {}
    if _key(title) in rel:
        return not _owned(rel[_key(title)], _library_keys(system_id))
    return False


def _owned(title: str, have: set[str]) -> bool:
    """Does the library (keys from _library_keys) hold this release? Its whole name
    matches a game's whole name or main part ("Abadox" is "Abadox - The Deadly Inner
    War"); its main part matches only a game's whole name, so "Power Rangers - Time
    Force" isn't "Power Rangers - Lightspeed Rescue". A subtitle matches a game named
    after it alone ("Fisher-Price - Perfect Fit" is "Perfect Fit") or, when long,
    another game's subtitle ("Digger T. Rock - The Legend of the Lost City")."""
    for k in _keys(title):
        tag, body = (k[0], k[1:]) if k[0] in "^~" else ("", k)
        if tag == "" and (body in have or "^" + body in have):
            return True
        if tag == "^" and body in have:
            return True
        if tag == "~" and ((len(body) >= 8 and body in have) or (len(body) >= 15 and k in have)):
            return True
    return False


def _library_keys(system_id: str) -> set[str]:
    """Match keys of the system's games. Japan's own machine (the Super Famicom) also
    counts the Japanese games still kept with its western system's (in an SNES folder)."""
    keys = set()
    if _japans_own(system_id):
        rows = db.q("SELECT title, matched_name FROM games WHERE system_id=? OR (system_id=? AND region LIKE '%Japan%')",
                    (system_id, base_id(system_id)))
    else:
        rows = db.q("SELECT title, matched_name FROM games WHERE system_id=?", (system_id,))
    for row in rows:
        # "Bare Knuckle ~ Streets of Rage": any of the alternate names may match
        names = str(row["title"]).split("~")
        # and the database name the game was matched to ("The 3-D Battles of World
        # Runner" is "3-D WorldRunner"; TOSEC writes "Addams Family, The: ...")
        if row["matched_name"]:
            names.append(_base(row["matched_name"]).replace(": ", " - "))
        for part in names:
            keys |= _keys(part.strip())
    return keys


def completeness(system_id: str, with_missing: bool = False) -> dict | None:
    rel = releases(system_id)
    if not rel:
        return None
    have = _library_keys(system_id)
    owned = sum(1 for t in rel.values() if _owned(t, have))
    region = _home(system_id)
    out = {"region": region, "region_name": REGION_NAME.get(region, region), "total": len(rel), "owned": owned,
           "percent": round(100 * owned / len(rel), 1)}
    if with_missing:
        out["missing"] = sorted((t for t in rel.values() if not _owned(t, have)), key=lambda t: norm(t))
    return out
