"""Live translation of Japanese games (see frontend/src/player/nestext.js).

The player reads a game's text exactly from the graphics chip, using the game's
letter table: which tile artwork is which character. That table is made once
per game by an admin (Teach the letters, in the game menu) and kept here.

Finished lines come here to be translated. Every line is translated once per
game and kept, so the next player who reaches it sees it at once and the
translation service's free allowance goes much further. The service is the
admin's choice (Settings › Site › Translation):

  deepl   DeepL API (the free plan covers 500,000 characters a month)
  openai  any OpenAI-compatible chat endpoint: Ollama, LM Studio, or a paid API
  off     only lines already translated (or corrected by hand) are shown

Nothing is ever sent but the line itself, the game's title and system.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import db, ocr
from .auth import require_admin, require_user
from .ra import UA

log = logging.getLogger("rcade.translate")
router = APIRouter(prefix="/api")

MAX_TEXT = 1000             # characters in one line sent to be translated
USER_PER_MIN = 30           # new (uncached) lines one player may send a minute
# what a system was called in Japan, for the translator's context (else its own name)
SYSTEM_NAMES = {"nes": "Famicom", "fds": "Famicom Disk System", "snes": "Super Famicom", "md": "Mega Drive",
                "pce": "PC Engine", "pcecd": "PC Engine CD-ROM2", "tg16": "PC Engine", "sgx": "PC Engine SuperGrafx",
                "famicom": "Famicom", "sfc": "Super Famicom", "megadrive": "Mega Drive", "megacd": "Mega-CD",
                "mark3": "Sega Mark III"}


# what a system's games say that a translator wouldn't guess (every Disk System game asks for a
# disk's other side: Bメンを セットしてください is "insert side B", not a menu)
SYSTEM_HINTS = {"fds": " Disk System games ask the player to insert a side of the disk card: A面/B面"
                       " (often written Aメン/Bメン, Aめん/Bめん) means side A/B of the disk, never a menu."}


def system_name(system_id: str) -> str:
    from .systems import BY_ID
    return SYSTEM_NAMES.get(system_id) or (BY_ID[system_id].name if system_id in BY_ID else "retro")


def init_tables(c) -> None:
    # tiles: {artwork fingerprint (hex): character}; see nestext.js
    c.execute("CREATE TABLE IF NOT EXISTS text_tables (game_id INTEGER PRIMARY KEY, data TEXT NOT NULL,"
              " updated_by INTEGER, updated_at INTEGER NOT NULL)")
    # one row per line of a game: by = deepl | openai | hand; reviewed = 1 once an admin has checked it
    c.execute("CREATE TABLE IF NOT EXISTS translations (game_id INTEGER NOT NULL, src_hash TEXT NOT NULL, src TEXT NOT NULL,"
              " dst TEXT NOT NULL, by TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0, flags INTEGER NOT NULL DEFAULT 0,"
              " created_at INTEGER NOT NULL, PRIMARY KEY (game_id, src_hash))")
    # the nightly trials' English when a local test model made it (boottest.test_llm): kept apart,
    # so players only ever get the site's own translator's (or a hand-corrected) line
    c.execute("CREATE TABLE IF NOT EXISTS test_translations (game_id INTEGER NOT NULL, src_hash TEXT NOT NULL,"
              " src TEXT NOT NULL, dst TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY (game_id, src_hash))")


# ------------------------------------------------------------ settings
def config() -> dict:
    c = db.get_setting("translate", {}) or {}
    return {"provider": c.get("provider") or "off", "deepl_key": c.get("deepl_key") or "",
            "openai_url": c.get("openai_url") or "", "openai_model": c.get("openai_model") or "", "openai_key": c.get("openai_key") or ""}


def public_config() -> dict:
    """For the settings page: keys masked."""
    c = config()
    return {**c, "deepl_key": "••••••" if c["deepl_key"] else "", "openai_key": "••••••" if c["openai_key"] else ""}


def clean_config(v: dict) -> dict:
    old = config()
    out = {}
    for k in ("provider", "deepl_key", "openai_url", "openai_model", "openai_key"):
        val = str(v.get(k, old[k]) or "").strip()[:500]
        if k.endswith("_key") and val.startswith("•"):
            val = old[k]
        out[k] = val
    if out["provider"] not in ("off", "deepl", "openai"):
        raise HTTPException(400, "Unknown translation service.")
    return out


# ------------------------------------------------------------ services
_http: httpx.Client | None = None
_recent: dict[int, list[float]] = {}
_lock = threading.Lock()


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(timeout=30, headers={"User-Agent": UA})
    return _http


class NotSetUp(Exception):
    pass


def _deepl(text: str, context: str, key: str) -> str:
    # free plan keys end in ":fx" and have their own address
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    r = _client().post(f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
                       json={"text": [text], "source_lang": "JA", "target_lang": "EN-US", "context": context})
    if r.status_code in (401, 403):
        raise NotSetUp("DeepL refused the key")
    if r.status_code == 456:
        raise NotSetUp("This month's DeepL allowance is used up")
    r.raise_for_status()
    return r.json()["translations"][0]["text"]


PROMPT = ("You translate the on-screen text of a Japanese video game into natural English, as a professional game "
          "localiser would. The text was read from the screen: words may be split by spaces or line breaks, and older "
          "games write mostly in kana. Keep names consistent, keep it about as short as the original, and reply with "
          "the English text only, no notes.")


def _openai(text: str, context: str, cfg: dict) -> str:
    url = cfg["openai_url"].rstrip("/")
    if not url or not cfg["openai_model"]:
        raise NotSetUp("No address or model set for the LLM")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions" if url.endswith("/v1") else "/v1/chat/completions"
    h = {"Authorization": f"Bearer {cfg['openai_key']}"} if cfg["openai_key"] else {}
    r = _client().post(url, headers=h, timeout=httpx.Timeout(90, connect=5), json={   # (a machine switched off: fail fast)
        "model": cfg["openai_model"], "temperature": 0.2,
        "messages": [{"role": "system", "content": PROMPT + " " + context},
                     {"role": "user", "content": text}]})
    if r.status_code in (401, 403):
        raise NotSetUp("The LLM refused the key")
    r.raise_for_status()
    out = r.json()["choices"][0]["message"]["content"].strip()
    if "</think>" in out:        # reasoning models
        out = out.split("</think>", 1)[1].strip()
    return out.strip('"“” \n')


# a voicing mark read as a mark of its own after its letter: け` ー む て` (ゲームで), ど"の, えらび"
_MARK = re.compile(r"([\u3041-\u30ff])([`'\"“”＂゛ﾞ″°゜ﾟ])")
# the long-vowel mark read as the kanji for one (めもり一 for めもりー: "memory one"): after a kana
# and not before a kanji or つ, where it is the number (もう一度, あと一つ)
_LONG = re.compile(r"(?<=[\u3041-\u30ffー])一(?![\u3400-\u9fff々つ])")
# katakana that look just like their hiragana (リり ヘへ ベべ ペぺ) read in the wrong script
# between two hiragana: ひだリうで (left arm, not "hidden arm"), っくリます
_LOOKS = re.compile(r"(?<=[\u3041-\u3096])[リヘベペ](?=[\u3041-\u3096])")
_HIRA = str.maketrans("リヘベペ", "りへべぺ")


def marks(text: str) -> str:
    """The text with voicing marks read apart put back on their letters, for the translator
    (げ for け`, ぱ for は°, ど for と”); a mark after a letter that has one already, or can't
    take it, goes. A long-vowel mark read as 一 is put back too (めもりー, not "memory one"), and
    a katakana リ ヘ ベ ペ between hiragana is the hiragana it looks just like (ひだりうで)."""
    def fix(m):
        k, mk = m.group(1), m.group(2)
        comb = "\u309a" if mk in "°゜ﾟ" else "\u3099"
        both = unicodedata.normalize("NFC", k + comb)
        if len(both) == 1:
            return both
        if unicodedata.normalize("NFD", k) != k or mk in "゛ﾞ゜ﾟ":     # (voiced already: ど" is ど; a real ゛ on の: dropped)
            return k
        return m.group(0)        # (a letter that takes no mark: the " may be a quote)
    text = _LONG.sub("ー", _MARK.sub(fix, text))
    return _LOOKS.sub(lambda m: m.group(0).translate(_HIRA), text)


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


# a line read again can come back with a space more or less, or without a "…" (the reader saw a dot
# row as nothing): the same line, so it's answered from the cache rather than translated again
_LOOSE = re.compile(r"[\s\u3000…‥]+")


def _cached_like(table: str, game_id: int, text: str):
    loose = _LOOSE.sub("", text)
    if len(loose) < 2:
        return None
    cols = "src, dst, by, reviewed" if table == "translations" else "src, dst"
    for r in db.q(f"SELECT {cols} FROM {table} WHERE game_id=?", (game_id,)):
        if _LOOSE.sub("", r["src"]) == loose:
            return r
    return None


_QUOTES = ('"', '"'), ("\u201c", "\u201d"), ("'", "'"), ("\u2018", "\u2019")


def unquote(text: str, dst: str) -> str:
    """English in quotes the Japanese didn't have (a menu's ときのほん2 came back "Time Book Level 2"):
    without them. (Spoken lines open with 「 in the game's own text, and keep theirs.)"""
    if any(q in text for q in "「『\"\u201c\u300c"):
        return dst
    d = dst.strip()
    for a, b in _QUOTES:
        if len(d) > 2 and d.startswith(a) and d.endswith(b) and a not in d[1:-1] and b not in d[1:-1]:
            return d[1:-1].strip()
    return dst


def translate(game: dict, text: str, user_id: int, menu: bool = False, options: list[str] | None = None, ocr: bool = False,
              before: str = "", test: dict | None = None) -> dict:
    h = _hash(text)
    row = (db.q1("SELECT dst, by, reviewed FROM translations WHERE game_id=? AND src_hash=?", (game["id"], h))
           or _cached_like("translations", game["id"], text))
    if row:
        return {"text": row["dst"] if row["reviewed"] else unquote(text, row["dst"]), "by": row["by"], "reviewed": bool(row["reviewed"]), "cached": True}
    if test:
        row = (db.q1("SELECT dst FROM test_translations WHERE game_id=? AND src_hash=?", (game["id"], h))
               or _cached_like("test_translations", game["id"], text))
        if row:
            return {"text": row["dst"], "by": "test", "reviewed": False, "cached": True}
    cfg = {"provider": "openai", **test} if test else config()
    if cfg["provider"] == "off":
        raise NotSetUp("Translation isn't set up on this server")
    now = time.time()
    with _lock:
        t = [x for x in _recent.get(user_id, []) if x > now - 60]
        if len(t) >= USER_PER_MIN:
            raise HTTPException(429, "Too many new lines at once: try again in a minute.")
        t.append(now)
        _recent[user_id] = t
    title = game["title"].removesuffix(" (Japan)")
    context = f"Text from the {system_name(game['system_id'])} game \"{title}\"." + SYSTEM_HINTS.get(game["system_id"], "")
    if menu:
        context += " This is one option of a menu: a short command, translate it as a short command (one or two words) in English, never in romaji."
        if options:
            context += " The menu's options are: " + " / ".join(marks(o[:24]) for o in options[:12]) + "."
    if ocr:
        context += (" It was read from the screen by OCR, so a letter may be wrong (a missing voicing mark,"
                    " a look-alike kana or kanji): translate what it most likely says.")
    if before:      # the box before it: a sentence often goes on from one box (or a line scrolled up) to the next
        context += f" The text on screen just before it was: \u300c{marks(before[:200])}\u300d"
    asked = marks(text)
    try:
        dst = _deepl(asked, context, cfg["deepl_key"]) if cfg["provider"] == "deepl" else _openai(asked, context, cfg)
    except NotSetUp:
        raise
    except Exception as e:
        log.warning("translate (%s) failed: %s", cfg["provider"], e)
        raise HTTPException(424, "The translation service didn't answer. Try again in a moment.")
    dst = unquote(text, " ".join(dst.split())[:MAX_TEXT * 3])
    if test:
        db.run("INSERT OR IGNORE INTO test_translations (game_id, src_hash, src, dst, created_at) VALUES (?,?,?,?,?)",
               (game["id"], h, text, dst, int(now)))
        return {"text": dst, "by": "test", "reviewed": False, "cached": False}
    db.run("INSERT OR IGNORE INTO translations (game_id, src_hash, src, dst, by, created_at) VALUES (?,?,?,?,?,?)",
           (game["id"], h, text, dst, cfg["provider"], int(now)))
    return {"text": dst, "by": cfg["provider"], "reviewed": False, "cached": False}


# ------------------------------------------------------------ API
def _game(gid: int) -> dict:
    g = db.q1("SELECT id, system_id, title FROM games WHERE id=?", (gid,))
    if not g:
        raise HTTPException(404, "No such game")
    return g


@router.get("/games/{gid}/text-table")
def get_table(gid: int, user: dict = Depends(require_user)):
    row = db.q1("SELECT data, updated_at FROM text_tables WHERE game_id=?", (gid,))
    cfg = config()
    return {"table": json.loads(row["data"]) if row else None, "updated_at": row["updated_at"] if row else None,
            "service": cfg["provider"], "can_teach": bool(user.get("is_admin")), "ocr": ocr.available()}


class TableIn(BaseModel):
    tiles: dict[str, str]
    auto: list[str] = []        # tiles the player learned by itself and nobody has checked yet


def _clean_key(k: str) -> str:
    k = k.lower()
    if not k or len(k) > 8 or any(ch not in "0123456789abcdef" for ch in k):
        raise HTTPException(400, "Bad tile")
    return k


def _save_table(gid: int, tiles: dict, auto: set, user_id: int):
    if len(tiles) > 4096:
        raise HTTPException(400, "Too many tiles")
    data = {"tiles": tiles}
    if auto & tiles.keys():
        data["auto"] = sorted(auto & tiles.keys())
    db.run("INSERT INTO text_tables (game_id, data, updated_by, updated_at) VALUES (?,?,?,?) "
           "ON CONFLICT(game_id) DO UPDATE SET data=excluded.data, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
           (gid, json.dumps(data, ensure_ascii=False), user_id, int(time.time())))


@router.put("/games/{gid}/text-table")
def put_table(gid: int, body: TableIn, user: dict = Depends(require_admin)):
    _game(gid)
    tiles = {_clean_key(k): v[:4] for k, v in body.tiles.items()}     # "" = not text (a cursor, a picture)
    _save_table(gid, tiles, {k.lower() for k in body.auto}, user["id"])
    return {"ok": True, "tiles": len(tiles)}


class LineIn(BaseModel):
    text: str
    menu: bool = False      # one option of a menu: a short command
    options: list[str] = []  # all the options of that menu
    ocr: bool = False        # read off the screen whole (screentext.js): may hold a misread letter
    before: str = ""         # the text shown just before it (context only: the English is kept for the text alone)


BT_LINES_PER_DAY = 400
_bt_used: list = ["", 0]


@router.post("/games/{gid}/translate")
def post_translate(gid: int, body: LineIn, user: dict = Depends(require_user)):
    text = " ".join(body.text.split())
    if not text or len(text) > MAX_TEXT:
        raise HTTPException(400, "Nothing to translate" if not text else "That line is too long")
    test = None
    if user.get("boottest"):
        from .boottest import test_llm
        test = test_llm()               # a local model of the admin's: as many lines as the trials want
    if user.get("boottest") and not test:   # else the site's translator: a few hundred lines a night at most
        day = time.strftime("%Y-%m-%d")
        n = _bt_used[1] + 1 if _bt_used[0] == day else 1
        if n > BT_LINES_PER_DAY:
            raise HTTPException(429, "The nightly trials have used tonight's translations")
        _bt_used[:] = [day, n]
    try:
        return translate(_game(gid), text, user["id"], body.menu, body.options, body.ocr, " ".join(body.before.split())[:200], test)
    except NotSetUp as e:
        raise HTTPException(409, str(e))


# ------------------------------------------------------------------ learned by the player
# The player names a game's letters from its own font (frontend/src/player/fontlearn.js) and
# sends what it found. It only ever fills tiles nobody named: a taught letter always wins.
LEARNABLE = set(
    [chr(c) for c in range(0x3041, 0x3097)] + [chr(c) for c in range(0x30A1, 0x30F7)]
    + list("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZー、。「」!?・゛゜"))
_learn_lock = threading.Lock()
_learn_last: dict[tuple, float] = {}


class LearnedIn(BaseModel):
    tiles: dict[str, str]
    ocr: bool = False       # read from the line's picture: may also correct a name guessed before (never a taught one)


@router.post("/games/{gid}/text-table/learned")
def post_learned(gid: int, body: LearnedIn, user: dict = Depends(require_user)):
    g = _game(gid)
    from .systems import base_id
    if base_id(g["system_id"]) not in ("nes", "fds"):        # (letter tiles: the Famicom reader only)
        raise HTTPException(400, "This game can't be translated")
    if len(body.tiles) > 600:
        raise HTTPException(400, "Too many tiles")
    # (a name that isn't a letter, a cursor the OCR read as 口, is left out, not the whole batch:
    # the player sends a few seconds' finds at once, and they'd all have been lost with it)
    new = {_clean_key(k): v for k, v in body.tiles.items() if v in LEARNABLE}
    now = time.time()
    with _learn_lock:
        if now - _learn_last.get((user["id"], gid), 0) < 3:
            raise HTTPException(429, "Too fast")
        _learn_last[(user["id"], gid)] = now
        row = db.q1("SELECT data FROM text_tables WHERE game_id=?", (gid,))
        data = json.loads(row["data"]) if row else {"tiles": {}}
        tiles, auto = data["tiles"], set(data.get("auto", []))
        added = {k: v for k, v in new.items() if k not in tiles or (body.ocr and k in auto and tiles[k] != v)}
        if added:
            tiles.update(added)
            _save_table(gid, tiles, auto | added.keys(), user["id"])
    return {"added": len(added), "tiles": len(tiles)}
