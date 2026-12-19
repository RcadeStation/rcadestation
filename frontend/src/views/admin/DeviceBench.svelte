<script>
  // Device benchmark: this browser plays each system's test game for a short
  // while (the player's ?bench=1 mode, frontend/src/player/bench.js) and the
  // numbers are kept on the server, so phones, tablets and computers can be
  // compared. See bench_* in backend/app/boottest.py.
  import { onMount, onDestroy } from "svelte";
  import { wasmSimd } from "../../lib/wasm.js";
  import { api, fmtAgo } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  const QUICK = 6;               // the quick run: this many of the heaviest systems
  const CAP = 160_000;           // ms one game may take: starting (slow phones, big discs) plus the measuring
  const FRAME = 1000 / 60;       // ms in one frame

  let d = $state(null);
  let device = $state({});
  let label = $state(localStorage.getItem("rcade.benchLabel") || "");
  let running = $state(false);
  let queue = $state([]);
  let current = $state(null);
  let results = $state([]);
  let shown = $state(null);      // a kept run opened from the list
  let stopNow = null;            // ends the game being played
  let stopAsked = false;         // ...and no more after it (Stop can come between two games)
  let wake = null;

  async function load() {
    try { d = await api.get("/api/admin/boottest/bench"); } catch (e) { toast(e.message, "error"); }
  }

  /** What this device is, as far as the browser tells. */
  async function describe() {
    const ua = navigator.userAgent;
    const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "iPad"
      : /Android/.test(ua) ? "Android" : /CrOS/.test(ua) ? "ChromeOS" : /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "Mac"
      : /Linux/.test(ua) ? "Linux" : "Other";
    const NAMES = { Edg: "Edge", OPR: "Opera", SamsungBrowser: "Samsung Internet", CriOS: "Chrome", FxiOS: "Firefox", Firefox: "Firefox", Chrome: "Chrome", Version: "Safari" };
    const b = ua.match(/(Edg|OPR|SamsungBrowser|CriOS|FxiOS|Firefox|Chrome|Version)\/(\d+)/);
    let model = "";
    try { model = (await navigator.userAgentData?.getHighEntropyValues?.(["model"]))?.model || ""; } catch {}
    let gpu = "";
    try {
      const gl = document.createElement("canvas").getContext("webgl");
      const ext = gl?.getExtension("WEBGL_debug_renderer_info");
      gpu = (ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)) || "";
      gl?.getExtension("WEBGL_lose_context")?.loseContext();
    } catch {}
    // what some cores need: WebAssembly SIMD, and threads (shared memory, which needs the page to be
    // cross-origin isolated)
    const simd = wasmSimd;
    const threads = typeof SharedArrayBuffer === "function" && !!window.crossOriginIsolated;
    return {
      os, model, browser: b ? `${NAMES[b[1]]} ${b[2]}` : "", cores: navigator.hardwareConcurrency || "",
      simd: simd ? "yes" : "no", threads: threads ? "yes" : "no",
      memory: navigator.deviceMemory ? `${navigator.deviceMemory} GB` : "", gpu: gpu.replace(/^ANGLE \((.*)\)$/, "$1").slice(0, 80),
      screen: `${screen.width}×${screen.height} @${Math.round(devicePixelRatio * 100) / 100}x`,
    };
  }
  const deviceLine = (v) => [v.model, v.os, v.browser, v.cores && `${v.cores} cores`, v.memory, v.gpu,
    v.simd === "no" && "no WebAssembly SIMD", v.threads === "no" && "no threads"].filter(Boolean).join(" · ");
  const nameOf = (r) => r.label || [r.device.model || r.device.os, r.device.browser].filter(Boolean).join(" · ");

  onMount(async () => { device = await describe(); load(); });
  function stop() { stopAsked = true; stopNow?.("Stopped"); }
  onDestroy(() => { stop(); wake?.release?.().catch(() => {}); });

  /** How this device did with one game. */
  function verdict(r) {
    if (!r || r.error) return { k: "bad", t: r?.error === "Stopped" ? "Stopped" : "Didn't run" };
    // sound made per second is the game's real speed; without sound, the work has to fit in a frame
    if (r.sound != null ? r.sound < 0.95 : r.ms > FRAME) return { k: "bad", t: "Too slow" };
    if (r.ms > 12 || r.hitches > 2) return { k: "warn", t: "Tight" };
    return { k: "ok", t: "Smooth" };
  }
  /** Rollback netplay re-runs frames when a late press arrives: it needs room for about four a frame. */
  function online(r) {
    if (!r || r.error || r.ms == null) return null;
    return r.ms * 4 <= FRAME ? { k: "ok", t: "Ready" } : r.ms * 2 <= FRAME ? { k: "warn", t: "Tight" } : { k: "bad", t: "Too slow" };
  }
  const num = (v) => (v == null ? "–" : v >= 100 ? Math.round(v) : Math.round(v * 10) / 10);
  const pct = (v) => (v == null ? "–" : `${Math.round(Math.min(v, 1) * 100)}%`);

  let playable = $derived(d ? d.systems.filter((s) => !s.missing_bios?.length) : []);

  /** Play one game in the frame below until the player reports back. */
  function playOne(s) {
    return new Promise((resolve) => {
      let frameEl = null;
      const done = (r) => {
        clearTimeout(timer);
        window.removeEventListener("message", onMsg);
        stopNow = null;
        current = null;
        resolve(r);
      };
      const onMsg = (e) => {
        if (e.origin !== location.origin || e.data?.type !== "rcade:bench") return;
        frameEl ||= document.querySelector("iframe.bench");
        if (frameEl && e.source !== frameEl.contentWindow) return;
        done(e.data.error ? { error: e.data.error } : e.data.result);
      };
      const timer = setTimeout(() => done({ error: "Didn't finish within " + Math.round(CAP / 60000) + " minutes" }), CAP);
      stopNow = (why) => done({ error: why });
      window.addEventListener("message", onMsg);
      current = s;
    });
  }

  async function run(list) {
    if (running || !list.length) return;
    localStorage.setItem("rcade.benchLabel", label);
    running = true; shown = null; results = []; queue = list; stopAsked = false;
    try { wake = await navigator.wakeLock?.request("screen"); } catch {}
    // kept on the server after every game, so a run that's cut short (the server restarting,
    // the page closing) still has the games it got through
    let runId = null, failed = null;
    const keep = async () => {
      try {
        const r = await api.post("/api/admin/boottest/bench", { id: runId, label: label.trim(), device: $state.snapshot(device), results: $state.snapshot(results) });
        runId = r.id; failed = null;
      } catch (e) { failed = e; }
    };
    for (const s of list) {
      if (stopAsked) break;
      const r = await playOne(s);
      if (stopAsked) break;
      results = [...results, { system_id: s.system_id, game_id: s.game_id, title: s.title, ...r }];
      await keep();
      await new Promise((ok) => setTimeout(ok, 800));    // let the last game's memory go
    }
    wake?.release?.().catch(() => {}); wake = null;
    running = false;
    if (results.length) {
      await keep();
      if (failed) toast(failed.message, "error");
      await load();
    }
  }

  async function remove(r) {
    try { await api.del(`/api/admin/boottest/bench/${r.id}`); if (shown?.id === r.id) shown = null; await load(); }
    catch (e) { toast(e.message, "error"); }
  }

  let sysName = $derived(Object.fromEntries((d?.systems || []).map((s) => [s.system_id, s])));
  // the newest few runs, side by side
  let compare = $derived((d?.runs || []).slice(0, 6));
  let compareRows = $derived.by(() => {
    const ids = [];
    for (const r of compare) for (const x of r.results) if (!ids.includes(x.system_id)) ids.push(x.system_id);
    const order = (d?.systems || []).map((s) => s.system_id);
    return ids.sort((a, b) => (order.indexOf(a) + 1 || 999) - (order.indexOf(b) + 1 || 999));
  });
  let table = $derived(running || !shown ? results : shown.results);
</script>

<div class="card inner stack">
  <div class="row"><b>This device</b><span class="grow"></span>
    {#if device.os}<span class="muted small">{deviceLine(device)}</span>{/if}</div>
  <p class="muted small">Plays each system's test game on the device you're using now, about 10 seconds each after it settles, and measures how hard it works to keep up. Run it on the phones, tablets and computers your players use: every run is kept below to compare, saved as each game finishes. Keep this page open with the screen on while it runs. Nothing is saved to your account or kept on the device.</p>
  {#if d}
    <div class="row">
      <input class="input" style="max-width:260px" placeholder="Name this device (optional)" bind:value={label} disabled={running} maxlength="60" aria-label="Device name" />
      {#if running}
        <button class="btn small" onclick={stop}><Icon name="close" size={14} /> Stop</button>
        <span class="muted small">{results.length + 1} of {queue.length}{current ? `: ${current.name} · ${current.title}` : ""}</span>
      {:else}
        <button class="btn small primary" disabled={!playable.length} onclick={() => run(playable.slice(0, QUICK))}><Icon name="play" size={14} /> Quick: {Math.min(QUICK, playable.length)} heaviest systems</button>
        <button class="btn small" disabled={playable.length <= QUICK} onclick={() => run(playable)}>All {playable.length} systems</button>
      {/if}
    </div>
    {#if d.systems.length > playable.length}
      <p class="muted small">Left out, missing a BIOS: {d.systems.filter((s) => s.missing_bios?.length).map((s) => s.short || s.name).join(", ")}.</p>
    {/if}

    {#if current}
      {#key current.game_id}
        <iframe class="bench" src={`/player/${current.game_id}?bench=1${current.press ? "&press=1" : ""}`} title="Benchmark: {current.title}"
          allow="autoplay; gamepad; fullscreen; cross-origin-isolated"></iframe>
      {/key}
    {/if}

    {#if table.length}
      {#if shown && !running}<div class="row"><b>{nameOf(shown)}</b><span class="muted small">{fmtAgo(shown.at)} · {deviceLine(shown.device)}</span><span class="grow"></span>
        <button class="btn small" onclick={() => (shown = null)}>Close</button></div>{/if}
      <div class="scroll"><table>
        <thead><tr><th>System</th><th>Verdict</th><th title="Milliseconds of work for each frame; a frame lasts 16.7">Work per frame</th><th title="Rollback multiplayer re-runs frames when a late press arrives, so it needs spare time">Online play</th><th title="Frames a second the game ran at">Speed</th><th title="How much of the time the sound kept playing">Sound</th><th title="The longest the picture stood still">Longest pause</th><th>Game</th></tr></thead>
        <tbody>
          {#each table as r (r.system_id)}
            {@const v = verdict(r)}
            {@const o = sysName[r.system_id]?.rollback ? online(r) : null}
            <tr><td>{sysName[r.system_id]?.name || r.system_id}</td>
              <td><span class="chip {v.k}">{v.t}</span></td>
              {#if r.error}<td colspan="5" class="muted clip" title={r.error}>{r.error}</td>
              {:else}<td>{num(r.ms)} ms</td>
                <td>{#if o}<span class="chip {o.k}">{o.t}</span>{:else}<span class="muted">–</span>{/if}</td>
                <td>{num(r.fps)} fps</td><td>{pct(r.sound)}</td><td>{num(r.worst)} ms</td>{/if}
              <td class="muted clip" title={r.title}>{r.title || ""}</td></tr>
          {/each}
        </tbody>
      </table></div>
      <p class="muted small">Smooth: plenty of room. Tight: runs, but busy scenes may stutter. Too slow: the game can't keep full speed here and its sound breaks up. Online play is shown for systems with rollback multiplayer, which needs room to re-run about four frames in one.</p>
    {/if}

    {#if compare.length}
      <b class="small">Devices compared (work per frame)</b>
      <p class="muted small">Each column is a run kept from earlier, on whichever device ran it; a run doesn't change when the emulators are updated. To see this device now, run the test above.</p>
      <div class="scroll"><table class="cmp">
        <thead><tr><th>System</th>
          {#each compare as r (r.id)}<th><button class="link" title="{deviceLine(r.device)} · {fmtAgo(r.at)}" onclick={() => (shown = r)}>{nameOf(r)}</button>
            <button class="x" title="Delete this run" aria-label="Delete this run" onclick={() => remove(r)}><Icon name="trash" size={12} /></button>
            <span class="when muted">{fmtAgo(r.at)}</span></th>{/each}</tr></thead>
        <tbody>
          {#each compareRows as sid (sid)}
            <tr><td>{sysName[sid]?.name || sid}</td>
              {#each compare as r (r.id)}
                {@const x = r.results.find((y) => y.system_id === sid)}
                {@const v = x && verdict(x)}
                <td>{#if x}<span class="chip {v.k}" title="{x.title || ''}{x.error ? ': ' + x.error : ` · ${num(x.fps)} fps · sound ${pct(x.sound)}`}">{x.error ? v.t : `${num(x.ms)} ms`}</span>{:else}<span class="muted">–</span>{/if}</td>
              {/each}</tr>
          {/each}
        </tbody>
      </table></div>
    {/if}
  {:else}
    <p class="muted small">Loading…</p>
  {/if}
</div>

<style>
  .row { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
  .small { font-size: 0.85rem; }
  p { max-width: 980px; margin: 0; }
  iframe.bench { width: min(100%, 480px); aspect-ratio: 4 / 3; border: 1px solid var(--line); border-radius: 8px; background: #000; }
  .scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 0.4rem 0.55rem; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { color: var(--muted); font-weight: 500; }
  .clip { max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
  .cmp th { vertical-align: bottom; }
  .link { background: none; border: 0; padding: 0; color: inherit; font: inherit; cursor: pointer; text-decoration: underline dotted; }
  .x { background: none; border: 0; padding: 0 0.2rem; color: var(--muted); cursor: pointer; }
  .when { display: block; font-size: 0.78rem; font-weight: 400; }
</style>
