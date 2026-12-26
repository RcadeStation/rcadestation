"""RcadeStation boot test runner: boots games in headless Chromium.

Runs as its own container (the `rcadestation-boottest` service in
docker-compose.yml). About once a minute it asks RcadeStation whether a run is
due; RcadeStation decides when (nightly at the hour set in Settings > Boot
tests, or right away after "Run now") and which games. Each game is opened in
the real player, in a fresh browser profile, as a read-only visitor, and the
result is reported back with a picture from the core. See backend/app/boottest.py.

Environment:
  RCADE_URL     RcadeStation as this container reaches it (default http://rcadestation:8080)
  RCADE_DATA    the data folder, mounted read-only, holding .boottest-token (default /data)
  RCADE_POLL    seconds between asking for a plan (default 60)
  RCADE_MAX_RUN seconds after which a run skips its remaining random games (default 7200)
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import Error as PWError, sync_playwright

VERSION = "6"
BASE = os.environ.get("RCADE_URL", "http://rcadestation:8080").rstrip("/")
TOKEN_FILE = Path(os.environ.get("RCADE_DATA", "/data")) / ".boottest-token"
MAX_RUN = int(os.environ.get("RCADE_MAX_RUN", "7200"))      # random games stop after this long
POLL = int(os.environ.get("RCADE_POLL", "60"))
WATCH = 30          # longest a game may take to show a picture, in seconds (the plan's "watch" can be longer)
# Speed is measured over the same stretch of the game every time, by its own
# frame counter: the scene, not the moment the clock started, decides the cost.
SPEED_FROM, SPEED_FRAMES = 480, 600
PRESS_EVERY = 240   # frames between presses of Start (disc systems)
log = logging.getLogger("rcade.boottest")

# One look at the core's own picture: is it more than one colour? Returned as
# base64 PNG so the admin page can show what the game looked like. fp is the
# picture as 40x30 grey levels (one hex digit each, darkest 0 to brightest f),
# to recognise it again.
SHOT_JS = """async () => {
  const gm = window.EJS_emulator?.gameManager;
  if (!gm) return null;
  let d;
  try { d = await Promise.race([gm.screenshot(), new Promise((r) => setTimeout(() => r(null), 3000))]); } catch { return null; }
  if (!d || !d.length) return null;
  const bmp = await createImageBitmap(new Blob([d], { type: "image/png" }));
  const look = (w, h) => {
    const c = new OffscreenCanvas(w, h), x = c.getContext("2d");
    x.imageSmoothingQuality = "high";
    x.drawImage(bmp, 0, 0, w, h);
    return x.getImageData(0, 0, w, h).data;
  };
  const px = look(80, 60), colours = new Set();
  for (let i = 0; i < px.length; i += 4) colours.add(((px[i] >> 4) << 8) | ((px[i + 1] >> 4) << 4) | (px[i + 2] >> 4));
  const g = look(40, 30);
  const grey = [];
  for (let i = 0; i < g.length; i += 4) grey.push(g[i] * 0.3 + g[i + 1] * 0.59 + g[i + 2] * 0.11);
  const lo = Math.min(...grey), span = Math.max(1, Math.max(...grey) - lo);
  const fp = grey.map((v) => Math.round(((v - lo) / span) * 15).toString(16)).join("");
  let s = "";
  for (let i = 0; i < d.length; i += 0x8000) s += String.fromCharCode.apply(null, d.subarray(i, i + 0x8000));
  return { colours: colours.size, png: btoa(s), fp };
}"""
STATE_JS = """() => {
  const b = window.__rcadeBoot || {};
  let frames = null;
  try { frames = window.EJS_emulator?.gameManager?.getFrameNum?.() ?? null; } catch {}
  return { state: b.state || "loading", error: b.error || "", startMs: b.startMs, frames };
}"""
# Speed: the time the page spends inside animation-frame callbacks (where the
# emulator runs its frames and draws) is collected; divided by the frames the
# game advanced, it gives milliseconds of main-thread work per emulated frame.
# Unlike the frame rate it isn't capped at 60, so it shows a core getting slower
# before players on weaker devices feel it. The slowest tenth of the callbacks
# is left out: those are the server being busy elsewhere, not the core.
# The rest of each frame is spent spinning (__rcadeSpin): with a light game the
# server's CPU would otherwise doze off and clock down, and the same core then
# measures two or three times slower from one night to the next.
RAF_JS = """(() => {
  const raf = window.requestAnimationFrame.bind(window);
  window.__rcadeRaf = null;
  window.__rcadeSpin = false;
  window.requestAnimationFrame = (cb) => raf((t) => {
    const s = performance.now();
    try { cb(t); } finally {
      window.__rcadeRaf?.push([t, performance.now() - s]);
      if (window.__rcadeSpin) while (performance.now() - t < 12);
    }
  });
})();"""
SPEED_JS = """async ([from, count]) => {
  const gm = window.EJS_emulator?.gameManager;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => gm.getFrameNum();
  const until = async (f, secs) => {
    const end = performance.now() + secs * 1000;
    while (frame() < f) { if (performance.now() > end) return false; await sleep(5); }
    return true;
  };
  if (!gm || !(await until(from - 120, 40))) return null;
  window.__rcadeSpin = true;                       // two seconds to warm up
  await until(from, 10);
  const f0 = frame(), t0 = performance.now();
  window.__rcadeRaf = [];
  await until(f0 + count, 45);
  const f1 = frame(), t1 = performance.now(), ticks = window.__rcadeRaf;
  window.__rcadeRaf = null;
  window.__rcadeSpin = false;
  if (f1 - f0 < count / 4) return null;
  // several callbacks can share one animation frame: add those up first
  const byTick = new Map();
  for (const [t, ms] of ticks) byTick.set(t, (byTick.get(t) || 0) + ms);
  const all = [...byTick.values()].sort((a, b) => a - b), kept = all.slice(0, Math.ceil(all.length * 0.9));
  const ms = kept.reduce((a, b) => a + b, 0) / ((f1 - f0) * (kept.length / all.length));
  return { ms: Math.round(ms * 100) / 100, fps: Math.round(((f1 - f0) * 10000) / (t1 - t0)) / 10 };
}"""
# Press Start every so many frames, for as long as the page lives: past the
# console's start-up screen ("press Start", a disc menu) and into the game.
# Counted in frames, so a core and its update see the same presses.
PRESS_JS = """(every) => {
  const gm = window.EJS_emulator?.gameManager;
  let next = every, down = false;
  // kept so the rollback check can stop it: a press landing in only one of its two
  // replays would make an exact core look inexact
  window.__rcadePress = setInterval(() => {
    const f = gm.getFrameNum();
    if (!down && f >= next) { gm.simulateInput(0, 3, 1); down = true; }
    else if (down && f >= next + 8) { gm.simulateInput(0, 3, 0); down = false; next += every; }
  }, 4);
}"""
SLOWER_RATIO, SLOWER_MS, SLOWER_FPS = 1.25, 1.0, 3.0      # same as coreupdate.py on the server


def looks_like(fp: str, idle: list[str]) -> bool:
    """Is this picture one of the "nothing loaded" screens? What counts is the
    writing (or drawing) on it: cells that only show the background or the border
    say nothing, so another mostly empty screen must not match."""
    a = [int(c, 16) for c in fp]
    for ref in idle:
        b = [int(c, 16) for c in ref]
        if len(a) != len(b):
            continue
        flat = {v for v in set(b) if b.count(v) >= len(b) * 0.1}
        ink = sum(v not in flat for v in b)
        off = sum(abs(x - y) >= 2 for x, y in zip(a, b))
        if ink >= 8 and off <= ink * 0.1:
            return True
    return False


# Rollback netplay needs a core whose states restore exactly. Played twice from
# the same loaded state (no input), the same number of frames must give the
# same state. Uses the step mode RcadeStation's patched cores export (sync.js).
EXACT_JS = """async (n) => {
  const M = window.EJS_emulator?.gameManager?.Module;
  if (!M || typeof M._rcade_step_mode !== "function") return { exact: null, why: "no step mode" };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const hash = () => {
    const s = M._rcade_serialize_size(), p = M._malloc(s);
    M._rcade_serialize(p, s);
    let x = 2166136261; const u = M.HEAPU8;
    for (let i = p; i < p + s; i++) x = Math.imul(x ^ u[i], 16777619);
    M._free(p);
    return x >>> 0;
  };
  const play = async (f) => {
    M._rcade_grant_frames(n);
    const t = performance.now();
    while (M._rcade_frame() < f + n) {
      if (performance.now() - t > 40000) throw new Error("frames stopped in step mode");
      await sleep(15);
    }
    return hash();
  };
  // no more Start presses (PRESS_JS), and the button let go, before the two replays
  if (window.__rcadePress) { clearInterval(window.__rcadePress); window.__rcadePress = null; }
  window.EJS_emulator.gameManager.simulateInput(0, 3, 0);
  M._rcade_step_mode(1);
  await sleep(200);
  const size = M._rcade_serialize_size(), a = M._malloc(size);
  try {
    // save -> load -> save: the loaded form (some cores rewrite fields on load)
    M._rcade_serialize(a, size); M._rcade_unserialize(a, size); M._rcade_serialize(a, size);
    const f = M._rcade_frame();
    const run = async () => { M._rcade_unserialize(a, size); M._rcade_set_frame(f); return play(f); };
    const h1 = await run(), h2 = await run();
    return { exact: h1 === h2, why: h1 === h2 ? "" : `state after ${n} frames differs (${h1.toString(16)} vs ${h2.toString(16)})` };
  } finally { M._free(a); M._rcade_step_mode(0); }
}"""
EXACT_FRAMES = 120


def token() -> str:
    return TOKEN_FILE.read_text().strip()


def api(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(BASE + path, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Rcade-Token": token()})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def report(path: str, body: dict | None = None) -> dict:
    """api(), but while RcadeStation restarts (an update) it waits for it, up to five minutes."""
    end = time.time() + 300
    while True:
        try:
            return api(path, body)
        except urllib.error.HTTPError as e:
            if e.code not in (502, 503, 504) or time.time() > end:
                raise
        except OSError:
            if time.time() > end:
                raise
        time.sleep(5)


# A game that freezes its page leaves the browser's answer (page.evaluate) waiting for ever,
# and the whole runner with it (it hung 3 days so, 2026-12-23). Each game test notes when it
# began; one running longer than this ends the runner, which Docker starts again (restart
# policy), and the server closes the half-done run (plan's "fresh").
GAME_LIMIT = 20 * 60
_began = [0.0]


def _watchdog() -> None:
    while True:
        time.sleep(60)
        if _began[0] and time.time() - _began[0] > GAME_LIMIT:
            log.error("a game test has run %d min: the browser is stuck, starting over", (time.time() - _began[0]) // 60)
            os._exit(3)


def boot(browser, g: dict, installed: bool = False, speed_only: bool = False) -> dict:
    """Open one game in the player and judge how it starts. installed: a core-update
    run's comparison boot with the installed core. speed_only: a repeat measurement
    (no picture, no rollback check)."""
    _began[0] = time.time()
    res = {"system_id": g["system_id"], "game_id": g["game_id"], "extra": bool(g.get("extra"))}
    if g.get("missing_bios"):
        return {**res, "status": "skipped", "error": "Missing BIOS: " + ", ".join(g["missing_bios"])}
    ctx = browser.new_context(viewport={"width": 960, "height": 720})
    ctx.add_cookies([{"name": "rcade_session", "value": "bt." + token(), "url": BASE}])
    ctx.add_init_script(RAF_JS)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    page.on("crash", lambda *_: errors.append("The browser tab crashed"))
    try:
        page.goto(f"{BASE}/player/{g['game_id']}?boottest=1" + ("&cores=installed" if installed else ""),
                  wait_until="domcontentloaded", timeout=60_000)
        deadline = time.time() + g.get("timeout", 60)
        st = {"state": "loading"}
        while time.time() < deadline and "The browser tab crashed" not in errors:
            st = page.evaluate(STATE_JS)
            if st["state"] != "loading":
                break
            time.sleep(1)
        if st["state"] != "started":
            why = st.get("error") or ("; ".join(errors[-2:]) if errors else f"Didn't start within {g.get('timeout', 60)} s")
            return {**res, "status": "fail", "error": why, **_shot(page)}
        res["start_ms"] = st.get("startMs")
        f0, t0 = st.get("frames"), time.time()
        if g.get("press"):
            page.evaluate(PRESS_JS, PRESS_EVERY)
        if not g.get("extra"):      # first, undisturbed: taking pictures costs time too
            speed = page.evaluate(SPEED_JS, [SPEED_FROM, SPEED_FRAMES])
            if speed:
                res["ms_frame"], res["fps"] = speed["ms"], speed["fps"]
        if speed_only:
            return {**res, "status": "pass" if res.get("ms_frame") is not None else "stalled"}
        # then watch it until the plan's time is up, and on (up to twice that) while the
        # picture is one colour or the console's own "nothing loaded" screen
        watch, idle = g.get("watch", 10), g.get("idle") or []
        good = last = None
        waiting = True
        while time.time() - t0 < watch or (waiting and time.time() - t0 < max(WATCH, watch * 2)):
            time.sleep(3)
            st = page.evaluate(STATE_JS)
            if st["state"] == "error":
                return {**res, "status": "fail", "error": st["error"], **_shot(page, good)}
            shot = page.evaluate(SHOT_JS)
            if not shot:
                continue
            last = shot
            waiting = shot["colours"] <= 1 or looks_like(shot["fp"], idle)
            if not waiting:
                good = shot
        f1 = page.evaluate(STATE_JS).get("frames")
        time.sleep(2)
        f2 = page.evaluate(STATE_JS).get("frames")
        res["frames"] = f2
        if not (f2 is not None and f0 is not None and f1 is not None and f2 > f0 and f2 > f1):
            return {**res, "status": "stalled", "error": "The game started, but its frames stopped", **_shot(page, good or last)}
        # a scene can be black, so any real picture on the way counts; but ending up back
        # on the start screen doesn't (the game was looked for and not found)
        if last and looks_like(last["fp"], idle):
            return {**res, "status": "nostart", "error": "Still on the console's own start screen: the game didn't load", **_shot(page, last)}
        if not good:
            return {**res, "status": "blank", "error": "The picture stayed one colour", **_shot(page, last)}
        res = {**res, "status": "pass", **_shot(page, good)}
        if g.get("exact") and not installed:
            try:
                ex = page.evaluate(EXACT_JS, EXACT_FRAMES)
            except PWError as e:
                ex = {"exact": False, "why": str(e).splitlines()[0][:200]}
            if ex.get("exact") is not None:
                res["exact"] = ex["exact"]
                if not ex["exact"]:
                    res["error"] = "Rollback check: " + ex["why"]
        return res
    except PWError as e:
        return {**res, "status": "fail", "error": ("; ".join(errors[-1:]) or str(e).splitlines()[0])[:300]}
    finally:
        try:
            ctx.close()
        except PWError:
            pass


# The translator's nightly trial: a Japanese game played with Translate on, pressing through
# its menus and text the way a player would (Start past titles, A to read on, now and then
# Down and B), for the plan's seconds. What it read and translated is counted from the
# requests the player makes; the text it left untranslated, the player reports itself
# (textlog.py), with its picture.
TEXT_KEYS = [3, 8, 8, 8, 3, 8, 8, 5, 8, 8, 8, 0, 8]      # RetroPad: 3 Start, 8 A, 0 B, 5 Down
TEXT_PATH = __import__("re").compile(r"/api/games/\d+/(ocr-screen|ocr|translate|text-report)$")


def text_trial(browser, g: dict) -> dict:
    _began[0] = time.time()
    res = {"game_id": g["game_id"], "secs": 0, "reads": 0, "lines": 0, "asked": 0, "translated": 0, "missed": 0, "error": ""}
    ms: list[float] = []
    sent: dict = {}
    ctx = browser.new_context(viewport={"width": 960, "height": 720})
    ctx.add_cookies([{"name": "rcade_session", "value": "bt." + token(), "url": BASE}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))

    def on_request(r):
        m = TEXT_PATH.search(r.url.split("?")[0])
        if m and r.method == "POST":
            sent[r] = time.time()
            if m.group(1) == "translate":
                res["asked"] += 1
            elif m.group(1) == "text-report":
                res["missed"] += 1

    def on_response(r):
        m = TEXT_PATH.search(r.url.split("?")[0])
        if not m or r.request.method != "POST" or r.status != 200:
            return
        t0 = sent.pop(r.request, None)
        try:
            if m.group(1) in ("ocr-screen", "ocr"):
                res["reads"] += 1
                if t0:
                    ms.append((time.time() - t0) * 1000)
                body = r.json()
                if m.group(1) == "ocr-screen":
                    res["lines"] += sum(1 for l in body.get("lines", []) if any("\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff" for ch in l.get("text", "")))
            elif m.group(1) == "translate" and r.json().get("text"):
                res["translated"] += 1
        except (PWError, ValueError):
            pass
    page.on("request", on_request)
    page.on("response", on_response)
    try:
        page.goto(f"{BASE}/player/{g['game_id']}?boottest=1&translate=1", wait_until="domcontentloaded", timeout=60_000)
        deadline = time.time() + g.get("timeout", 60)
        st = {"state": "loading"}
        while time.time() < deadline and st["state"] == "loading":
            time.sleep(1)
            st = page.evaluate(STATE_JS)
        if st["state"] != "started":
            return {**res, "error": st.get("error") or "Didn't start", **_text_shot(page)}
        time.sleep(1)
        page.keyboard.press("F6")
        t0, i = time.time(), 0
        while time.time() - t0 < g.get("secs", 180):
            k = TEXT_KEYS[i % len(TEXT_KEYS)]
            i += 1
            page.evaluate(f"(k) => {{ const gm = EJS_emulator.gameManager; gm.simulateInput(0, k, 1); setTimeout(() => gm.simulateInput(0, k, 0), 100); }}", k)
            time.sleep(4)                          # a player reads for a few seconds
        res["secs"] = round(time.time() - t0)
        time.sleep(2)
        if errors:
            res["error"] = errors[-1]
        return {**res, **_text_shot(page)}
    except PWError as e:
        return {**res, "error": ("; ".join(errors[-1:]) or str(e).splitlines()[0])[:300]}
    finally:
        if ms:
            res["read_ms"] = round(sorted(ms)[len(ms) // 2])
        try:
            ctx.close()
        except PWError:
            pass


def _text_shot(page) -> dict:
    s = _shot(page)
    return {"shot": s["shot"]} if s.get("shot") else {}


def slower(c: dict, b: dict) -> bool:
    ms, bms = c.get("ms_frame"), b.get("ms_frame")
    if ms is not None and bms is not None and ms > bms * SLOWER_RATIO and ms - bms > SLOWER_MS:
        return True
    return c.get("fps") is not None and b.get("fps") is not None and b["fps"] - c["fps"] >= SLOWER_FPS


def compare(browser, g: dict) -> dict:
    """Core update: the installed core and the candidate on the same game, taking
    turns (so a busy spell on the server hits both), each keeping its best speed:
    other work can only make a core look slower than it is. Two rounds, and up to
    two more while the candidate still looks slower."""
    base = boot(browser, g, installed=True)
    cand = boot(browser, g)
    if cand["status"] != "pass" or base["status"] != "pass":
        return cand
    for n in range(3):
        if n and not slower(cand, base):
            break
        if n:
            log.info("  %-8s looks slower (%s vs %s ms/frame), measuring again", g["system_id"],
                     cand.get("ms_frame"), base.get("ms_frame"))
        for best, inst in ((base, True), (cand, False)):
            x = boot(browser, g, installed=inst, speed_only=True)
            if x.get("ms_frame") is not None and (best.get("ms_frame") is None or x["ms_frame"] < best["ms_frame"]):
                best["ms_frame"] = x["ms_frame"]
            if x.get("fps") is not None and (best.get("fps") is None or x["fps"] > best["fps"]):
                best["fps"] = x["fps"]
    cand["base_ms"], cand["base_fps"] = base.get("ms_frame"), base.get("fps")
    return cand


def _shot(page, best=None) -> dict:
    try:
        s = best or page.evaluate(SHOT_JS)
        return {"shot": s["png"], "fp": s["fp"]} if s else {}
    except PWError:
        return {}


def run(plan: dict) -> None:
    extra = sum(bool(g.get("extra")) for g in plan["games"])
    log.info("run %s (%s): %d systems, %d random games", plan["run_id"], plan["trigger"], len(plan["games"]) - extra, extra)
    ends = time.time() + MAX_RUN
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[
            "--autoplay-policy=no-user-gesture-required",
            "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
            # threaded cores (PSP) need SharedArrayBuffer, which needs a secure origin
            f"--unsafely-treat-insecure-origin-as-secure={BASE}",
        ])
        try:
            # A processor that has been resting runs faster than usual for a little
            # while. Comparisons start with the installed core, which then looked up to
            # 15% faster than any new build: use that up first, on a start nobody measures.
            first = next((g for g in plan["games"] if g.get("compare")), None)
            if first:
                boot(browser, first, installed=True, speed_only=True)
            for g in plan["games"]:
                t = time.time()
                if g.get("extra") and t > ends:
                    log.info("  out of time: the remaining random games get their turn another night")
                    break
                test = compare if g.get("compare") else boot
                r = test(browser, g)
                if r["status"] == "fail":       # once more: the site may have been restarting
                    time.sleep(15)
                    r = test(browser, g)
                speed = f"{r['ms_frame']} ms/frame" if r.get("ms_frame") is not None else ""
                if r.get("base_ms") is not None:
                    speed += f" (installed {r['base_ms']})"
                log.info("  %-8s %-7s %4.0fs %s %s%s", g["system_id"], r["status"], time.time() - t, speed, r.get("error") or "",
                         f" [{g.get('title')}]" if g.get("extra") else "")
                try:
                    report(f"/api/boottest/runs/{plan['run_id']}/results", r)
                except urllib.error.HTTPError as e:
                    if e.code == 409:       # an admin started over, or the run was closed
                        return
                    raise
            for g in plan.get("translate") or []:
                t = time.time()
                r = text_trial(browser, g)
                if r.get("read_ms") is None:
                    r.pop("read_ms", None)
                log.info("  text %-8s %4.0fs read %d, %d lines, translated %d/%d, missed %d %s [%s]", g["system_id"], time.time() - t,
                         r["reads"], r["lines"], r["translated"], r["asked"], r["missed"], r.get("error") or "", g.get("title"))
                try:
                    report(f"/api/boottest/runs/{plan['run_id']}/text", r)
                except urllib.error.HTTPError as e:
                    if e.code == 409:
                        return
                    raise
        finally:
            browser.close()
            try:
                report(f"/api/boottest/runs/{plan['run_id']}/finish")
            except urllib.error.HTTPError:
                pass


def browser_version() -> str:
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            v = b.version
            b.close()
            return v
    except PWError:
        return "?"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    version = f"runner {VERSION}, Chromium {browser_version()}"
    log.info("%s, asking %s every %d s", version, BASE, POLL)
    threading.Thread(target=_watchdog, name="watchdog", daemon=True).start()
    fresh = True
    while True:
        try:
            plan = api("/api/boottest/plan", {"version": version, "fresh": fresh})
            fresh = False
            if plan.get("due"):
                run(plan)
                _began[0] = 0.0
                continue
        except (OSError, urllib.error.URLError, ValueError) as e:
            log.warning("can't reach RcadeStation: %s", e)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
