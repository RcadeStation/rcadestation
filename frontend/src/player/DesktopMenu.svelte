<script>
  // The Guide menu over a game the desktop app runs in an emulator program of its own
  // (RPCS3, Cemu, xemu): the app shows this page in a window over the paused game
  // (desktop lib.rs open_overlay) and sends it the controller's presses (window.rcadePad).
  // The same menu as the player's (Player.svelte: its markup and player.css), with what an
  // emulator program can do: its Display and Emulator options (read when a game starts:
  // "Restart to apply"), the controller remaps it gets from the app (desktop remap.rs).
  import { onMount } from "svelte";
  import { api, media } from "../lib/api.js";
  import { mergePrefs, inheritedPrefs, playerMapping, buttonsFor, labelsOf, remapKey } from "../lib/prefs.js";
  import { STYLES, menuKeys } from "../lib/padstyle.js";
  import { navPress, focusFirst, isNavPaused } from "../lib/gamepad.js";
  import Icon from "../components/Icon.svelte";
  import PadButton from "../components/PadButton.svelte";
  import RemapGrid from "../components/RemapGrid.svelte";
  import ControllerGuide from "../components/ControllerGuide.svelte";

  const gameId = Number(location.pathname.split("/")[2]);
  const invoke = (c, a) => window.__TAURI_INTERNALS__.invoke(c, a || {});

  let info = $state(null);       // the app's: title, emulator, options, values...
  let game = $state(null);       // the server's: cover, favorite
  let prefs = $state(null);
  let sysPrefs = $state({});
  let panel = $state("main");    // main | display | core | controls | guide
  let note = $state("");
  let resetArmed = $state(false);
  let restartNeeded = $state(false);
  let remapPlayer = $state(0);
  let vw = $state(innerWidth);
  let menuH = $state(0);
  const padStyle = (() => { try { return localStorage.getItem("rcade.pad") || "xbox"; } catch { return "xbox"; } })();

  let sys = $derived(info?.system || game?.system || null);
  let sysShort = $derived(game?.system?.short || sys?.name || "");
  let ctl = $derived(sysPrefs?.controls || {});
  const opts = (group) => (info?.options || []).filter((o) => o.group === group);
  let volume = $derived(Number(info?.values?.volume ?? 100) / 100);

  // ---- the app
  async function action(a) {
    note = "";
    try { await invoke("overlay_action", { action: a }); } catch (e) { note = String(e); }
  }
  async function setOpt(key, value) {
    try {
      const r = await invoke("overlay_set", { key, value: String(value) });
      info.values[key] = String(value);
      if (r?.restart) restartNeeded = true;
    } catch (e) { note = String(e); }
  }
  let volT;
  function setVolume(v) {
    info.values.volume = String(Math.round(v * 100));
    clearTimeout(volT);
    volT = setTimeout(() => setOpt("volume", Math.round(v * 100)), 120);
  }
  async function toggleFavorite() {
    const on = !game.fav;
    try { await invoke("overlay_favorite", { on }); game.fav = on; } catch (e) { note = "Couldn't change the favorite: " + (e.message || e); }
  }
  function armReset() {
    if (!resetArmed) { resetArmed = true; return; }
    resetArmed = false;
    action("restart");
  }

  // ---- controls: the site's remaps (every game of the system), sent to the app for the emulator
  function players() {
    return [0, 1, 2, 3].map((p) => {
      const m = playerMapping(prefs.input, ctl, p, padStyle, sys.id);
      return Object.fromEntries(buttonsFor(sys.id).map((b) => [String(b.i), labelsOf(m[b.i])]));
    });
  }
  async function sendControls() {
    if (!prefs || !sys) return;
    try {
      const r = await invoke("overlay_controls", { players: players() });
      if (r?.restart) restartNeeded = true;
    } catch (e) { note = String(e); }
  }
  function saveSysPrefs() {
    prefs.systems[sys.id] = $state.snapshot(sysPrefs);
    api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {});
    sendControls();
  }
  function remap(i, label) {
    const k = remapKey(remapPlayer, padStyle);
    (((sysPrefs.controls ||= {})[k] ||= {})[i] = label);
    saveSysPrefs();
  }
  function resetRemap() {
    const k = remapKey(remapPlayer, padStyle);
    if (sysPrefs.controls) delete sysPrefs.controls[k];
    saveSysPrefs();
  }

  // ---- the controller (from the app) and the keyboard
  function goBack() {
    if (panel === "guide") panel = "controls";
    else if (panel !== "main") panel = "main";
    else action("resume");
  }
  // On Windows the web view also turns the controller's buttons into keys, so a press can
  // come twice: from the app and as a key. The second copy, from the other one, is dropped.
  let last = { p: "", src: "", t: 0 };
  function from(src, p) {
    if (isNavPaused()) return;   // (a remap is listening for this press: RemapGrid has it)
    const now = performance.now();
    if (last.p === p && last.src !== src && now - last.t < 300) return;
    last = { p, src, t: now };
    if (p === "back") return goBack();
    if (p === "accept" && src === "pad") return afterRelease(() => navPress("a"));
    navPress(p);
  }
  // A from the app comes before this window's own reading of the controller sees it: acting
  // at once, a remap that A starts would take that same A as its new button. So the press
  // is acted on once this window sees the controller's buttons let go (at most half a second).
  function afterRelease(fn) {
    const t0 = performance.now();
    let seen = false;
    const tick = () => {
      const down = Array.from(navigator.getGamepads?.() || []).some((g) => g?.buttons?.some((b) => b.pressed));
      seen ||= down;
      if ((seen && !down) || performance.now() - t0 > 500) return fn();
      requestAnimationFrame(tick);
    };
    tick();
  }
  $effect(() => { panel; setTimeout(() => focusFirst(), 0); });
  $effect(() => { if (panel !== "main") resetArmed = false; });

  onMount(async () => {
    window.rcadePad = (p) => from("pad", p);
    addEventListener("keydown", (e) => {
      const k = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "accept", Escape: "back", Backspace: "back" }[e.key];
      if (k) { e.preventDefault(); from("key", k); }
    });
    addEventListener("resize", () => (vw = innerWidth));
    try {
      info = await invoke("overlay_info");
      restartNeeded = !!info.restart_needed;
    } catch (e) {
      info = { title: "Paused", emulator: "", options: [], values: { volume: "100" } };
      note = String(e);
    }
    // the menu is ready: Resume highlighted, before anything comes from the server
    setTimeout(() => focusFirst(), 0);
    // the server's: the cover, the favorite, the player's remaps (the menu window shares the
    // app's sign-in; if it hasn't one, the app asks for the game)
    try { game = await api.get(`/api/games/${gameId}`); } catch {
      try { game = await invoke("overlay_game"); } catch {}
    }
    if (!game && info.system) game = { title: info.title, system: { id: info.system.id, short: info.system.name }, fav: false };
    try {
      prefs = mergePrefs(await api.get("/api/me/prefs"));
      sysPrefs = prefs.systems[sys.id] || inheritedPrefs(prefs, sys.id);
      sendControls();   // (remaps made in the browser reach the emulator too)
    } catch {}
  });
</script>

<svelte:head><title>{info?.title || "Paused"} · RcadeStation</title></svelte:head>

<div class="dm">
  {#if panel === "guide" && sys}
    <div class="guide-full" data-nav-scope>
      <header>
        <div>
          <div class="sys display">{sysShort}</div>
          <div class="title">Controller guide</div>
        </div>
        <button class="btn" onclick={goBack}><Icon name="back" /> Controls</button>
      </header>
      <ControllerGuide systemName={sysShort} systemId={sys.id} input={prefs?.input || {}} sysControls={ctl} style={padStyle} />
      <div class="hold muted"><PadButton btn={menuKeys(padStyle).back} style={padStyle} /> Back to Controls</div>
    </div>
  {:else}
    <div class="menu-wrap" role="presentation">
      <div class="menu" data-nav-scope data-nav-cycle role="dialog" aria-label="Game menu" bind:offsetHeight={menuH}>
        <header>
          {#if game?.cover}<img src={media(game.cover)} alt="" />{/if}
          <div>
            <div class="sys display">{sysShort}{info?.emulator ? ` · ${info.emulator}` : ""}</div>
            <div class="title">{info?.title || game?.title || "Paused"}</div>
          </div>
        </header>

        {#if panel === "main"}
          <div class="items">
            <button data-autofocus onclick={() => action("resume")}><Icon name="play" /> Resume</button>
            {#if game}<button class:on={game.fav} onclick={toggleFavorite}><Icon name="star" /> {game.fav ? "Favorite" : "Add to favorites"}
              {#if game.fav}<span class="v">press to remove</span>{/if}</button>{/if}
            {#if restartNeeded}<button onclick={() => action("restart")}><Icon name="restart" /> Restart to apply <span class="v">your changes</span></button>{/if}
            {#if info?.states}
              <div class="sep"></div>
              <button onclick={() => action("save_state")}><Icon name="save" /> Save state</button>
              <button onclick={() => action("load_state")}><Icon name="folder" /> Load state</button>
            {/if}
            <div class="sep"></div>
            <label class="vol"><Icon name="volume" /> <span>Volume</span>
              <input type="range" min="0" max="1" step="0.05" value={volume} oninput={(e) => setVolume(Number(e.currentTarget.value))} aria-label="Volume" />
              <span class="v">{Math.round(volume * 100)}%</span></label>
            {#if opts("display").length}<button onclick={() => (panel = "display")}><Icon name="monitor" /> Display</button>{/if}
            {#if sys}<button onclick={() => (panel = "controls")}><Icon name="pad" /> Controls</button>{/if}
            {#if opts("emulator").length}<button onclick={() => (panel = "core")}><Icon name="settings" /> Emulator options</button>{/if}
            <div class="sep"></div>
            <button class:armed={resetArmed} onclick={armReset}><Icon name="restart" /> {resetArmed ? "Press again to restart" : "Restart game"} {#if resetArmed}<span class="v">unsaved progress is lost</span>{/if}</button>
            <button class="exit" onclick={() => action("exit")}><Icon name="exit" /> Exit game</button>
          </div>
        {:else if panel === "display" || panel === "core"}
          <div class="sub">
            <button class="back" onclick={goBack}><Icon name="back" /> {panel === "display" ? "Display" : "Emulator options"}</button>
            <p class="muted small">{info.emulator} · saved for every {sysShort} game. {info.emulator} reads these when a game starts.</p>
            <div class="opts">
              {#each opts(panel === "display" ? "display" : "emulator") as o (o.key)}
                {#if o.values.length === 2 && o.values.some(([v]) => v === "true")}
                  <button class="o" onclick={() => setOpt(o.key, info.values[o.key] === "true" ? "false" : "true")}><span>{o.label}</span>
                    <span class="v">{info.values[o.key] === "true" ? "On" : "Off"}</span></button>
                {:else}
                  <label class="o"><span>{o.label}</span>
                    <select class="pick" value={info.values[o.key]} onchange={(e) => setOpt(o.key, e.currentTarget.value)}>
                      {#each o.values as [v, name]}<option value={v}>{name}</option>{/each}
                    </select></label>
                {/if}
              {/each}
              {#if restartNeeded}
                <div class="div">Your changes</div>
                <button class="o hl" onclick={() => action("restart")}><span>Restart to apply</span><span class="v">unsaved progress is lost</span></button>
              {/if}
            </div>
          </div>
        {:else if panel === "controls" && sys}
          <div class="sub">
            <button class="back" onclick={goBack}><Icon name="back" /> Controls</button>
            <div class="row">
              {#each [0, 1, 2, 3] as p}
                <button class="btn small" class:primary={remapPlayer === p} onclick={() => (remapPlayer = p)}>P{p + 1}</button>
              {/each}
              <span class="grow"></span>
              <button class="btn small" onclick={() => (panel = "guide")}><Icon name="pad" /> Test buttons</button>
              <button class="btn small" onclick={resetRemap} title="Back to the standard buttons">Reset</button>
            </div>
            <div class="scroll">
              <p class="muted small hintline">Select a row, then press the {STYLES[padStyle]?.name || "controller"} button for it; + adds a second one.
                Changes here are for every {sysShort} game{restartNeeded ? ", after Restart to apply" : ""}.</p>
              {#if prefs}
                <RemapGrid compact heading={`${sysShort} button`} buttons={buttonsFor(sys.id)}
                  mapping={playerMapping(prefs.input, ctl, remapPlayer, padStyle, sys.id)}
                  style={padStyle} onassign={remap} />
              {:else}
                <p class="muted small">Your buttons couldn't be loaded from the server.</p>
              {/if}
              {#if info && info.own === false}<p class="muted small">This {info.emulator} is your own copy: it keeps its own controller settings.</p>{/if}
            </div>
          </div>
        {/if}
        {#if note}<p class="warn small">{note}</p>{/if}
        <div class="hint muted">
          <span><PadButton btn={menuKeys(padStyle).back} style={padStyle} /> Back</span>
          <span>{#each menuKeys(padStyle).ok as k}<PadButton btn={k} style={padStyle} />{/each} Select</span>
          <span>←→ Change values</span>
          <span>Guide Close</span>
        </div>
      </div>
      {#if panel === "main" && vw >= 1180 && sys}
        <aside class="guide-side" aria-label="Your controls" style:height={menuH ? `${menuH}px` : null}>
          <div class="gs-h">Your controls for {sysShort}</div>
          <ControllerGuide systemName={sysShort} fill live={false} systemId={sys.id} input={prefs?.input || {}} sysControls={ctl} style={padStyle} />
          <div class="muted small gs-f">Open <b>Controls</b> to change or test your buttons.</div>
        </aside>
      {/if}
    </div>
  {/if}
</div>

<style>
  :global(html), :global(body) { background: transparent !important; }
  /* The player's game menu, as Player.svelte styles it (its rules copied as they are: keep
     the two the same when one changes). */
  .menu-wrap { position: fixed; inset: 0; z-index: 20; display: flex; align-items: center; justify-content: center; gap: 1.2rem; padding: 4vh 1rem; background: rgba(4, 3, 14, 0.62); backdrop-filter: blur(4px); animation: fade 0.15s ease; }
  @keyframes fade { from { opacity: 0; } }
  .menu { flex: none; width: min(480px, 94vw); max-height: 88vh; padding: 1.5rem 1.4rem 1.1rem; display: flex; flex-direction: column; gap: 0.9rem; overflow-y: auto;
    border-radius: 22px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-solid) 90%, transparent);
    box-shadow: 0 40px 100px -20px rgba(0,0,0,.85); animation: pop 0.2s cubic-bezier(.2,.8,.3,1); }
  @keyframes pop { from { transform: scale(0.96); opacity: 0; } }
  header { display: flex; gap: 1rem; align-items: center; padding-bottom: 0.8rem; border-bottom: 1px solid var(--line); }
  header img { width: 56px; border-radius: 8px; }
  .sys { color: var(--accent-2); font-size: 0.7rem; font-weight: 700; }
  .title { font-weight: 700; font-size: 1.15rem; line-height: 1.2; }
  .items { display: grid; gap: 4px; }
  .items button, .back, .o {
    display: flex; align-items: center; gap: 0.8rem; width: 100%; text-align: left; padding: 0.85rem 1rem; border-radius: 12px;
    border: 1px solid transparent; background: none; cursor: pointer; font-size: 1.02rem; font-weight: 500; color: var(--text);
  }
  .items button:hover, .o:hover { background: var(--surface); }
  .items button:focus, .o:focus, .back:focus, .slot:focus { background: var(--grad-soft) !important; border-color: color-mix(in srgb, var(--accent) 50%, transparent); outline: none !important; box-shadow: none !important; }
  .items button:disabled { opacity: 0.4; }
  .v { margin-left: auto; color: var(--sky); font-size: 0.9rem; font-weight: 600; text-align: right; }
  .exit { color: var(--danger) !important; margin-top: 0.4rem; }
  .vol { display: flex; gap: 0.8rem; align-items: center; padding: 0.6rem 1rem; font-size: 1.02rem; font-weight: 500; }
  .vol input { flex: 1; min-width: 0; accent-color: var(--accent-2); }
  .vol .v { min-width: 2.6rem; text-align: right; }
  .sep { height: 1px; margin: 0.3rem 0.6rem; background: var(--line); }
  .sep:first-child, .sep + .sep { display: none; }
  .items button.armed { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 45%, transparent) !important; }
  .items button.on :global(svg) { color: var(--gold, #f5c542); fill: currentColor; }
  .key { display: inline-block; padding: 0 0.35rem; margin-left: 0.25rem; border: 1px solid var(--line); border-radius: 5px; font-size: 0.72rem; font-weight: 600; color: var(--muted); vertical-align: 0.1em; }
  .warn { display: flex; gap: 0.4rem; align-items: center; color: var(--warn, #f5b942); margin: 0.2rem 0 0; }
  .back { color: var(--muted); font-weight: 600; }
  .sub { display: grid; gap: 0.8rem; }
  .slots { display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; }
  .slot { all: unset; cursor: pointer; display: grid; gap: 0.4rem; padding: 0.5rem; border-radius: 12px; border: 1px solid var(--line); background: var(--surface); }
  .shot { aspect-ratio: 4 / 3; border-radius: 8px; background: #000; overflow: hidden; }
  .shot img { width: 100%; height: 100%; object-fit: cover; }
  .sl { font-size: 0.85rem; display: flex; justify-content: space-between; gap: 0.3rem; }
  .opts { display: grid; gap: 0.4rem; }
  .opts.scroll { max-height: 56vh; overflow-y: auto; }
  .o { justify-content: space-between; }
  label.o { display: grid; grid-template-columns: 1fr 1.3fr; cursor: default; }
  .o.hl > span:first-of-type { font-weight: 600; }
  .div { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); padding: 0.8rem 1rem 0.2rem; }
  /* Display and Controls rows: icon, name, value, every row the same shape */
  .opts.ic { gap: 2px; }
  .opts.ic .div { padding: 0.9rem 1rem 0.25rem; display: flex; align-items: baseline; gap: 0.5rem; }
  .opts.ic .div:first-child { padding-top: 0.1rem; }
  .dnote { text-transform: none; letter-spacing: 0; font-size: 0.75rem; opacity: 0.75; font-weight: 400; }
  .opts.ic .o { display: grid; grid-template-columns: 1.2rem 1fr auto; gap: 0.8rem; align-items: center; padding: 0.6rem 1rem; }
  .opts.ic .o > :global(svg) { color: var(--muted); }
  .opts.ic .o.hl > :global(svg), .opts.ic .o:focus > :global(svg), .opts.ic .o:focus-within > :global(svg) { color: var(--sky); }
  .opts.ic .o .v { margin: 0; }
  .muted-v { color: var(--muted) !important; font-weight: 400 !important; font-size: 0.82rem !important; }
  label.o:hover { background: var(--surface); }
  label.o:focus-within { background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 50%, transparent); }
  /* a choice that reads like the On/Off values beside it, not a form field */
  .pick { appearance: none; -webkit-appearance: none; border: 0; outline: none; background: transparent; color: var(--sky); font: inherit; font-size: 0.9rem; font-weight: 600;
    text-align: right; text-align-last: right; cursor: pointer; max-width: 15rem; padding: 0.1rem 1.1rem 0.1rem 0.2rem;
    background-image: linear-gradient(45deg, transparent 50%, currentColor 50%), linear-gradient(135deg, currentColor 50%, transparent 50%);
    background-position: right 0.45rem center, right 0.15rem center; background-size: 0.3rem 0.3rem; background-repeat: no-repeat; }
  .pick option { color: var(--text); background: var(--surface-solid); }
  .seg { display: grid; grid-template-columns: 1fr 1fr; padding: 3px; border-radius: 12px; background: color-mix(in srgb, var(--surface) 70%, transparent); border: 1px solid var(--line); }
  .seg button { all: unset; box-sizing: border-box; cursor: pointer; text-align: center; padding: 0.5rem 0.6rem; border-radius: 9px; font-size: 0.9rem; font-weight: 600; color: var(--muted); }
  .seg button.on { background: var(--grad-soft); color: var(--text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent); }
  .seg button:focus-visible, :global(.pad-mode) .seg button:focus { outline: 2px solid var(--sky); outline-offset: -2px; }
  .hintline { margin: 0 0 0.5rem; }
  .hint { font-size: 0.8rem; padding-top: 0.6rem; border-top: 1px solid var(--line); display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; }
  .hint span { display: flex; gap: 0.35rem; align-items: center; }
  .scroll { max-height: 50vh; overflow-y: auto; padding-right: 4px; }
  .row { display: flex; gap: 0.4rem; align-items: center; }
  .grow { flex: 1; }
  .guide-side { flex: 0 1 1300px; min-width: 0; display: flex; flex-direction: column; padding: 1rem 1.1rem 0.8rem; border-radius: 22px; background: rgba(14, 12, 34, 0.92); border: 1px solid var(--line);
    box-shadow: 0 30px 80px -20px #000; animation: fade 0.15s ease; }
  .gs-f { text-align: center; margin-top: 0.2rem; }
  .gs-h { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); font-weight: 700; margin-bottom: 0.3rem; }
  .guide-full { position: fixed; inset: 0; z-index: 21; display: flex; flex-direction: column; justify-content: center; gap: 0.8rem; padding: 2vh max(2vw, 0.8rem);
    background: rgba(6, 5, 18, 0.94); backdrop-filter: blur(6px); animation: fade 0.15s ease; }
  .guide-full header { display: flex; justify-content: space-between; align-items: center; width: min(1640px, 100%); margin: 0 auto; }
  .guide-full :global(.guide) { width: min(1640px, 100%); margin: 0 auto; }
  .guide-full .title { font-size: 1.5rem; font-weight: 800; }
</style>
