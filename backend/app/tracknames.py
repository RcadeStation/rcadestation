"""Track names for ripped soundtracks, the way No-Intro/Redump DATs name ROMs: a list keyed by the
cartridge's checksum (SHA-1, as a ROM database has it) and the song's command number. The same dump
asked for the same command plays the same song on every server, while the VGM data itself changes
whenever the ripper improves, so the stream's own hash would make a poor key.

Two lists: the one that ships with RcadeStation (ripper/tracknames.json, versioned, grown from names
people chose to contribute) and this server's own (soundtest/tracknames-local.json), which learns every
name a curator approves here. Names only ever come from a person's approved choice, never from
someone else's rip packs. A song's length and loop are a sanity check: a different length means a
different song under that number (another request byte, another driver), and the name is left out.

Room for more sources later (an API a soundtrack archive offers, with its permission) through lookup().
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from .config import DATA_DIR

BUNDLED = Path(__file__).parent / "ripper" / "tracknames.json"
LOCAL = DATA_DIR / "soundtest" / "tracknames-local.json"
_lock = threading.Lock()
_PLACEHOLDER = re.compile(r"^track \d+$", re.I)


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text())
        if isinstance(d.get("games"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "games": {}}


def _close(a, b, tol=0.03) -> bool:
    if not a or not b:
        return True                 # (nothing to compare: no loop on one side)
    return abs(a - b) <= tol * max(a, b) + 0.1


def key_of(rip: dict) -> str | None:
    """A cartridge: its SHA-1. An arcade game: its MAME set name (as stable an id as a checksum)."""
    rom = rip.get("rom") or {}
    if rom.get("sha1"):
        return rom["sha1"]
    from .soundrip import PROFILES
    consoles = {p["name"] for p in PROFILES.values() if p.get("cart")}
    if rip.get("set") and rip.get("board") and rip["board"] not in consoles:
        return "mame:" + rip["set"].lower()
    return None


def learn(rip: dict, titles: dict[str, str], order: list[str] | None = None) -> int:
    """A curator approved these names (file -> title) for this rip: remember them for this cartridge."""
    rom = rip.get("rom") or {}
    key = key_of(rip)
    if not key:
        return 0
    by_file = {t["file"]: t for t in rip.get("tracks", [])}
    with _lock:
        d = _read(LOCAL)
        e = d["games"].setdefault(key, {})
        e.update({"crc32": rom.get("crc32"), "size": rom.get("size"), "set": rip.get("set"), "board": rip.get("board")})
        if rip.get("request"):
            e["request"] = rip["request"]
        tr = e.setdefault("tracks", {})
        n = 0
        for f, title in titles.items():
            t = by_file.get(f)
            if not t or not title.strip() or _PLACEHOLDER.match(title.strip()):
                continue
            tr[f"{t['cmd']:02x}"] = {"name": title.strip(), "length_s": t.get("length_s"), "loop_s": t.get("loop_s"),
                                     **({"pos": order.index(f)} if order and f in order else {})}
            n += 1
        e["updated"] = int(time.time())
        LOCAL.parent.mkdir(parents=True, exist_ok=True)
        tmp = LOCAL.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False))
        tmp.replace(LOCAL)
    return n


def lookup(rip: dict) -> dict[str, dict]:
    """file -> {"title", "pos"?} for the songs of this rip the lists know (this server's first)."""
    rom = rip.get("rom") or {}
    key = key_of(rip)
    if not key and not rom.get("crc32"):
        return {}
    out: dict[str, dict] = {}
    for d in (_read(LOCAL), _read(BUNDLED)):
        e = d["games"].get(key or "") or next(
            (g for g in d["games"].values() if rom.get("crc32") and g.get("crc32") == rom["crc32"]
             and (not g.get("size") or g.get("size") == rom.get("size"))), None)
        if not e:
            continue
        same_way = not e.get("request") or not rip.get("request") or e["request"] == rip["request"]
        for t in rip.get("tracks", []):
            k = e.get("tracks", {}).get(f"{t['cmd']:02x}")
            if not k or t["file"] in out:
                continue
            # (the same length and loop, or the same request byte with a loop that agrees)
            if not _close(k.get("loop_s"), t.get("loop_s")):
                continue
            if not same_way and not _close(k.get("length_s"), t.get("length_s"), 0.05):
                continue
            out[t["file"]] = {"title": k["name"], **({"pos": k["pos"]} if "pos" in k else {})}
    return out


def export_local() -> dict:
    """This server's list, to contribute to the one that ships (an admin downloads it)."""
    return _read(LOCAL)
