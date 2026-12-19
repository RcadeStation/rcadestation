"""Safe core updates: patched cores are rebuilt when their upstream source
changes, boot-tested, and installed only when the new build passes.

The builder is a small optional container next to the build image
(tools/coreupdate, the `rcadestation-coreupdate` service). Like the boot test
runner it proves itself with data/.boottest-token and asks this server what to
do about every ten minutes. Once a night (Settings > Boot tests) the answer is
"check": for each installed patched core it is given the source commit the
installed build came from. It asks upstream for the newest commit, rebuilds
the cores that changed (cores/build.sh, COMMIT=<sha>), uploads each new build
here as a *candidate*, and asks for a test.

Candidates wait in data/cores-candidate, apart from the cores players get.
The next boot test run ("core update") boots every system that uses a
candidate core, and only the test browser is handed the candidate (see
play() in api_library.py and ejs_versioned() in main.py). When the run ends
each candidate is judged on its own:

  * every tested system passed (skipped ones, a missing BIOS, don't count, but
    at least one system must have passed), and
  * where the game uses rollback netplay, the build is still exact: a state
    played forward twice from the same point gives the same state (unless the
    installed build wasn't exact for that game either), and
  * it isn't slower: the test browser boots each game with the installed core
    too, right before the candidate, and compares the main thread's time per
    frame (SLOWER_RATIO and SLOWER_MS, both must be exceeded) and the frame rate.

A build that passes replaces the installed one (which is kept in
data/cores-previous, so an admin can put it back). A build that fails is
dropped and its commit remembered, so it isn't rebuilt every night; the next
upstream change gets a new try.

Cores whose patches were written against one source commit (N64, PSP) are
updated the same way: a newer commit the patch no longer fits stops the build,
which is recorded as "build failed" and leaves the installed core alone. The
PSP core is a threads-only build (cores/build_ppsspp.sh, one file, no rollback),
see THREAD_CORES.
"""
from __future__ import annotations

import json
import shutil
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from . import db
from .auth import require_admin
from .boottest import require_runner, _slot
from .config import CORES_DIR, DATA_DIR
from .systems import SYSTEMS

CANDIDATE_DIR = DATA_DIR / "cores-candidate"
PREVIOUS_DIR = DATA_DIR / "cores-previous"
DEFAULTS = {"enabled": True, "hour": 2}
# cores an admin wants left alone. C64 (vice_x64; vice_x64sc before), Amiga (puae) and DS (desmume)
# are rebuilt only for speed, at the commits of the stock EmulatorJS builds they
# replace (cores/build.sh REV): newer upstream commits could change their save
# states, so they move only when someone rebuilds them on purpose.
HELD: set[str] = {"vice_x64", "vice_x64sc", "puae", "desmume"}
# threads-only builds: one file, built by cores/build_ppsspp.sh, no rollback netplay
THREAD_CORES = {"ppsspp"}
KEEP_LOG = 200
SLOWER_RATIO = 1.25     # a candidate taking 25% longer per frame...
SLOWER_MS = 1.0         # ...and at least 1 ms more is too slow
SLOWER_FPS = 3.0        # so is one that runs 3+ frames a second slower
MAX_FILE = 200 * 1024 * 1024

_builder_seen = {"at": 0, "version": ""}


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS core_updates (core TEXT PRIMARY KEY, installed TEXT, installed_at INTEGER,"
              " candidate TEXT, candidate_at INTEGER, rejected TEXT, checked_at INTEGER, upstream TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS core_update_log (id INTEGER PRIMARY KEY, core TEXT NOT NULL, source TEXT,"
              " at INTEGER NOT NULL, result TEXT NOT NULL, note TEXT, run_id INTEGER)")


def files(core: str) -> list[str]:
    if core in THREAD_CORES:
        return [f"{core}-thread-wasm.data", f"reports/{core}.json"]
    return [f"{core}-wasm.data", f"{core}-legacy-wasm.data", f"reports/{core}.json"]


def _patched(rep: dict, core: str) -> bool:
    return bool(rep.get("fixes") == "rcade" if core in THREAD_CORES else rep.get("rcade"))


def _report(d, core: str) -> dict:
    try:
        return json.loads((d / "reports" / f"{core}.json").read_text())
    except (OSError, ValueError):
        return {}


def installed_cores() -> list[str]:
    """Patched cores in CORES_DIR that the updater looks after."""
    out = []
    for rep in sorted((CORES_DIR / "reports").glob("*.json")):
        c = rep.stem
        if c in HELD or not _patched(_report(CORES_DIR, c), c):
            continue
        if all((CORES_DIR / f).is_file() for f in files(c)):
            out.append(c)
    return out


def _row(core: str) -> dict:
    return db.q1("SELECT * FROM core_updates WHERE core=?", (core,)) or {"core": core}


def _save(core: str, **kw) -> None:
    db.run("INSERT OR IGNORE INTO core_updates(core) VALUES(?)", (core,))
    sets = ", ".join(f"{k}=?" for k in kw)
    db.run(f"UPDATE core_updates SET {sets} WHERE core=?", (*kw.values(), core))


def _log(core: str, source: str | None, result: str, note: str = "", run_id: int | None = None) -> None:
    db.run("INSERT INTO core_update_log(core, source, at, result, note, run_id) VALUES(?,?,?,?,?,?)",
           (core, source, int(time.time()), result, note[:2000] or None, run_id))
    db.run("DELETE FROM core_update_log WHERE id NOT IN (SELECT id FROM core_update_log ORDER BY id DESC LIMIT ?)",
           (KEEP_LOG,))


def installed_source(core: str) -> str | None:
    """The source commit the installed build came from (its report, else our own record)."""
    return _report(CORES_DIR, core).get("source") or _row(core).get("installed")


def systems_of(core: str) -> list[str]:
    return [s.id for s in SYSTEMS if s.core == core]


# ---------------------------------------------------------------- candidates
def candidates() -> list[str]:
    """Cores with a complete candidate build waiting."""
    return [r["core"] for r in db.q("SELECT core FROM core_updates WHERE candidate IS NOT NULL ORDER BY core")
            if all((CANDIDATE_DIR / f).is_file() for f in files(r["core"]))]


def under_test() -> list[str]:
    """Candidate cores of the boot test run going on now (the test browser gets these)."""
    r = db.q1("SELECT candidates FROM boot_runs WHERE finished_at IS NULL AND trigger='candidate'")
    try:
        return json.loads(r["candidates"]) if r and r["candidates"] else []
    except ValueError:
        return []


def candidate_version(core: str) -> str:
    """A path segment for the candidate's files, so no cache mixes it up with the installed core."""
    import hashlib
    h = hashlib.sha1(core.encode())
    for f in files(core):
        try:
            st = (CANDIDATE_DIR / f).stat()
            h.update(f"{f}:{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            pass
    return "cand-" + h.hexdigest()[:10]


def candidate_file(ver: str, name: str, sub: str = ""):
    """A candidate core file behind a cand-* path, or None (then the installed one is served)."""
    for core in under_test():
        if candidate_version(core) == ver and (f"{sub}/{name}" if sub else name) in files(core):
            f = CANDIDATE_DIR / sub / name
            return f if f.is_file() else None
    return None


def test_request() -> dict | None:
    """A boot test run the builder asked for: {"cores": [...], "systems": [...]}."""
    req = db.get_setting("coreupdate_test")
    cores = [c for c in (req or {}).get("cores", []) if c in candidates()]
    if not cores:
        return None
    systems = sorted({s for c in cores for s in systems_of(c)})
    return {"cores": cores, "systems": systems}


def judge(run_id: int) -> None:
    """A core-update run ended: install each candidate that passed, drop the rest."""
    run = db.q1("SELECT * FROM boot_runs WHERE id=?", (run_id,))
    try:
        cores = json.loads(run["candidates"] or "[]") if run else []
    except ValueError:
        cores = []
    for core in cores:
        row = _row(core)
        source = row.get("candidate")
        if not source:
            continue
        ok, note = _verdict(run_id, core)
        if ok:
            try:
                install(core)
            except OSError as e:
                ok, note = False, f"Couldn't install it: {e}"
        if ok:
            _save(core, installed=source.split("@")[0], installed_at=int(time.time()), candidate=None, candidate_at=None,
                  rejected=None)
            _log(core, source, "installed", note, run_id)
        else:
            _save(core, rejected=source, candidate=None, candidate_at=None)
            _log(core, source, "rejected", note, run_id)
        _drop_candidate(core)


def abandon(run_id: int) -> None:
    """A core-update run that never finished (the runner restarted): its candidates
    are dropped untested and built again on the next check."""
    run = db.q1("SELECT candidates FROM boot_runs WHERE id=?", (run_id,))
    try:
        cores = json.loads(run["candidates"] or "[]") if run else []
    except ValueError:
        cores = []
    for core in cores:
        src = _row(core).get("candidate")
        if src:
            _save(core, candidate=None, candidate_at=None)
            _log(core, src, "untested", "The test run didn't finish; it's built again next time", run_id)
        _drop_candidate(core)


def _verdict(run_id: int, core: str) -> tuple[bool, str]:
    rows = db.q("SELECT * FROM boot_results WHERE run_id=? AND core=?", (run_id, core))
    if not rows:
        return False, "No system using this core was tested"
    bad, passed, notes = [], 0, []
    for r in rows:
        if r["status"] == "skipped":
            continue
        if r["status"] != "pass":
            bad.append(f"{r['system_id']}: {r['status']}" + (f" ({r['error']})" if r["error"] else ""))
            continue
        passed += 1
        slow = _slower(r)
        if slow:
            bad.append(f"{r['system_id']}: {slow}")
            continue
        if r["ms_frame"] is not None and r["base_ms"] is not None:
            notes.append(f"{r['system_id']}: {r['ms_frame']:.1f} ms/frame (was {r['base_ms']:.1f})")
        if r["exact"] == 0:
            base = db.q1("SELECT r.exact FROM boot_results r JOIN boot_runs b ON b.id=r.run_id WHERE r.system_id=?"
                         " AND b.trigger<>'candidate' AND r.exact IS NOT NULL ORDER BY r.run_id DESC LIMIT 1",
                         (r["system_id"],))
            if base and base["exact"] == 0:
                notes.append(f"{r['system_id']}: not exact, like the installed build")
            else:
                bad.append(f"{r['system_id']}: no longer exact for rollback netplay")
        elif r["exact"] == 1:
            notes.append(f"{r['system_id']}: exact")
    if bad:
        return False, "; ".join(bad)
    if not passed:
        return False, "Every system was skipped (missing BIOS files)"
    return True, f"{passed} system{'s' if passed != 1 else ''} passed" + (f"; {', '.join(notes)}" if notes else "")


def _slower(r: dict) -> str:
    """Why a candidate counts as slower than the installed core, or ""."""
    ms, base = r.get("ms_frame"), r.get("base_ms")
    if ms is not None and base is not None and ms > base * SLOWER_RATIO and ms - base > SLOWER_MS:
        return f"slower: {ms:.1f} ms per frame, the installed core {base:.1f}"
    fps, bfps = r.get("fps"), r.get("base_fps")
    if fps is not None and bfps is not None and bfps - fps >= SLOWER_FPS:
        return f"slower: {fps:.0f} fps, the installed core {bfps:.0f}"
    return ""


def _copy_set(core: str, src, dst) -> None:
    (dst / "reports").mkdir(parents=True, exist_ok=True)
    for f in files(core):
        tmp = dst / (f + ".tmp")
        shutil.copyfile(src / f, tmp)
        tmp.replace(dst / f)


def install(core: str) -> None:
    """Candidate → CORES_DIR; the build it replaces → PREVIOUS_DIR."""
    if all((CORES_DIR / f).is_file() for f in files(core)):
        _copy_set(core, CORES_DIR, PREVIOUS_DIR)
    _copy_set(core, CANDIDATE_DIR, CORES_DIR)
    _forget_seed(core)


def _forget_seed(core: str) -> None:
    """A core installed here counts as built locally: a newer image leaves it alone (see cores.seed_bundled)."""
    f = CORES_DIR / ".seeded.json"
    try:
        seeded = json.loads(f.read_text())
    except (OSError, ValueError):
        return
    if seeded.pop(core, None) is not None:
        f.write_text(json.dumps(seeded, indent=1))


def _drop_candidate(core: str) -> None:
    for f in files(core):
        (CANDIDATE_DIR / f).unlink(missing_ok=True)


# ---------------------------------------------------------------- settings + schedule
def settings() -> dict:
    s = {**DEFAULTS, **(db.get_setting("coreupdate", {}) or {})}
    s["hour"] = max(0, min(23, int(s.get("hour", 2))))
    return s


def due(now: float) -> bool:
    s = settings()
    asked = db.get_setting("coreupdate_check_request") is not None
    if not asked and not (s["enabled"] and _nightly_due(now, s["hour"])):
        return False
    return not candidates()        # a test of the last builds is still to come


def _nightly_due(now: float, hour: int) -> bool:
    slot = _slot(now, hour)
    last = db.get_setting("coreupdate_last_check", 0) or 0
    return last < slot and now - slot < 6 * 3600


# ---------------------------------------------------------------- the builder's API
builder = APIRouter(prefix="/api/coreupdate", dependencies=[Depends(require_runner)])


class PlanIn(BaseModel):
    version: str = ""


@builder.post("/plan")
def plan(body: PlanIn):
    now = int(time.time())
    _builder_seen.update(at=now, version=body.version[:200])
    if not due(now):
        return {"due": False}
    db.set_setting("coreupdate_last_check", now)
    db.set_setting("coreupdate_check_request", None)
    cores = []
    for c in installed_cores():
        r = _row(c)
        cores.append({"core": c, "installed": installed_source(c), "rejected": r.get("rejected"),
                      "patch": _report(CORES_DIR, c).get("patch") or "",
                      "kind": "thread" if c in THREAD_CORES else "rollback"})
    return {"due": True, "cores": cores}


class CheckedIn(BaseModel):
    core: str
    upstream: str | None = None
    result: str                  # "unchanged" | "build_failed" | "upstream_failed"
    note: str = ""


@builder.post("/checked")
def checked(body: CheckedIn):
    if body.core not in installed_cores() or body.result not in ("unchanged", "build_failed", "upstream_failed"):
        raise HTTPException(400, "Unknown core or result")
    _save(body.core, checked_at=int(time.time()), upstream=(body.upstream or "").split("@")[0] or None)
    if body.result == "build_failed":
        # remembered like a rejected build ("<sha>@<patch>"): tried again when upstream or the patch changes
        _save(body.core, rejected=body.upstream)
    if body.result != "unchanged":
        _log(body.core, body.upstream, body.result, body.note)
    return {"ok": True}


@builder.post("/candidate/{core}")
async def upload_candidate(core: str, source: str = Form(...), report: UploadFile = File(...), patch: str = Form(""),
                           normal: UploadFile | None = File(None), legacy: UploadFile | None = File(None),
                           thread: UploadFile | None = File(None), note: str = Form("")):
    if core not in installed_cores():
        raise HTTPException(400, "Not a core the updater looks after")
    rep = await report.read()
    try:
        r = json.loads(rep)
    except ValueError:
        raise HTTPException(400, "Bad report")
    if not _patched(r, core) or r.get("core") != core:
        raise HTTPException(400, "The report isn't for this core")
    parts = [(thread, f"{core}-thread-wasm.data")] if core in THREAD_CORES else \
        [(normal, f"{core}-wasm.data"), (legacy, f"{core}-legacy-wasm.data")]
    if any(up is None for up, _ in parts):
        raise HTTPException(400, "Core files missing")
    (CANDIDATE_DIR / "reports").mkdir(parents=True, exist_ok=True)
    _drop_candidate(core)
    for up, name in parts:
        tmp, n = CANDIDATE_DIR / (name + ".tmp"), 0
        with tmp.open("wb") as fh:
            while chunk := await up.read(1 << 20):
                n += len(chunk)
                if n > MAX_FILE:
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(413, "Too big")
                fh.write(chunk)
        if n < 1024:
            tmp.unlink(missing_ok=True)
            raise HTTPException(400, "Empty core file")
        tmp.replace(CANDIDATE_DIR / name)
    (CANDIDATE_DIR / "reports" / f"{core}.json").write_bytes(rep)
    now = int(time.time())
    # a build is known by its source commit and RcadeStation's patches ("<sha>@<patch>")
    key = source[:64] + (f"@{patch[:16]}" if patch else "")
    _save(core, candidate=key, candidate_at=now, checked_at=now, upstream=source[:64])
    _log(core, key, "built", note)
    return {"ok": True}


@builder.post("/test")
def request_test():
    """The builder is done for tonight: boot-test the candidates."""
    cores = candidates()
    db.set_setting("coreupdate_test", {"at": int(time.time()), "cores": cores} if cores else None)
    return {"ok": True, "cores": cores}


# ---------------------------------------------------------------- the admin page
admin = APIRouter(prefix="/api/admin/coreupdate", dependencies=[Depends(require_admin)])


@admin.get("")
def overview():
    cores = []
    for c in installed_cores() + sorted(HELD & {r.stem for r in (CORES_DIR / "reports").glob("*.json")}):
        r = _row(c)
        rep = _report(CORES_DIR, c)
        cores.append({"core": c, "held": c in HELD, "installed": installed_source(c), "installed_at": r.get("installed_at"),
                      "built": rep.get("buildEnd"), "candidate": r.get("candidate"), "rejected": r.get("rejected"),
                      "upstream": r.get("upstream"), "checked_at": r.get("checked_at"),
                      "can_revert": all((PREVIOUS_DIR / f).is_file() for f in files(c)),
                      "systems": systems_of(c)})
    log = db.q("SELECT * FROM core_update_log ORDER BY id DESC LIMIT 40")
    return {"settings": settings(), "cores": cores, "log": log,
            "requested": db.get_setting("coreupdate_check_request") is not None,
            "testing": under_test(), "waiting": candidates(),
            "builder": {"seen_at": _builder_seen["at"] or None, "version": _builder_seen["version"]}}


@admin.post("/check")
def check_now():
    db.set_setting("coreupdate_check_request", {"at": int(time.time())})
    return {"ok": True}


class SettingsIn(BaseModel):
    enabled: bool | None = None
    hour: int | None = None


@admin.put("/settings")
def put_settings(body: SettingsIn):
    s = settings()
    if body.enabled is not None:
        s["enabled"] = body.enabled
    if body.hour is not None:
        s["hour"] = max(0, min(23, body.hour))
    db.set_setting("coreupdate", s)
    return settings()


@admin.post("/{core}/revert")
def revert(core: str):
    """Put back the build an update replaced (they swap, so a second revert undoes the first)."""
    if core not in installed_cores() or not all((PREVIOUS_DIR / f).is_file() for f in files(core)):
        raise HTTPException(404, "No earlier build of this core")
    if core in under_test():
        raise HTTPException(409, "This core is being tested right now")
    old = installed_source(core)
    swap = DATA_DIR / "cores-swap"
    shutil.rmtree(swap, ignore_errors=True)
    _copy_set(core, CORES_DIR, swap)
    _copy_set(core, PREVIOUS_DIR, CORES_DIR)
    _copy_set(core, swap, PREVIOUS_DIR)
    shutil.rmtree(swap, ignore_errors=True)
    _forget_seed(core)
    src = _report(CORES_DIR, core).get("source")
    # the build taken out isn't installed again by the next check (only a newer upstream commit is)
    _save(core, installed=src, installed_at=int(time.time()), rejected=old)
    _log(core, src, "reverted", "Put back by an admin")
    return {"ok": True}
