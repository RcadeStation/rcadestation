"""Genre, players, hardware and series for arcade games, from FBNeo's own
driver list (fbneo_meta.json, made by cores/tools/fbneo_meta.py from the
FBNeo source we build). Shown as the arcade page's category bubbles."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from . import db

# FBNeo genre flag -> our genre text, most telling first (a game can have several)
GENRES = [
    ("VSFIGHT", "Fighting"), ("SCRFIGHT", "Beat 'em Up"), ("RUNGUN", "Run and Gun"),
    ("VERSHOOT", "Shoot 'em Up"), ("HORSHOOT", "Shoot 'em Up"), ("SHOOT", "Shooter"), ("MULTISHOOT", "Shooter"),
    ("PLATFORM", "Platform"), ("RACING", "Racing"), ("SPORTSFOOTBALL", "Sports"), ("SPORTSMISC", "Sports"),
    ("PUZZLE", "Puzzle"), ("QUIZ", "Quiz"), ("MAHJONG", "Card & Board"), ("CARD", "Card & Board"), ("BOARD", "Card & Board"),
    ("CASINO", "Card & Board"), ("PINBALL", "Pinball"), ("RPG", "Role-Playing"), ("ADV", "Adventure"), ("STRATEGY", "Strategy"),
    ("SIM", "Simulation"), ("MINIGAMES", "Party"), ("MAZE", "Maze"), ("BREAKOUT", "Action"), ("BALLPADDLE", "Action"),
    ("ACTION", "Action"),
]
SERIES = {
    "SF": "Street Fighter", "KOF": "King of Fighters", "FATFURY": "Fatal Fury", "SAMSHO": "Samurai Shodown",
    "MSLUG": "Metal Slug", "DSTLK": "Darkstalkers", "DONPACHI": "DonPachi", "19XX": "19XX", "SONICWI": "Sonic Wings",
    "PWRINST": "Power Instinct", "SONIC": "Sonic", "MAHOU": "Mahou Daisakusen",
}
# makers, by how they're usually known (FBNeo spells them many ways)
MAKERS = ["Capcom", "Konami", "Sega", "Namco", "Taito", "Irem", "Data East", "Atari", "Cave", "Toaplan", "Psikyo",
          "Williams", "Midway", "Technos", "Banpresto", "Jaleco", "Nintendo", "Tecmo", "Kaneko", "SNK", "Raizing",
          "NMK", "Mitchell", "Nichibutsu", "IGS", "Video System", "Gaelco", "Seta", "Visco", "Gottlieb", "Stern"]
# The arcade games almost everyone knows, by romset (a few alternates each, so
# whichever version a library has counts). Shown as "Arcade Legends".
LEGENDS = """
pacman puckman mspacman galaga galaxian dkong dkongjr dkong3 frogger digdug centiped millpede defender robotron
joust qbert tempest asteroid astdelux missile invaders sinvader berzerk phoenix scramble 1942 1943 bublbobl
gauntlet paperboy outrun sharrier hangon aburner2 xevious pengo popeye kungfum punchout rtype nemesis gradius
contra rygar gng ghouls commando tapper btime elevator circusc timeplt mpatrol zaxxon ddragon renegade
pacland rallyx polepos trackfld kchamp bombjack arkanoid qix rampage smashtv sinistar
ffight goldnaxe altbeast shinobi wboy baddudes toki rastan tmnt tmnt2 simpsons xmen ssriders nbajam
sf2 sf2ce sf2hf ssf2t sfa3 sfiii3 mk mk2 mvsc xmvsf msh kof98 kof2002 garou samsho2 mslug mslugx mslug3
dino punisher captcomm wof aliens strider 1944 19xx ddonpach batsugun truxton raiden pbobblen tetris columns
""".split()
_LEGEND_RANK = {r: i + 1 for i, r in enumerate(LEGENDS)}
META_VERSION = 2          # bump to refill every arcade game after changing this file

_ALIAS = {"Tehkan": "Tecmo", "Eighting": "Raizing", "Bally Midway": "Midway"}


@lru_cache(maxsize=1)
def _meta() -> dict:
    try:
        return json.loads((Path(__file__).parent / "fbneo_meta.json").read_text())
    except (OSError, ValueError):
        return {}


def hardware(board: str, maker: str) -> str:
    """The famous boards by name; everything else by who made it."""
    b = board.replace(" ", "").upper()
    if b.startswith("NEOGEO"):
        return "Neo Geo"
    for k, label in (("CPS1", "CPS-1"), ("CPS2", "CPS-2"), ("CPS-3", "CPS-3"), ("CPS3", "CPS-3")):
        if b.startswith(k.replace(" ", "")):
            return label
    primary = re.split(r"\s*[(/]", maker)[0].strip()
    for alias, name in _ALIAS.items():
        if alias.lower() in maker.lower():
            return name
    for m in MAKERS:
        if m.lower() in primary.lower():
            return m
    return primary or "Other"


def fields(romset: str) -> dict:
    """Columns to set for an arcade romset (empty if FBNeo doesn't know it)."""
    e = _meta().get(romset.lower())
    if not e:
        return {}
    board, players, genres, series, maker = (e + [""])[:5]
    out = {"board": hardware(board, maker)}
    g = next((text for flag, text in GENRES if flag in genres), None)
    if g:
        out["genre"] = g
    if players:
        out["players"] = str(players)
    s = next((SERIES[x] for x in series if x in SERIES), None)
    if s:
        out["series"] = s
    out["famous"] = _LEGEND_RANK.get(romset.lower())
    return out


def backfill(force: bool = False) -> int:
    """Fill in arcade games that don't have it yet (or all, with force or a
    newer META_VERSION)."""
    if (db.get_setting("arcade_meta_version", 0) or 0) < META_VERSION:
        force = True
        db.set_setting("arcade_meta_version", META_VERSION)
    rows = db.q("SELECT id, file_name FROM games WHERE system_id='arcade'" + ("" if force else " AND board IS NULL"))
    n = 0
    for r in rows:
        upd = fields(str(r["file_name"]).rsplit(".", 1)[0])
        if upd:
            db.run(f"UPDATE games SET {', '.join(f'{k}=?' for k in upd)} WHERE id=?", (*upd.values(), r["id"]))
            n += 1
    return n
