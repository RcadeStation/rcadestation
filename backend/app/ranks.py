"""What each rank is called and its colour. Admins can rename and recolour
ranks (Settings > Site); what each rank may do is fixed (see api_contrib.py)."""
from __future__ import annotations

import re

from . import db

KEYS = ("admin", "curator", "contributor", "member")
DEFAULTS = {
    "admin": {"name": "Admin", "plural": "Admins", "color": "#ff6b8b"},
    "curator": {"name": "Curator", "plural": "Curators", "color": "#f5c542"},
    "contributor": {"name": "Contributor", "plural": "Contributors", "color": "#5cc8ff"},
    "member": {"name": "Player", "plural": "Players", "color": ""},
}
_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def get_ranks() -> dict:
    saved = db.get_setting("ranks", {}) or {}
    return {k: {**DEFAULTS[k], **{f: v for f, v in (saved.get(k) or {}).items() if f in DEFAULTS[k] and v}} for k in KEYS}


def clean(v: dict) -> dict:
    """Validate an edit; blank fields fall back to the default."""
    out = {}
    for k in KEYS:
        r = v.get(k) or {}
        name = " ".join(str(r.get("name", "")).split())[:24]
        plural = " ".join(str(r.get("plural", "")).split())[:24]
        color = str(r.get("color", "")).strip()
        if color and not _COLOR.match(color):
            raise ValueError(f"{color} isn't a colour (use #rrggbb)")
        out[k] = {"name": name or DEFAULTS[k]["name"], "plural": plural or DEFAULTS[k]["plural"],
                  "color": color if (color or k == "member") else DEFAULTS[k]["color"]}
    return out
