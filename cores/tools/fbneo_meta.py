#!/usr/bin/env python3
"""Arcade metadata from FBNeo's own driver list: for every romset, the board
it runs on, how many players, its genre flags, its series and its maker.

FBNeo describes each game in a `struct BurnDriver` in src/burn/drv/**.cpp:
  romset, parent, bios, samples, year, full name, comment, maker, board,
  (4 wide-string names), flags, players, hardware, genre flags, family flags, ...
Output: {romset: [board, players, [genres], [series], maker]}
The library uses this for the arcade category bubbles (genre and board).

Usage: python3 fbneo_meta.py /path/to/FBNeo > backend/app/fbneo_meta.json
"""
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
burn_h = (root / "src/burn/burn.h").read_text(errors="replace")
GBF = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define GBF_(\w+)\s+\(1 << (\d+)\)", burn_h)}
FBF = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define FBF_(\w+)\s+\(1 << (\d+)\)", burn_h)}

STRUCT = re.compile(r"struct BurnDriver(?:D|X)?\s+\w+\s*=\s*\{(.*?)\};", re.S)


def fields(body: str) -> list[str]:
    """Split a C initializer list on top-level commas (strings and parentheses respected)."""
    out, cur, depth, i, n = [], [], 0, 0, len(body)
    while i < n:
        c = body[i]
        if c == '"':
            j = i + 1
            while j < n and body[j] != '"':
                j += 2 if body[j] == "\\" else 1
            cur.append(body[i:j + 1]); i = j + 1; continue
        if body.startswith("//", i):
            i = body.find("\n", i); i = n if i < 0 else i; continue
        if c in "({":
            depth += 1
        elif c in ")}":
            depth -= 1
        if c == "," and depth == 0:
            out.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return out


def cstr(tok: str) -> str | None:
    tok = re.sub(r'^L(?=")', "", tok.strip())
    if not tok.startswith('"'):
        return None
    s = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', tok))
    return s.split("\\0")[0].strip()


def flags(expr: str, table: dict[str, int], prefix: str) -> list[str]:
    return [name for name in re.findall(prefix + r"(\w+)", expr) if name in table]


meta = {}
CONSOLES = {"megadrive", "pce", "sms", "sg1000", "coleco", "msx", "spectrum", "nes", "snes", "channelf", "ngp", "fds"}
for f in sorted((root / "src/burn/drv").rglob("*.cpp")):
    if f.parent.name in CONSOLES:
        continue
    text = f.read_text(errors="replace")
    for m in STRUCT.finditer(text):
        fl = fields(m.group(1))
        if len(fl) < 17:
            continue
        name = cstr(fl[0])
        if not name:
            continue
        board = cstr(fl[8]) or ""
        maker = cstr(fl[7]) or ""
        try:
            players = int(fl[14])
        except ValueError:
            players = 0
        hw, genre, family = fl[15], fl[16], fl[17] if len(fl) > 17 else ""
        if "BIOS" in flags(genre, GBF, "GBF_") or "HARDWARE_PREFIX_CARTRIDGE" in hw and "NEOGEO" not in hw:
            continue    # BIOS sets and console cartridges (FBNeo also runs MD/PCE/…)
        meta[name.lower()] = [board, players, flags(genre, GBF, "GBF_"), flags(family, FBF, "FBF_"), maker]

json.dump(meta, sys.stdout, separators=(",", ":"), sort_keys=True)
print(f"{len(meta)} romsets", file=sys.stderr)
