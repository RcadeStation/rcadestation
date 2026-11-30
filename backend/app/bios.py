"""BIOS handling. Files only ever come from the admin's own dumps:
uploaded through the UI or imported from a folder in one of their sources."""
from __future__ import annotations

import shutil
from pathlib import Path

from .config import BIOS_DIR
from .systems import BY_ID, SYSTEMS


def _present() -> dict[str, Path]:
    return {p.name.lower(): p for p in BIOS_DIR.iterdir() if p.is_file()}


def find(bios, present=None) -> Path | None:
    present = present if present is not None else _present()
    for n in [bios.name] + bios.alts:
        p = present.get(n.lower())
        if p:
            return p
    return None


def status() -> dict[str, list[dict]]:
    present = _present()
    out = {}
    for s in SYSTEMS:
        if not s.bios:
            continue
        out[s.id] = [{"name": b.name, "required": b.required, "note": b.note,
                      "present": find(b, present) is not None} for b in s.bios]
    return out


def missing_required(system_id: str) -> list[str]:
    s = BY_ID[system_id]
    present = _present()
    return [b.name for b in s.bios if b.required and not find(b, present)]


def files_for(system_id: str) -> list[tuple[str, Path]]:
    """[(name the core expects, file on disk)]"""
    s = BY_ID[system_id]
    present = _present()
    out = []
    for b in s.bios:
        p = find(b, present)
        if p:
            out.append((b.name, p))
    return out


def known_names() -> dict[str, str]:
    """lowercase filename -> canonical name, for every BIOS any system wants."""
    out = {}
    for s in SYSTEMS:
        for b in s.bios:
            for n in [b.name] + b.alts:
                out.setdefault(n.lower(), n)
    return out


def save_upload(name: str, data: bytes) -> str | None:
    canon = known_names().get(Path(name).name.lower())
    if not canon:
        return None
    (BIOS_DIR / canon).write_bytes(data)
    return canon


def import_from(src, rel: str, depth: int = 2) -> list[str]:
    """Copy every recognised BIOS file found under rel (a few levels deep)."""
    want = known_names()
    got = []
    stack = [(rel, 0)]
    while stack:
        d, lvl = stack.pop()
        try:
            entries = src.listdir(d)
        except OSError:
            continue
        for e in entries:
            if e.is_dir:
                if lvl < depth:
                    stack.append((e.path, lvl + 1))
                continue
            canon = want.get(e.name.lower())
            if canon and not (BIOS_DIR / canon).exists() and e.size < 64 * 1024 * 1024:
                with src.open(e.path) as f, open(BIOS_DIR / canon, "wb") as out:
                    shutil.copyfileobj(f, out)
                got.append(canon)
    return got
