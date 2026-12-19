"""Reading a line of a game's text from its picture (OCR), to name the letters of its font.

The player reads a game's text exactly from its tiles, once it knows which tile is which
letter. For a tile nobody has named yet, it sends the picture of the line the tile is in
(only the letters: one bit a pixel, the game's own colors left out) and gets the line
back as text. It then names each tile from its place in the line and keeps the names on
the server (translate.py, text-table/learned), so every tile is read once per game and
never again.

The engine is RapidOCR (Apache-2.0) with PaddleOCR's PP-OCRv5 recognition models
(Apache-2.0), which read Japanese and run on the server's processor: no graphics card,
no account and nothing sent anywhere. The models are part of the image (see the Dockerfile).
Each line is read three ways (two models, two sizes): the player only names a tile when
two readings agree, so one misread letter doesn't stick.

A line from another system's screen (screenocr.py, read_bits) is read once, by PP-OCRv6's
medium recognizer: on real game screens it misreads fewer letters (4.6% against 9%) than the
three PP-OCRv5 readings together, in a quarter of the time.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import hashlib
import logging
import threading
import time
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import require_user

log = logging.getLogger("rcade.ocr")
router = APIRouter(prefix="/api")

MAX_W, MAX_H = 256, 16        # one line of an 8-bit screen, with the row of marks above it
PAD = 16
# model, how many times bigger. 41 hand-checked Famicom lines: PP-OCRv6 medium at 5x in place of
# v5 server at 3x: characters two readings agree on and right 354 -> 366 of 392, agreed and
# wrong 15 -> 13 (three v6 readings agree too readily: 22 wrong)
WAYS = (("medium", 5), ("server", 4), ("mobile", 4))
USER_PER_MIN = 240           # a new screen's lines are read as soon as they hold still

_engines: dict = {}
_engine_lock = threading.Lock()
_cache: OrderedDict[str, dict] = OrderedDict()
_recent: dict[int, list[float]] = {}


def available() -> bool:
    try:
        import rapidocr  # noqa: F401
        return True
    except ImportError:
        return False


# the models with their denormal weights set to zero (tools/ocr_denormals.py, run at image build):
# 20x faster on Intel processors, the same readings
CLEAN_MODELS = Path(os.environ.get("RCADE_OCR_MODELS", "/app/ocr-models"))


def no_spin():
    """Onnxruntime's threads wait for the next piece of work by spinning, which takes the
    processor from the next model run (the detector, then a recognizer): off, a screen reads
    in two thirds of the time."""
    from rapidocr.inference_engine.onnxruntime import main as m
    cls = m.OrtInferSession
    if getattr(cls, "_rcade_no_spin", False):
        return
    made = cls._init_sess_opts

    def opts(cfg):
        o = made(cfg)
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return o
    cls._init_sess_opts = staticmethod(opts)
    cls._rcade_no_spin = True


SCREEN_MODEL = "medium"        # PP-OCRv6 (read_bits); "server"/"mobile" are PP-OCRv5


def _get(model: str):
    if model not in _engines:
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        no_spin()
        v6 = model == SCREEN_MODEL
        params = {"Rec.lang_type": LangRec.CH, "Rec.ocr_version": OCRVersion.PPOCRV6 if v6 else OCRVersion.PPOCRV5,
                  "Rec.model_type": ModelType(model), "Global.log_level": "error"}
        clean = CLEAN_MODELS / (f"PP-OCRv6_rec_{model}.onnx" if v6 else f"ch_PP-OCRv5_rec_{model}.onnx")
        if clean.is_file():
            params["Rec.model_path"] = str(clean)
        _engines[model] = RapidOCR(params=params)
    return _engines[model]


BITS_PX = 44   # a line is read at about this many pixels high (36: 8.1% CER on the 72-screen set, 44: 7.7%)


def _page(w: int, h: int, ink: bytes):
    from PIL import Image
    return Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in ink))


def _read(base, model: str, scale: int, where: bool = False) -> dict:
    """One reading of a line (black on white), made scale times bigger with a margin. where:
    also each letter ("chars", spaces left out) and the middle of where it was read ("at", in the
    line's own pixels): the recognizer reads a column of 8 pixels a step, at 48 pixels high."""
    import numpy as np
    from PIL import Image
    im = base.resize((base.width * scale, base.height * scale), Image.NEAREST)
    page = Image.new("L", (im.width + 2 * PAD, im.height + 2 * PAD), 255)
    page.paste(im, (PAD, PAD))
    with _engine_lock:
        r = _get(model)(np.array(page.convert("RGB")), use_det=False, use_cls=False, return_word_box=where)
    out = {"text": (r.txts or [""])[0], "score": round(float((r.scores or [0])[0]), 3)}
    wr = getattr(r, "word_results", None) if where else None
    if wr and wr[0] and wr[0].line_txt_len:
        w0 = wr[0]
        chars = [c for ws in w0.words for c in ws]
        cols = [c for cs in w0.word_cols for c in cs]
        if len(chars) == len(cols):
            step = page.width / w0.line_txt_len
            out["chars"] = chars
            out["at"] = [round(((c + 0.5) * step - PAD) / scale, 1) for c in cols]
    return out


def read_line(w: int, h: int, ink: bytes) -> dict:
    """ink: w*h bytes, non-zero where a letter is. The line as each way reads it: {readings: [{text, score}]}."""
    key = hashlib.sha1(f"{w}x{h}".encode() + ink).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    base = _page(w, h, ink)
    out = {"readings": [_read(base, model, scale) for model, scale in WAYS]}
    _cache[key] = out
    if len(_cache) > 2000:
        _cache.popitem(last=False)
    return out


def read_bits(w: int, h: int, ink: bytes) -> dict:
    """A line of any size (another system's text), read once by the screen model at about
    44 pixels high: {readings, best: {text, score, agreed}}. One reading: agreed is False, and
    the player goes by its score."""
    key = hashlib.sha1(f"bits{w}x{h}".encode() + ink).hexdigest()
    if key not in _cache:
        _cache[key] = {"readings": [_read(_page(w, h, ink), SCREEN_MODEL, max(1, min(4, round(BITS_PX / h))), where=True)]}
        if len(_cache) > 2000:
            _cache.popitem(last=False)
    _cache.move_to_end(key)
    r = _cache[key]["readings"][0]
    return {**_cache[key], "best": {"text": r["text"], "score": r["score"], "agreed": False,
                                    **({"chars": r["chars"], "at": r["at"]} if "at" in r else {})}}


class LineIn(BaseModel):
    w: int
    h: int
    ink: str                  # base64 of w*h bytes


@router.post("/games/{gid}/ocr")
def post_ocr(gid: int, body: LineIn, user: dict = Depends(require_user)):
    if not (8 <= body.w <= MAX_W and 8 <= body.h <= MAX_H):
        raise HTTPException(400, "Not a line of text")
    try:
        ink = base64.b64decode(body.ink, validate=True)
    except ValueError:
        raise HTTPException(400, "Bad picture")
    if len(ink) != body.w * body.h:
        raise HTTPException(400, "Bad picture")
    now = time.time()
    t = [x for x in _recent.get(user["id"], []) if now - x < 60]
    if len(t) >= USER_PER_MIN:
        raise HTTPException(429, "Too many lines at once")
    t.append(now)
    _recent[user["id"]] = t
    if not available():
        raise HTTPException(409, "Reading text from pictures isn't installed on this server")
    try:
        return read_line(body.w, body.h, ink)
    except Exception:
        log.exception("OCR failed")
        raise HTTPException(500, "Couldn't read the line")
