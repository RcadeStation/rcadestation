"""Setup wizard + admin settings."""
from __future__ import annotations

import posixpath

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel

from . import bios, db, scanner, scraper
from .auth import require_admin
from .translate import public_config as translate_config
from .watch import settings as watch_settings
from .storage import LocalSource, SMBSource, get_source
from .systems import BY_ID, SYSTEMS, family, suggest_system
from .config import BROWSE_ROOT

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


# ---------------------------------------------------------------- systems
@router.get("/systems")
def systems():
    enabled = set(db.get_setting("enabled_systems", []))
    counts = {r["system_id"]: r["n"] for r in db.q("SELECT system_id, COUNT(*) n FROM games GROUP BY system_id")}
    st = bios.status()
    return [{**s.to_dict(), "enabled": s.id in enabled, "games": counts.get(s.id, 0), "bios": st.get(s.id, [])}
            for s in SYSTEMS]


class Enabled(BaseModel):
    enabled: list[str]


@router.put("/systems")
def set_systems(body: Enabled):
    ids = [i for i in body.enabled if i in BY_ID and BY_ID[i].available]
    db.set_setting("enabled_systems", ids)
    return {"enabled": ids}


# ---------------------------------------------------------------- sources
class SourceIn(BaseModel):
    kind: str
    name: str = ""
    path: str = ""
    smb_host: str = ""
    smb_share: str = ""
    smb_user: str = ""
    smb_pass: str = ""
    smb_domain: str = ""


def _public(row: dict) -> dict:
    r = dict(row)
    r["smb_pass"] = "••••••" if r.get("smb_pass") else ""
    return r


def _make(body: SourceIn):
    if body.kind == "smb":
        if not body.smb_host or not body.smb_share:
            raise HTTPException(400, "Server and share are required")
        return SMBSource(body.smb_host, body.smb_share, body.path, body.smb_user, body.smb_pass, body.smb_domain)
    if body.kind == "local":
        return LocalSource(body.path or str(BROWSE_ROOT))
    raise HTTPException(400, "Unknown source type")


@router.get("/sources")
def sources():
    return [_public(r) for r in db.q("SELECT * FROM sources ORDER BY id")]


@router.post("/sources/test")
def test_source(body: SourceIn):
    try:
        src = _make(body)
        entries = src.listdir("")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Could not open it: {e}")
    return {"ok": True, "dirs": sorted(e.name for e in entries if e.is_dir)[:200]}


@router.post("/sources")
def add_source(body: SourceIn):
    test_source(body)
    name = body.name or (f"\\\\{body.smb_host}\\{body.smb_share}" if body.kind == "smb" else (body.path or str(BROWSE_ROOT)))
    path = body.path if body.kind == "smb" else (body.path or str(BROWSE_ROOT))
    cur = db.run("INSERT INTO sources(kind,name,path,smb_host,smb_share,smb_user,smb_pass,smb_domain) VALUES(?,?,?,?,?,?,?,?)",
                 (body.kind, name, path, body.smb_host, body.smb_share, body.smb_user, body.smb_pass, body.smb_domain))
    return _public(db.q1("SELECT * FROM sources WHERE id=?", (cur.lastrowid,)))


@router.delete("/sources/{sid}")
def del_source(sid: int):
    db.run("DELETE FROM sources WHERE id=?", (sid,))
    return {"ok": True}


def _src(sid: int, whole: bool = False):
    """A source; with whole=True, rooted at the top of the share/disk instead of
    its library folder (BIOS dumps often live outside the ROM folder)."""
    row = db.q1("SELECT * FROM sources WHERE id=?", (sid,))
    if not row:
        raise HTTPException(404, "No such source")
    if whole:
        top = dict(row, path="" if row["kind"] == "smb" else "/", id=-row["id"])
        return row, get_source(top)
    return row, get_source(row)


@router.get("/sources/{sid}/browse")
def browse(sid: int, path: str = "", whole: bool = False):
    """Sub-folders of `path`, each with a suggested system."""
    _, src = _src(sid, whole)
    try:
        entries = src.listdir(path)
    except Exception as e:
        raise HTTPException(400, f"Cannot list folder: {e}")
    mapped = {r["path"]: r for r in db.q("SELECT * FROM folders WHERE source_id=?", (sid,))}
    dirs = sorted((e for e in entries if e.is_dir and not e.name.startswith(".")), key=lambda e: e.name.lower())
    files = sum(1 for e in entries if not e.is_dir)
    return {
        "path": path,
        "parent": posixpath.dirname(path) if path else None,
        "files": files,
        "dirs": [{"name": e.name, "path": e.path, "suggested": suggest_system(e.name),
                  "mapped": (mapped[e.path]["system_id"] if e.path in mapped else None),
                  "folder_id": (mapped[e.path]["id"] if e.path in mapped else None)} for e in dirs],
    }


# ---------------------------------------------------------------- folders
class FolderIn(BaseModel):
    source_id: int
    path: str
    system_id: str


class FoldersIn(BaseModel):
    folders: list[FolderIn]
    replace_source: int | None = None   # drop other mappings of this source first


@router.get("/folders")
def folders():
    return db.q("SELECT f.*, s.name source_name, (SELECT COUNT(*) FROM games g WHERE g.folder_id=f.id) games"
                " FROM folders f JOIN sources s ON s.id=f.source_id ORDER BY f.system_id, f.path")


@router.post("/folders")
def set_folders(body: FoldersIn):
    with db.tx() as c:
        keep = set()
        for f in body.folders:
            if f.system_id not in BY_ID:
                raise HTTPException(400, f"Unknown system {f.system_id}")
            c.execute("INSERT INTO folders(source_id,path,system_id) VALUES(?,?,?)"
                      " ON CONFLICT(source_id,path) DO UPDATE SET system_id=excluded.system_id",
                      (f.source_id, f.path, f.system_id))
            keep.add((f.source_id, f.path))
            # games keep their system in sync with the folder mapping (and get their artwork and
            # details again, unless it's the same system under its other name: Master System, Mark III)
            fam = sorted(family(f.system_id))
            c.execute("UPDATE games SET system_id=?, scraped_at=CASE WHEN system_id NOT IN"
                      f" ({','.join('?' * len(fam))}) THEN NULL ELSE scraped_at END"
                      " WHERE folder_id=(SELECT id FROM folders WHERE source_id=? AND path=?)",
                      (f.system_id, *fam, f.source_id, f.path))
        if body.replace_source is not None:
            for r in c.execute("SELECT id, source_id, path FROM folders WHERE source_id=?", (body.replace_source,)).fetchall():
                if (r["source_id"], r["path"]) not in keep:
                    c.execute("DELETE FROM folders WHERE id=?", (r["id"],))
    # enabling a folder enables its system
    enabled = set(db.get_setting("enabled_systems", []))
    enabled |= {f.system_id for f in body.folders if BY_ID[f.system_id].available}
    db.set_setting("enabled_systems", sorted(enabled))
    return folders()


@router.delete("/folders/{fid}")
def del_folder(fid: int):
    db.run("DELETE FROM folders WHERE id=?", (fid,))
    return {"ok": True}


# ---------------------------------------------------------------- scanning
class ScanIn(BaseModel):
    folder_ids: list[int] | None = None
    scrape: bool = True


@router.post("/scan")
def scan(body: ScanIn):
    if not scanner.run_scan(body.folder_ids, body.scrape):
        raise HTTPException(409, "A scan is already running")
    return scanner.STATE.snapshot()


@router.get("/scan")
def scan_status():
    return scanner.STATE.snapshot()


class RescrapeIn(BaseModel):
    system_id: str | None = None
    game_ids: list[int] | None = None


@router.post("/rescrape")
def rescrape(body: RescrapeIn):
    import threading
    if body.game_ids:
        for sid in {r["system_id"] for r in db.q(f"SELECT system_id FROM games WHERE id IN ({','.join('?' * len(body.game_ids))})",
                                                tuple(body.game_ids))}:
            scraper.scrape_system(sid, body.game_ids, force=True)
        return {"ok": True}
    target = (lambda: scraper.scrape_system(body.system_id, force=True)) if body.system_id else \
        (lambda: scraper.scrape_missing(force=True))
    threading.Thread(target=target, daemon=True).start()
    return {"ok": True, "background": True}


# ---------------------------------------------------------------- bios
@router.get("/bios")
def bios_status():
    return bios.status()


class BiosImport(BaseModel):
    source_id: int
    path: str
    whole: bool = True


@router.post("/bios/import")
def bios_import(body: BiosImport):
    _, src = _src(body.source_id, body.whole)
    try:
        got = bios.import_from(src, body.path)
    except Exception as e:
        raise HTTPException(400, f"Import failed: {e}")
    return {"imported": got, "status": bios.status()}


@router.post("/bios/upload")
async def bios_upload(files: list[UploadFile]):
    saved, rejected = [], []
    for f in files:
        data = await f.read()
        name = bios.save_upload(f.filename or "", data)
        (saved if name else rejected).append(name or f.filename)
    return {"saved": saved, "rejected": rejected, "status": bios.status()}


# ---------------------------------------------------------------- settings / users
@router.post("/refresh-metadata")
def refresh_metadata():
    if not scanner.run_metadata_refresh():
        raise HTTPException(409, "A scan is already running")
    return scanner.STATE.snapshot()


@router.post("/fix-art")
def fix_art():
    if not scanner.run_art_fix():
        raise HTTPException(409, "A scan is already running")
    return scanner.STATE.snapshot()


@router.get("/missing-art")
def missing_art():
    """Games with no box art, per system (visible ones only)."""
    rows = db.q("SELECT id, system_id, title, file_name FROM games WHERE cover IS NULL AND dup_of IS NULL ORDER BY system_id, sort_title")
    return rows


@router.post("/dedupe")
def run_dedupe():
    return {"hidden": scanner.dedupe()}


class SettingsIn(BaseModel):
    ice: dict | None = None
    hide_duplicates: bool | None = None
    registration_mode: str | None = None   # closed | open
    registration_open: bool | None = None
    site_name: str | None = None
    github_token: str | None = None
    discogs_token: str | None = None
    setup_complete: bool | None = None
    ranks: dict | None = None
    update_check: bool | None = None
    support_link: bool | None = None       # show "Support RcadeStation" (Ko-fi) links
    show_all_systems: bool | None = None   # list every playable system, even with no games yet
    igdb: dict | None = None               # {client_id, client_secret}: time to beat (igdb.py)
    ra_site: dict | None = None            # {username, key}: RetroAchievements times for viewers without their own key (beat.py)
    translate: dict | None = None          # live translation service and keys (translate.py)
    library_watch: dict | None = None      # {enabled, minutes}: new games show up by themselves (watch.py)


def registration_mode() -> str:
    m = db.get_setting("registration_mode")
    if m:
        return "open" if m == "code" else m   # invite codes were removed
    return "open" if db.get_setting("registration_open", False) else "closed"


@router.get("/settings")
def get_settings():
    from .ranks import get_ranks
    return {"registration_open": db.get_setting("registration_open", False),
            "registration_mode": registration_mode(),
            "hide_duplicates": db.get_setting("hide_duplicates", True),
            "ice": {**(db.get_setting("ice", {}) or {}), "turn_pass": "••••••" if (db.get_setting("ice", {}) or {}).get("turn_pass") else ""},
            "duplicates_hidden": db.q1("SELECT COUNT(*) n FROM games WHERE dup_of IS NOT NULL")["n"],
            "site_name": db.get_setting("site_name", "RcadeStation"),
            "github_token": "••••••" if db.get_setting("github_token") else "",
            "discogs_token": "••••••" if db.get_setting("discogs_token") else "",
            "igdb": {"client_id": (db.get_setting("igdb", {}) or {}).get("client_id", ""),
                     "client_secret": "••••••" if (db.get_setting("igdb", {}) or {}).get("client_secret") else ""},
            "ra_site": {"username": (db.get_setting("ra_site", {}) or {}).get("username", ""),
                        "key": "••••••" if (db.get_setting("ra_site", {}) or {}).get("key") else ""},
            "translate": translate_config(),
            "library_watch": watch_settings(),
            "setup_complete": db.get_setting("setup_complete", False),
            "ranks": get_ranks(),
            "support_link": db.get_setting("support_link", True) is not False,
            "show_all_systems": db.get_setting("show_all_systems", True) is not False}


@router.put("/settings")
def put_settings(body: SettingsIn):
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "github_token":
            if v.startswith("•"):
                continue
            from .scraper import valid_github_token
            if v and not valid_github_token(v.strip()):
                raise HTTPException(400, "That doesn't look like a GitHub token (they start with ghp_ or github_pat_).")
            v = v.strip()
        if k == "discogs_token":
            if v.startswith("•"):
                continue
            v = v.strip()[:200]
        if k == "ice":
            old = db.get_setting("ice", {}) or {}
            if str(v.get("turn_pass", "")).startswith("•"):
                v["turn_pass"] = old.get("turn_pass", "")
            v = {kk: str(v.get(kk, ""))[:2000] for kk in ("stun", "turn_url", "turn_user", "turn_pass")}
        if k == "igdb":
            old = db.get_setting("igdb", {}) or {}
            sec = str(v.get("client_secret", old.get("client_secret", ""))).strip()
            if sec.startswith("•"):
                sec = old.get("client_secret", "")
            v = {"client_id": str(v.get("client_id", old.get("client_id", ""))).strip()[:200], "client_secret": sec[:200]}
            from . import igdb
            igdb.reset()
            if v != old:   # new credentials: look games up again
                db.run("DELETE FROM beat_times WHERE igdb_id IS NULL")
        if k == "ra_site":
            old = db.get_setting("ra_site", {}) or {}
            key = str(v.get("key", old.get("key", ""))).strip()
            if key.startswith("•"):
                key = old.get("key", "")
            v = {"username": str(v.get("username", old.get("username", ""))).strip()[:100], "key": key[:200]}
            if v != old:   # games with no times yet: try again with the new key
                db.run("DELETE FROM ra_progress WHERE ra_id IS NULL")
        if k == "library_watch":
            from .watch import clean as clean_watch
            v = clean_watch(v)
        if k == "translate":
            from .translate import clean_config
            v = clean_config(v)
        if k == "ranks":
            from .ranks import clean
            try:
                v = clean(v)
            except ValueError as e:
                raise HTTPException(400, str(e))
        if k == "registration_mode" and v not in ("closed", "open"):
            raise HTTPException(400, "Unknown sign-up mode")
        db.set_setting(k, v)
    if body.registration_mode is not None:  # keep the old flag in step
        db.set_setting("registration_open", body.registration_mode != "closed")
    if body.github_token is not None:
        scraper._http = None
    return get_settings()


@router.get("/users")
def users():
    return db.q("SELECT id, username, email, is_admin, avatar, created_at, last_seen FROM users ORDER BY id")


class NewUser(BaseModel):
    username: str
    password: str
    email: str | None = None
    is_admin: bool = False


@router.post("/users")
def add_user(body: NewUser):
    from .auth import create_user, clean_email
    create_user(body.username, body.password, body.is_admin, email=clean_email(body.email))
    return users()


class UserPatch(BaseModel):
    is_admin: bool | None = None
    password: str | None = None


@router.patch("/users/{uid}")
async def patch_user(uid: int, body: UserPatch, me: dict = Depends(require_admin)):
    from .auth import hash_pw
    if body.is_admin is not None:
        if uid == me["id"] and not body.is_admin:
            raise HTTPException(400, "You can't remove your own admin rights")
        db.run("UPDATE users SET is_admin=? WHERE id=?", (int(body.is_admin), uid))
        from .lobby import hub
        hub.presence_changed()   # player lists show admins as their own group
    if body.password:
        if len(body.password) < 6:
            raise HTTPException(400, "Password must be at least 6 characters")
        db.run("UPDATE users SET password_hash=? WHERE id=?", (hash_pw(body.password), uid))
        db.run("DELETE FROM sessions WHERE user_id=?", (uid,))   # a reset signs them out everywhere
    return users()


@router.delete("/users/{uid}")
def delete_user(uid: int, me: dict = Depends(require_admin)):
    if uid == me["id"]:
        raise HTTPException(400, "You can't delete yourself")
    db.run("DELETE FROM play_log WHERE user_id=?", (uid,))   # not tied to users by a foreign key
    db.run("DELETE FROM relay_members WHERE user_id=?", (uid,))   # out of every relay queue (their open turn runs out)
    db.run("DELETE FROM users WHERE id=?", (uid,))
    return users()


# ---------------------------------------------------------------- updates
@router.get("/update")
def update_status():
    from . import updates
    return updates.status()


@router.post("/update/check")
def update_check_now():
    from . import updates
    updates.check(force=True)
    return updates.status()


class DismissIn(BaseModel):
    version: str


@router.post("/update/dismiss")
def update_dismiss(body: DismissIn):
    """"Later": hide this version's notice (a newer one shows again)."""
    db.set_setting("update_dismissed", body.version)
    from . import updates
    return updates.status()


@router.post("/update/install")
def update_install():
    from . import updates
    st = updates.status()
    if not st["available"]:
        raise HTTPException(400, "Already up to date")
    r = updates.install()
    if r is None:
        raise HTTPException(503, "The updater helper isn't running. Update with: docker compose pull && docker compose up -d")
    return {**updates.status(), "started": r}
