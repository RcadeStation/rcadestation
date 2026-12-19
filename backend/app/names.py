"""Title cleanup and fuzzy matching of ROM filenames to database names."""
from __future__ import annotations

import re
import unicodedata

TAG_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
REGION_WORDS = {
    "usa": "USA", "u": "USA", "us": "USA", "america": "USA",
    "world": "World", "w": "World",
    "europe": "Europe", "e": "Europe", "eu": "Europe",
    "japan": "Japan", "j": "Japan", "jp": "Japan",
}
REGION_PREF = ["USA", "World", "Europe", "Japan"]
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
ARTICLES = ("the", "a", "an")


def strip_tags(name: str) -> str:
    return TAG_RE.sub("", name).strip()


def display_title(file_stem: str) -> str:
    t = strip_tags(file_stem).replace("_", " ").strip()
    # "Legend of Zelda, The" -> "The Legend of Zelda"
    m = re.match(r"^(.*), (The|A|An)(\s*-.*)?$", t)
    if m:
        t = f"{m.group(2)} {m.group(1)}{m.group(3) or ''}"
    return t or file_stem


def regions_of(file_stem: str) -> set[str]:
    out = set()
    for tag in re.findall(r"\(([^)]*)\)", file_stem):
        for part in re.split(r"[,\s]+", tag.lower()):
            if part in REGION_WORDS:
                out.add(REGION_WORDS[part])
    return out


def japan_only(file_stem: str) -> bool:
    """A Japanese release (not one sold in Japan and elsewhere)."""
    return regions_of(file_stem) == {"Japan"}


def game_title(file_stem: str) -> str:
    """The title a game gets from its file name: Japanese releases say so ("Final Fantasy (Japan)")."""
    t = display_title(file_stem)
    return f"{t} (Japan)" if japan_only(file_stem) and not t.endswith("(Japan)") else t


def with_region(file_stem: str, region: str | None) -> str:
    """The name a game goes by: its file's, plus "(Japan)" when only its cartridge's
    header says so (romregion.py)."""
    return f"{file_stem} (Japan)" if region == "Japan" and region_of(file_stem) is None else file_stem


def region_of(file_stem: str) -> str | None:
    for tag in re.findall(r"\(([^)]*)\)", file_stem):
        for part in re.split(r"[,\s]+", tag.lower()):
            if part in REGION_WORDS:
                return REGION_WORDS[part]
    return None


def norm(title: str) -> str:
    """Aggressive normalization used as the match key."""
    t = strip_tags(title)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = t.lower().replace("&", " ").replace("'", "").replace("\u2019", "").replace(".", "")
    t = re.sub(r"^(.*), (the|a|an)\b", r"\2 \1", t)
    words = re.sub(r"[^a-z0-9]+", " ", t).split()
    if words and words[0] in ARTICLES:
        words = words[1:]
    # "&", "and" and the "_" that libretro-thumbnails puts in place of "&" all compare equal
    words = [ROMAN.get(w, w) for w in words if w != "and"]
    return " ".join(words)


def sort_key(title: str) -> str:
    t = title.lower()
    for a in ("the ", "a ", "an "):
        if t.startswith(a):
            t = t[len(a):]
            break
    return re.sub(r"[^a-z0-9 ]+", "", t)


def pick_best(candidates: list[str], file_stem: str) -> str | None:
    """Among database names that share a match key, pick the closest to the file."""
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    stem_l = file_stem.lower()
    for c in candidates:              # exact filename match wins
        if c.lower() == stem_l:
            return c
    want = region_of(file_stem)
    order = ([want] if want else []) + REGION_PREF

    def score(c: str) -> tuple:
        r = region_of(c)
        rank = order.index(r) if r in order else len(order)
        cl = c.lower()
        bad = any(x in cl for x in ("(beta", "(proto", "(demo", "(sample", "(pirate", "(hack", "(kiosk"))
        tosec = "[" in c or bool(re.search(r"\(\d{4}[-)]", c))   # TOSEC-style names come second
        rev = len(re.findall(r"\(rev", cl))
        return (bad, tosec, "(unl" in cl, rank, -rev, len(c))

    return sorted(candidates, key=score)[0]


def thumb_filename(name: str) -> str:
    """libretro-thumbnails replaces these characters with underscores."""
    return re.sub(r'[&*/:`<>?\\|"]', "_", name)


# ---- 1G1R: pick one version of each game ----------------------------------
_BAD = ("(beta", "(proto", "(demo", "(sample", "(pirate", "(hack", "(kiosk", "(debug", "[b]", "[h", "[t", "(unl")
_VER = re.compile(r"\((?:rev|v)\s*([0-9a-z.]+)\)", re.I)


def _ver_key(stem: str) -> tuple:
    m = _VER.search(stem)
    if not m:
        return (0,)
    parts = re.findall(r"\d+|[a-z]+", m.group(1).lower())
    return tuple(int(x) if x.isdigit() else ord(x[0]) - 96 for x in parts) or (0,)


def variant_rank(stem: str) -> tuple:
    """Lower is better: clean dumps first, then region, then newest revision, then fewest extra tags."""
    low = stem.lower()
    bad = sum(x in low for x in _BAD)
    tags = re.findall(r"\(([^)]*)\)", stem)
    region = 9
    for t in tags:
        parts = [x.strip().lower() for x in t.split(",")]
        for i, want in enumerate(("usa", "world", "europe", "japan")):
            if want in parts:
                region = min(region, i)
    if region == 9 and not regions_of(stem):
        region = 1.5        # no region in the name: usually the owner's own main copy (after USA and World)
    ver = tuple(-x for x in _ver_key(stem))
    return (bad, region, ver, len(tags), len(stem))
