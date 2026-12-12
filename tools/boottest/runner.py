"""RcadeStation boot test runner: boots one game per system in headless Chromium.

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
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import Error as PWError, sync_playwright

VERSION = "3"
BASE = os.environ.get("RCADE_URL", "http://rcadestation:8080").rstrip("/")
TOKEN_FILE = Path(os.environ.get("RCADE_DATA", "/data")) / ".boottest-token"
POLL = int(os.environ.get("RCADE_POLL", "60"))
WATCH = 30          # seconds to watch a started game for a picture and moving frames
FPS_WINDOW = 5      # seconds the frame rate is measured over
log = logging.getLogger("rcade.boottest")

# One look at the core's own picture: is it more than one colour? Returned as
# base64 PNG so the admin page can show what the game looked like.
SHOT_JS = """async () => {
  const gm = window.EJS_emulator?.gameManager;
  if (!gm) return null;
  let d;
  try { d = await Promise.race([gm.screenshot(), new Promise((r) => setTimeout(() => r(null), 3000))]); } catch { return null; }
  if (!d || !d.length) return null;
  const bmp = await createImageBitmap(new Blob([d], { type: "image/png" }));
  const c = new OffscreenCanvas(80, 60), x = c.getContext("2d");
  x.drawImage(bmp, 0, 0, 80, 60);
  const px = x.getImageData(0, 0, 80, 60).data, colours = new Set();
  for (let i = 0; i < px.length; i += 4) colours.add(((px[i] >> 4) << 8) | ((px[i + 1] >> 4) << 4) | (px[i + 2] >> 4));
  let s = "";
  for (let i = 0; i < d.length; i += 0x8000) s += String.fromCharCode.apply(null, d.subarray(i, i + 0x8000));
  return { colours: colours.size, png: btoa(s) };
}"""
STATE_JS = """() => {
  const b = window.__rcadeBoot || {};
  let frames = null;
  try { frames = window.EJS_emulator?.gameManager?.getFrameNum?.() ?? null; } catch {}
  return { state: b.state || "loading", error: b.error || "", startMs: b.startMs, frames, raf: window.__rcadeRafMs || 0 };
}"""
# Speed: the time the page spends inside animation-frame callbacks (where the
# emulator runs its frames and draws) is added up; divided by the frames the
# game advanced, it gives milliseconds of main-thread work per emulated frame.
# Unlike the frame rate it isn't capped at 60, so it shows a core getting slower
# before players on weaker devices feel it.
RAF_JS = """(() => {
  const raf = window.requestAnimationFrame.bind(window);
  window.__rcadeRafMs = 0;
  window.requestAnimationFrame = (cb) => raf((t) => {
    const s = performance.now();
    try { cb(t); } finally { window.__rcadeRafMs += performance.now() - s; }
  });
})();"""
SLOWER_RATIO, SLOWER_MS, SLOWER_FPS = 1.25, 1.0, 3.0      # same as coreupdate.py on the server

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


def boot(browser, g: dict, installed: bool = False) -> dict:
    """Open one game in the player and judge how it starts. installed: a core-update
    run's comparison boot with the installed core (no rollback check)."""
    res = {"system_id": g["system_id"], "game_id": g["game_id"]}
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
        # watch it: the picture must change from one colour and the frame counter must move
        best, f0, t0 = None, st.get("frames"), time.time()
        end = time.time() + WATCH
        while time.time() < end:
            time.sleep(2)
            st = page.evaluate(STATE_JS)
            if st["state"] == "error":
                return {**res, "status": "fail", "error": st["error"], **_shot(page, best)}
            shot = page.evaluate(SHOT_JS)
            if shot and (not best or shot["colours"] > best["colours"]):
                best = shot
            if best and best["colours"] > 1 and time.time() - t0 > 6:
                break
        s1 = page.evaluate(STATE_JS)
        time.sleep(FPS_WINDOW)
        s2 = page.evaluate(STATE_JS)
        f1, f2 = s1.get("frames"), s2.get("frames")
        if f2 is not None and f1 is not None:
            res["frames"] = f2
            res["fps"] = round((f2 - f1) / FPS_WINDOW, 1)
            if f2 > f1:
                res["ms_frame"] = round((s2["raf"] - s1["raf"]) / (f2 - f1), 2)
        moving = f2 is not None and f0 is not None and f2 > f0 and f2 > f1
        if not moving:
            return {**res, "status": "stalled", "error": "The game started, but its frames stopped", **_shot(page, best)}
        if not best or best["colours"] <= 1:
            return {**res, "status": "blank", "error": "The picture stayed one colour", **_shot(page, best)}
        res = {**res, "status": "pass", "shot": best["png"]}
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


def slower(c: dict, b: dict) -> bool:
    ms, bms = c.get("ms_frame"), b.get("ms_frame")
    if ms is not None and bms is not None and ms > bms * SLOWER_RATIO and ms - bms > SLOWER_MS:
        return True
    return c.get("fps") is not None and b.get("fps") is not None and b["fps"] - c["fps"] >= SLOWER_FPS


def compare(browser, g: dict) -> dict:
    """Core update: the installed core, then the candidate, on the same game. If the
    candidate looks slower, both are measured once more and each keeps its best."""
    base = boot(browser, g, installed=True)
    cand = boot(browser, g)
    if cand["status"] == "pass" and base["status"] == "pass" and slower(cand, base):
        log.info("  %-8s looks slower (%s vs %s ms/frame), measuring again", g["system_id"],
                 cand.get("ms_frame"), base.get("ms_frame"))
        b2, c2 = boot(browser, g, installed=True), boot(browser, g)
        for a, x in ((base, b2), (cand, c2)):
            if x["status"] == "pass":
                if x.get("ms_frame") is not None and (a.get("ms_frame") is None or x["ms_frame"] < a["ms_frame"]):
                    a["ms_frame"] = x["ms_frame"]
                if x.get("fps") is not None and (a.get("fps") is None or x["fps"] > a["fps"]):
                    a["fps"] = x["fps"]
    if base["status"] == "pass":
        cand["base_ms"], cand["base_fps"] = base.get("ms_frame"), base.get("fps")
    return cand


def _shot(page, best=None) -> dict:
    if best:
        return {"shot": best["png"]}
    try:
        s = page.evaluate(SHOT_JS)
        return {"shot": s["png"]} if s else {}
    except PWError:
        return {}


def run(plan: dict) -> None:
    log.info("run %s (%s): %d systems", plan["run_id"], plan["trigger"], len(plan["games"]))
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[
            "--autoplay-policy=no-user-gesture-required",
            "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
            # threaded cores (PSP) need SharedArrayBuffer, which needs a secure origin
            f"--unsafely-treat-insecure-origin-as-secure={BASE}",
        ])
        try:
            for g in plan["games"]:
                t = time.time()
                r = compare(browser, g) if g.get("compare") else boot(browser, g)
                speed = f"{r['ms_frame']} ms/frame" if r.get("ms_frame") is not None else ""
                if r.get("base_ms") is not None:
                    speed += f" (installed {r['base_ms']})"
                log.info("  %-8s %-7s %4.0fs %s %s", g["system_id"], r["status"], time.time() - t, speed, r.get("error") or "")
                try:
                    api(f"/api/boottest/runs/{plan['run_id']}/results", r)
                except urllib.error.HTTPError as e:
                    if e.code == 409:       # an admin started over, or the run was closed
                        return
                    raise
        finally:
            browser.close()
            try:
                api(f"/api/boottest/runs/{plan['run_id']}/finish")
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
    while True:
        try:
            plan = api("/api/boottest/plan", {"version": version})
            if plan.get("due"):
                run(plan)
                continue
        except (OSError, urllib.error.URLError, ValueError) as e:
            log.warning("can't reach RcadeStation: %s", e)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
