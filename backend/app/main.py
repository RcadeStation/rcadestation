"""RcadeStation server."""
from __future__ import annotations

import logging
import os
import re

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
import mimetypes
from fastapi.staticfiles import StaticFiles

mimetypes.add_type("image/webp", ".webp")   # missing from some system mime tables
mimetypes.add_type("application/manifest+json", ".webmanifest")
from pydantic import BaseModel

from . import auth, db
from .api_admin import registration_mode, router as admin_router
from .api_library import router as library_router
from .api_contrib import router as contrib_router
from .uploads import router as uploads_router
from .ranks import get_ranks
from .lobby import router as lobby_router
from .relay import router as relay_router
from .config import CORES_DIR, EJS_DIR, MEDIA_DIR, STATIC_DIR

logging.basicConfig(level=os.environ.get("RCADE_LOG", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")

for noisy in ("smbprotocol", "smbclient", "httpx", "httpcore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

VERSION = "0.6.0-beta"
app = FastAPI(title="RcadeStation", version=VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.on_event("startup")
async def more_workers():
    """Game files, covers and saves are served by worker threads; the default 40 are too
    few for a big community (each disc streaming to a player holds one while it reads)."""
    import anyio.to_thread
    anyio.to_thread.current_default_thread_limiter().total_tokens = int(os.environ.get("RCADE_WORKERS", "200"))


@app.on_event("startup")
def resume_scraping():
    """Finish artwork/metadata for games left unscraped by an interrupted run."""
    from . import scanner
    from . import updates
    updates.start_background()  # "Update available" for admins
    from .watch import start_background as watch_library
    watch_library()             # new games in the library folders show up by themselves
    from .gameinfo import start_filler
    start_filler()              # platforms and origins for the discovery shelves (IGDB, when set up)
    from .soundrip_auto import start_background as overnight_rips
    overnight_rips()            # Sound Test's library fills itself at night, when an admin turns it on
    from .boottest import token as boottest_token
    boottest_token()            # the secret the boot test runner reads from the data folder
    from .cores import seed_bundled
    copied = seed_bundled()     # patched cores shipped in the image
    if copied:
        logging.getLogger("rcade").info("installed bundled cores: %s", ", ".join(copied))
    if db.q1("SELECT 1 FROM games LIMIT 1"):
        if not scanner.mark_japanese_titles():   # (it ends with dedupe itself)
            scanner.dedupe()
    # arcade genres/hardware/series from FBNeo's driver list (fills games that predate it)
    from .arcade_meta import backfill
    backfill()
    # measure cover shapes now so the first library page doesn't wait for it
    import threading
    from .api_library import _cover_aspects
    threading.Thread(target=_cover_aspects, daemon=True).start()
    # the Japanese screen reader's models, when translation is on (a first screen waits ~1.3 s otherwise)
    from .translate import config as translate_config
    if translate_config()["provider"] != "off":
        from .screenocr import warm
        threading.Thread(target=warm, daemon=True, name="ocr-warm").start()
    if db.q1("SELECT 1 FROM games WHERE scraped_at IS NULL LIMIT 1"):
        scanner.run_scrape_only()


@app.on_event("startup")
async def start_relays():
    """Pass the controller: end turns that ran out and skip offers nobody took."""
    from . import relay
    relay.start_background()


TEXT_PATHS = re.compile(r"/api/games/\d+/(ocr-screen|ocr|translate|text-report)")

@app.middleware("http")
async def read_only_guard(request: Request, call_next):
    """The boot test browser (a "bt." session, see boottest.py) only looks: it may
    load pages, games and BIOS files, and every change it tries is refused."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and (request.cookies.get(auth.COOKIE) or "").startswith("bt."):
        # (the translator's nightly trials: reading the screen, translating, reporting what it missed;
        # only while a run is open, and the translations it may ask for are counted, see translate.py)
        if not (TEXT_PATHS.fullmatch(request.url.path) and db.q1("SELECT 1 FROM boot_runs WHERE finished_at IS NULL")):
            return JSONResponse({"detail": "The boot test browser can't change anything"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def lan_origins(request: Request, call_next):
    """Notes the local-network addresses the server is opened at (fastpath.py: the app's direct route)."""
    try:
        fastpath.note_origin(request)
    except Exception:  # noqa: BLE001 (never in the way of a request)
        pass
    return await call_next(request)


@app.middleware("http")
async def isolation_headers(request: Request, call_next):
    """Cross-origin isolation enables SharedArrayBuffer, which threaded cores (PSP) need.
    Everything is served from this origin, so require-corp costs nothing."""
    resp: Response = await call_next(request)
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    resp.headers.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    return resp


# ---------------------------------------------------------------- status + auth
@app.get("/api/status")
def status(request: Request):
    u = auth.current_user(request)
    has_users = db.q1("SELECT 1 FROM users LIMIT 1") is not None
    return {
        "version": VERSION,
        # A testbed (RCADE_TESTBED=1) also lists features that aren't released yet.
        "testbed": os.environ.get("RCADE_TESTBED", "") not in ("", "0", "false"),
        "translation": translate.config()["provider"] != "off",
        "site_name": db.get_setting("site_name", "RcadeStation"),
        "ranks": get_ranks(),   # names and colors of the ranks
        "support_link": db.get_setting("support_link", True) is not False,
        "needs_admin": not has_users,
        "setup_complete": db.get_setting("setup_complete", False),
        "registration_open": registration_mode() != "closed",
        "registration_mode": registration_mode(),
        "user": ({"id": u["id"], "username": u["username"], "is_admin": bool(u["is_admin"]), "avatar": u["avatar"],
                  "rank": u["rank"] or ""} if u else None),
    }


class Creds(BaseModel):
    username: str
    password: str
    email: str | None = None


@app.post("/api/setup/admin")
def setup_admin(body: Creds, request: Request):
    with db._write_lock:
        if db.q1("SELECT 1 FROM users LIMIT 1"):
            raise HTTPException(409, "Setup already done")
        uid = auth.create_user(body.username, body.password, is_admin=True)
    resp = JSONResponse({"ok": True})
    auth.start_session(resp, request, uid)
    return resp


@app.post("/api/auth/login")
def login(body: Creds, request: Request):
    who = body.username.strip()
    keys = ("ip:" + auth.client_ip(request), "user:" + who.lower())
    auth.check_throttle(*keys)
    u = db.q1("SELECT id, password_hash FROM users WHERE username=? OR (email IS NOT NULL AND email=? COLLATE NOCASE)", (who, who))
    if not u or not auth.check_pw(u["password_hash"], body.password):
        auth.note_failure(*keys)
        raise HTTPException(401, "Wrong username, email or password")
    auth.clear_failures(keys[1])
    resp = JSONResponse({"ok": True})
    auth.start_session(resp, request, u["id"])
    return resp


@app.post("/api/auth/register")
def register(body: Creds, request: Request):
    if registration_mode() == "closed":
        raise HTTPException(403, "Sign-ups are closed. Ask the admin for an account.")
    ip = auth.client_ip(request)
    auth.signup_allowed(ip)
    uid = auth.create_user(body.username.strip(), body.password, email=auth.clean_email(body.email, required=True))
    auth.note_signup(ip)                    # (a name already taken doesn't count)
    resp = JSONResponse({"ok": True})
    auth.start_session(resp, request, uid)
    return resp


@app.post("/api/auth/logout")
def logout(request: Request):
    resp = JSONResponse({"ok": True})
    auth.end_session(resp, request)
    return resp


class EmailIn(BaseModel):
    email: str


@app.get("/api/me/account")
def my_account(request: Request):
    u = auth.require_user(request)
    r = db.q1("SELECT username, email, created_at FROM users WHERE id=?", (u["id"],))
    return r


@app.put("/api/me/email")
def change_email(body: EmailIn, request: Request):
    u = auth.require_user(request)
    email = auth.clean_email(body.email, required=True)
    if db.q1("SELECT 1 FROM users WHERE email=? COLLATE NOCASE AND id<>?", (email, u["id"])):
        raise HTTPException(409, "Another account already uses that email")
    db.run("UPDATE users SET email=? WHERE id=?", (email, u["id"]))
    return {"email": email}


class NameIn(BaseModel):
    username: str


@app.put("/api/me/username")
async def change_username(body: NameIn, request: Request):
    u = auth.require_user(request)
    name = (body.username or "").strip()
    if not auth.USERNAME_RE.match(name):
        raise HTTPException(400, "Usernames are 2-32 letters, numbers, dot, dash or underscore")
    # names are compared without case, so nobody can pose as "alice" next to "Alice"
    if db.q1("SELECT 1 FROM users WHERE username=? COLLATE NOCASE AND id<>?", (name, u["id"])):
        raise HTTPException(409, "That username is taken")
    db.run("UPDATE users SET username=? WHERE id=?", (name, u["id"]))
    from .lobby import refresh_user
    refresh_user(u["id"])
    return {"username": name}


class PwChange(BaseModel):
    current: str
    new: str


@app.put("/api/me/password")
def change_pw(body: PwChange, request: Request):
    u = auth.require_user(request)
    row = db.q1("SELECT password_hash FROM users WHERE id=?", (u["id"],))
    if not auth.check_pw(row["password_hash"], body.current):
        raise HTTPException(400, "Current password is wrong")
    if len(body.new) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    db.run("UPDATE users SET password_hash=? WHERE id=?", (auth.hash_pw(body.new), u["id"]))
    # sign out everywhere else (this browser stays signed in)
    db.run("DELETE FROM sessions WHERE user_id=? AND token<>?", (u["id"], auth.token_key(request.cookies.get(auth.COOKIE, ""))))
    return {"ok": True}


class AvatarIn(BaseModel):
    avatar: str


@app.put("/api/me/avatar")
async def set_avatar(body: AvatarIn, request: Request):  # async: notifies live connections
    import re
    u = auth.require_user(request)
    if not re.fullmatch(r"(inv|pad):[a-z0-9_-]{1,24}:[0-9]{1,3}", body.avatar or ""):
        raise HTTPException(400, "Unknown avatar")
    db.run("UPDATE users SET avatar=? WHERE id=?", (body.avatar, u["id"]))
    from .lobby import refresh_user
    refresh_user(u["id"])
    return {"avatar": body.avatar}


@app.put("/api/me/avatar/upload")
async def upload_avatar(request: Request):
    """Use your own picture: cropped square, resized to 256px, stored as WebP."""
    import io
    import time as _t
    from PIL import Image, ImageOps
    from .config import MEDIA_DIR
    u = auth.require_user(request)
    data = await request.body()
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Pick an image up to 10 MB")
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGBA")
        im = ImageOps.fit(im, (256, 256), Image.LANCZOS)
    except Exception:
        raise HTTPException(400, "That file isn't an image I can use")
    d = MEDIA_DIR / "avatars"
    d.mkdir(parents=True, exist_ok=True)
    im.save(d / f"{u['id']}.webp", "WEBP", quality=88)
    avatar = f"img:{u['id']}:{int(_t.time())}"
    db.run("UPDATE users SET avatar=? WHERE id=?", (avatar, u["id"]))
    from .lobby import refresh_user
    refresh_user(u["id"])
    return {"avatar": avatar}


app.include_router(lobby_router)
app.include_router(relay_router)
from . import fastpath  # noqa: E402
app.include_router(fastpath.router)
from . import adhoc  # noqa: E402
app.include_router(adhoc.router)
from . import netpacket  # noqa: E402
app.include_router(netpacket.router)
from . import edenroom  # noqa: E402
app.include_router(edenroom.router)
app.include_router(admin_router)
app.include_router(library_router)
app.include_router(contrib_router)
app.include_router(uploads_router)
from . import boottest  # noqa: E402
app.include_router(boottest.runner)
app.include_router(boottest.admin)
from . import coreupdate  # noqa: E402
app.include_router(coreupdate.builder)
app.include_router(coreupdate.admin)
from . import borders  # noqa: E402
app.include_router(borders.admin)
from . import translate  # noqa: E402
app.include_router(translate.router)
from . import textlog  # noqa: E402
app.include_router(textlog.router)
from . import soundtest  # noqa: E402
app.include_router(soundtest.router)
from . import soundrip  # noqa: E402
app.include_router(soundrip.router)
from . import soundrip_auto  # noqa: E402
app.include_router(soundrip_auto.router)
from . import ocr  # noqa: E402
app.include_router(ocr.router)
from . import screenocr  # noqa: E402
app.include_router(screenocr.router)
from . import ps3cache  # noqa: E402
app.include_router(ps3cache.router)

# Site-local extensions: modules in app/local/ (kept out of releases) get setup(app).
import importlib
import importlib.util
import pkgutil
if importlib.util.find_spec(".local", __package__):
    _local = importlib.import_module(".local", __package__)
    for _m in sorted(pkgutil.iter_modules(_local.__path__), key=lambda m: m.name):
        importlib.import_module(f"{_local.__name__}.{_m.name}").setup(app)


# ---------------------------------------------------------------- static
class CachedStatic(StaticFiles):
    def __init__(self, *a, max_age=86400, **kw):
        super().__init__(*a, **kw)
        self.max_age = max_age

    def file_response(self, *a, **kw):
        r = super().file_response(*a, **kw)
        r.headers["Cache-Control"] = f"public, max-age={self.max_age}"
        return r


@app.get("/ejsv/{ver}/{path:path}", include_in_schema=False)
def ejs_versioned(ver: str, path: str, request: Request):
    """EmulatorJS under a versioned path (see cores.version()): cacheable for
    good, because a new core install means a new path. A "cand-" path is the
    boot test browser trying a candidate core (see coreupdate.py)."""
    parts = path.split("/")
    cand = ver.startswith("cand-")
    if cand and not (request.cookies.get(auth.COOKIE) or "").startswith("bt."):
        raise HTTPException(404)
    if len(parts) == 3 and parts[:2] == ["data", "cores"]:
        f = cand and coreupdate.candidate_file(ver, parts[2])
        r = FileResponse(f) if f else _core_file(parts[2])
    elif len(parts) == 4 and parts[:3] == ["data", "cores", "reports"]:
        f = cand and coreupdate.candidate_file(ver, parts[3], "reports")
        r = FileResponse(f) if f else _core_file(parts[3], "reports")
    else:
        f = (EJS_DIR / path).resolve()
        if EJS_DIR.resolve() not in f.parents or not f.is_file():
            raise HTTPException(404)
        r = FileResponse(f)
    r.headers["Cache-Control"] = "private, no-store" if cand else "public, max-age=31536000, immutable"
    return r


@app.get("/ejs/data/cores/reports/{name}", include_in_schema=False)
def core_report(name: str):
    return _core_file(name, "reports")


@app.get("/ejs/data/cores/{name}", include_in_schema=False)
def core_file(name: str):
    return _core_file(name)


def _core_file(name: str, sub: str = ""):
    """Cores built by cores/build.sh (patched for rollback netplay) live in the
    data volume and win over the stock EmulatorJS cores of the same name.
    Not a route itself: `sub` must never come from a request."""
    if sub not in ("", "reports") or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name.startswith("."):
        raise HTTPException(404)
    for d in (CORES_DIR, EJS_DIR / "data" / "cores"):
        base = (d / sub).resolve()
        f = (base / name).resolve()
        if f.parent != base:
            continue
        if f.is_file():
            # short cache: a rebuilt core must reach every player at once,
            # since rollback needs identical cores on both ends
            return FileResponse(f, headers={"Cache-Control": "public, max-age=300"})
    raise HTTPException(404)


app.mount("/media", CachedStatic(directory=MEDIA_DIR, max_age=30 * 86400), name="media")
if EJS_DIR.exists():
    app.mount("/ejs", CachedStatic(directory=EJS_DIR, max_age=7 * 86400), name="ejs")
if (STATIC_DIR / "assets").exists():
    app.mount("/assets", CachedStatic(directory=STATIC_DIR / "assets", max_age=365 * 86400), name="assets")


@app.get("/soundtest/v/{ver}/{name}", include_in_schema=False)
def soundtest_file(ver: str, name: str):
    """Sound Test's player files under a build-versioned path (frontend/vite.config.js): the
    version changes whenever any of them does, so they can be cached for good."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name.startswith("."):
        raise HTTPException(404)
    f = STATIC_DIR / "soundtest" / name
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    f = (STATIC_DIR / path).resolve()
    if path and f.is_file() and STATIC_DIR.resolve() in f.parents:
        if path.startswith("soundtest/"):
            # Sound Test's player is several files that must match (st.wasm + its JS):
            # revalidate every time (cheap, ETag) so a browser never mixes two versions
            return FileResponse(f, headers={"Cache-Control": "no-cache"})
        return FileResponse(f)
    if path.startswith("player"):
        return FileResponse(STATIC_DIR / "player.html", headers={"Cache-Control": "no-cache"})
    index = STATIC_DIR / "index.html"
    if not index.exists():
        return JSONResponse({"error": "frontend not built"}, status_code=500)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
