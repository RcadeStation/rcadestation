<script>
  // Guest side of a multiplayer game: shows the host's stream and sends this
  // player's controller to the host as their port (Player 2, 3 or 4).
  import { onMount, onDestroy } from "svelte";
  import { api, media } from "../lib/api.js";
  import { mergePrefs, playerMapping, labelsOf, KEYBOARD, sysPrefsOf } from "../lib/prefs.js";
  import { readLabel } from "../lib/padfix.js";
  import { styleOf, menuKeys } from "../lib/padstyle.js";
  import { startGamepadNav, focusFirst } from "../lib/gamepad.js";
  import { guest } from "./netplay.js";
  import PadButton from "../components/PadButton.svelte";
  import Icon from "../components/Icon.svelte";
  import ChatPopups from "./ChatPopups.svelte";
  import QuickChat from "./QuickChat.svelte";
  import TouchPad from "./TouchPad.svelte";
  import { isFighting } from "../lib/genres.js";

  const gameId = Number(location.pathname.split("/")[2]);
  const qs = new URLSearchParams(location.search);
  const lobbyId = qs.get("lobby"), hostId = Number(qs.get("host")), slot = Number(qs.get("pslot"));

  let cfg = $state(null);
  let prefs = null;
  let state = $state("connecting");
  let videoEl;
  let stream = $state(null);
  let needClick = $state(false);
  // the Linux desktop app: its web view (WebKitGTK) has no WebRTC video, so a streamed game
  // plays in the PC's browser instead
  const appBridge = (() => { try { return window.rcadeDesktop || window.parent?.rcadeDesktop; } catch { return null; } })();
  const noVideo = !!appBridge && typeof window.RTCPeerConnection === "undefined";
  let opened = $state(false);
  function openInBrowser() { appBridge?.openInBrowser?.(location.href).then(() => (opened = true)).catch(() => {}); }
  let menu = $state(false);
  let padStyle = $state("xbox");
  let volume = $state(1);
  let conn, raf, keepalive;
  let stats = $state(null), statsTimer;
  function toggleStats() {
    if (stats) { clearInterval(statsTimer); stats = null; return; }
    stats = {};
    statsTimer = setInterval(async () => { stats = (await conn?.stats?.()) || {}; }, 1000);
  }
  let mapping = {};
  // touchscreens: on-screen controls while no controller is connected
  let touchDevice = $state(matchMedia("(pointer: coarse)").matches);
  let padCount = $state(0);
  let vw = $state(innerWidth), vh = $state(innerHeight);
  const touch = new Map();     // slot -> value from the on-screen controls
  let showTouch = $derived(touchDevice && padCount === 0 && !!stream && !menu && prefs?.input.touchPad !== "off");
  const keys = new Set();
  let last = new Map();

  onMount(async () => {
    try {
      cfg = await api.get(`/api/games/${gameId}/play`);
      prefs = mergePrefs(cfg.prefs);
      document.documentElement.dataset.theme = prefs.ui.theme;
      document.title = `${cfg.game.title} · Multiplayer`;
      window.parent.postMessage({ type: "rcade:title", title: `Playing ${cfg.game.title} (${cfg.system.short}) · RcadeStation` }, location.origin);
      mapping = mapFor(padStyle);
      volume = prefs.audio.volume;
    } catch {}
    if (noVideo) return;
    conn = guest({
      lobbyId, hostId, slot, name: "", ice: cfg?.ice_servers,
      onStream: (s) => { stream = s; attach(); },
      onState: (s) => (state = s),
    });
    startGamepadNav({ isSuspended: () => !menu, onPadStyle: (st) => (padStyle = st) });
    window.addEventListener("message", (e) => {
      if (e.origin === location.origin && e.data?.type === "rcade:exit-request") leaveGame();
    });
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("keyup", onKeyUp, true);
    window.addEventListener("resize", () => { vw = innerWidth; vh = innerHeight; });
    window.addEventListener("touchstart", () => { touchDevice = true; }, { passive: true, once: true });
    loop();
    keepalive = setInterval(() => sendAll(true), 1000);
  });

  onDestroy(() => { cancelAnimationFrame(raf); clearInterval(keepalive); conn?.leave(); });

  async function attach() {
    if (!videoEl || !stream) return;
    if (videoEl.srcObject !== stream) videoEl.srcObject = stream;   // the same stream gains its sound track: reassigning restarts playback
    videoEl.volume = volume;
    try { await videoEl.play(); needClick = false; }
    catch (e) {
      // the sound track arrives after the picture's: that second attach interrupts
      // the first play() (AbortError), which is no reason to mute. Only a browser
      // that refuses sound without a click (NotAllowedError) gets the button.
      if (e?.name !== "NotAllowedError") return;
      videoEl.muted = true; await videoEl.play().catch(() => {}); needClick = true;
    }
  }
  function unmute() { videoEl.muted = false; videoEl.play(); needClick = false; }

  // ---- input: build RetroPad state from this player's own mapping
  const KEYNAME = { ArrowUp: "up arrow", ArrowDown: "down arrow", ArrowLeft: "left arrow", ArrowRight: "right arrow", Enter: "enter", Tab: "tab", " ": "space" };
  const keyName = (e) => KEYNAME[e.key] || e.key.toLowerCase();
  function onKeyDown(e) {
    if (e.key === "F2") { e.preventDefault(); toggleStats(); return; }
    if (e.key === "Escape" || e.key === "F1") { e.preventDefault(); menu = !menu; if (menu) setTimeout(() => focusFirst(document.querySelector(".gmenu")), 30); return; }
    if (!menu) { keys.add(keyName(e)); if (e.key.startsWith("Arrow") || e.key === " " || e.key === "Tab") e.preventDefault(); }
  }
  function onKeyUp(e) { keys.delete(keyName(e)); }

  let mapStyle = null;
  /** this player's buttons, for the controller in their hands */
  function mapFor(style) {
    mapStyle = style;
    return playerMapping(prefs.input, sysPrefsOf(prefs, cfg.system.id)?.controls, 0, style, cfg.system.id);
  }
  function current() {
    const out = new Map();
    const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
    const p = pads[0];
    if (p && prefs && cfg && styleOf(p) !== mapStyle) mapping = mapFor(styleOf(p));
    for (let i = 0; i < 24; i++) {
      let v = 0;
      for (const label of p ? labelsOf(mapping[i]) : []) {   // any of the slot's buttons
        const val = readLabel(p, label);
        v = Math.max(v, i >= 16 ? (label.includes(":") ? (val > 0.1 ? Math.round(val * 0x7fff) : 0) : (val ? 0x7fff : 0)) : (val > 0.5 ? 1 : 0));
      }
      if (!v && KEYBOARD[i] && keys.has(KEYBOARD[i])) v = i >= 16 ? 0x7fff : 1;
      v = Math.max(v, touch.get(i) || 0);
      out.set(i, menu ? 0 : v);
    }
    return out;
  }

  function sendAll(force = false) {
    const cur = current();
    const diff = [];
    for (const [i, v] of cur) if (force || last.get(i) !== v) diff.push([i, v]);
    last = cur;
    if (diff.length) conn?.sendState(diff);
  }

  let guideHeld = false;
  function loop() {
    raf = requestAnimationFrame(loop);
    const all = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
    if (all.length !== padCount) padCount = all.length;
    const p = all[0];
    const g = !!(p && (p.buttons[16]?.pressed || (p.buttons[8]?.pressed && p.buttons[9]?.pressed)));
    if (g && !guideHeld) { menu = !menu; if (menu) setTimeout(() => focusFirst(document.querySelector(".gmenu")), 30); }
    guideHeld = g;
    sendAll();
  }

  function leaveGame() {
    conn?.leave();
    window.parent.postMessage({ type: "rcade:exit" }, location.origin);
  }
  function setVol(v) { volume = v; if (videoEl) videoEl.volume = v; }
  // the on-screen volume bar, as in a game the player runs (Player.svelte):
  // appears when the mouse moves, fades after a few quiet seconds
  let volShown = $state(false), volHover = false, volTimer, preMute = 0.6;
  function pokeVol() {
    volShown = true;
    clearTimeout(volTimer);
    volTimer = setTimeout(() => { if (!volHover) volShown = false; }, 2500);
  }
  function toggleMute() {
    if (volume > 0) { preMute = volume; setVol(0); } else setVol(preMute || 0.6);
  }
</script>

<svelte:window onpointermove={pokeVol} onpointerdown={pokeVol} />

<div class="stage">
  <video bind:this={videoEl} playsinline autoplay class:on={!!stream} class:above-pad={showTouch && vh > vw}></video>
  {#if showTouch}
    <TouchPad systemId={cfg?.system?.id} fighting={isFighting(cfg?.game)} variant={!!sysPrefsOf(prefs, cfg?.system?.id)?.touchAlt} portrait={vh > vw} top={Math.round(vh * 0.55)}
      send={(slot, v) => { if (v) touch.set(slot, v); else touch.delete(slot); }}
      onmenu={() => { menu = true; setTimeout(() => focusFirst(document.querySelector(".gmenu")), 30); }} />
  {/if}

  {#if state !== "connected" || !stream}
    <div class="wait" style:--bg={cfg?.game.snap ? `url(${media(cfg.game.snap)})` : "none"}>
      <div class="box">
        {#if cfg?.game.cover}<img src={media(cfg.game.cover)} alt="" />{/if}
        <div class="t">{cfg?.game.title || ""}</div>
        <div class="muted">You're Player {slot + 1}</div>
        {#if noVideo}
          <div class="muted">The Linux app can't show a game streamed from the host yet. Play it in your browser, signed in to this server.</div>
          <button class="btn primary" onclick={openInBrowser}>{opened ? "Opened in your browser" : "Open in browser"}</button>
          <button class="btn" onclick={leaveGame}>Back to lobby</button>
        {:else if state === "host-left"}
          <div class="muted">The host left the game.</div>
          <button class="btn primary" onclick={leaveGame}>Back to lobby</button>
        {:else}
          <div class="spinner"></div>
          <div class="muted small">{state === "failed" ? "Connection failed, retrying…" : "Connecting to the host's game…"}</div>
        {/if}
      </div>
    </div>
  {/if}

  {#if needClick}
    <button class="unmute btn primary" onclick={unmute}><Icon name="volume" /> Click for sound</button>
  {/if}

  {#if stream && !menu && !showTouch}
    <!-- tabindex -1 and blur after use: the keyboard keeps going to the game, not the slider -->
    <div class="hud">
      <div class="volbar" class:shown={volShown} role="group" aria-label="Volume"
        onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
        <button tabindex="-1" onclick={(e) => { toggleMute(); e.currentTarget.blur(); }} aria-label={volume > 0 ? "Mute" : "Unmute"} title={volume > 0 ? "Mute" : "Unmute"}>
          <Icon name={volume > 0 ? "volume" : "mute"} size={20} />
        </button>
        <input tabindex="-1" type="range" min="0" max="1" step="0.05" value={volume} style:--pct={`${volume * 100}%`}
          oninput={(e) => setVol(Number(e.currentTarget.value))} onpointerup={(e) => e.currentTarget.blur()} onchange={(e) => e.currentTarget.blur()} aria-label="Volume" />
        <span class="pct">{Math.round(volume * 100)}</span>
      </div>
    </div>
  {/if}

  <div class="badge">P{slot + 1}</div>
  {#if stats}
    <div class="stats">
      <div>ping <b>{stats.rtt ?? "?"}</b> ms · <b>{stats.fps ?? "?"}</b> fps {stats.w ? `@ ${stats.w}×${stats.h}` : ""}</div>
      <div>buffer <b>{stats.buffer ?? "?"}</b> ms · dropped <b>{stats.dropped ?? 0}</b></div>
    </div>
  {/if}
  <ChatPopups myId={cfg?.user_id} />

  {#if menu}
    <div class="menu-wrap">
      <div class="gmenu card" data-nav-scope>
        <div class="title">{cfg?.game.title}</div>
        <div class="muted small">Multiplayer · you're Player {slot + 1}</div>
        <button class="item" data-autofocus onclick={() => (menu = false)}><Icon name="play" /> Resume</button>
        <div class="item vol"><Icon name="volume" /> <input type="range" min="0" max="1" step="0.05" value={volume} oninput={(e) => setVol(Number(e.currentTarget.value))} aria-label="Volume" /></div>
        <button class="item" onclick={toggleStats}><Icon name="bolt" /> Performance stats {stats ? "(on)" : ""}</button>
        <button class="item exit" onclick={leaveGame}><Icon name="exit" /> Leave game</button>
        <QuickChat onsend={() => (menu = false)} />
        <div class="hint muted"><PadButton btn={menuKeys(padStyle).back} style={padStyle} /> Back · The host controls saving and settings</div>
      </div>
    </div>
  {/if}
</div>

<style>
  .hud { position: fixed; left: 1rem; bottom: 1rem; z-index: 16; display: flex; pointer-events: none; }
  .volbar { display: flex; align-items: center; gap: 0.6rem; padding: 0.35rem 0.9rem 0.35rem 0.4rem;
    border-radius: 99px; background: rgba(8, 6, 24, 0.72); border: 1px solid rgba(255,255,255,.12); backdrop-filter: blur(10px); color: #fff;
    opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.3s, transform 0.3s; }
  .volbar.shown { opacity: 1; transform: none; pointer-events: auto; }
  .volbar button { all: unset; cursor: pointer; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; }
  .volbar button:hover { background: rgba(255,255,255,.12); }
  .volbar input { appearance: none; width: 140px; height: 6px; border-radius: 99px; cursor: pointer;
    background: linear-gradient(90deg, var(--accent) var(--pct), rgba(255,255,255,.22) var(--pct)); }
  .volbar input::-webkit-slider-thumb { appearance: none; width: 16px; height: 16px; border-radius: 50%; background: #fff; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 45%, transparent); }
  .volbar input::-moz-range-thumb { width: 16px; height: 16px; border: 0; border-radius: 50%; background: #fff; }
  .volbar .pct { min-width: 2ch; font-size: 0.8rem; font-weight: 600; font-variant-numeric: tabular-nums; opacity: 0.8; }
  .stage { position: fixed; inset: 0; background: #000; display: grid; place-items: center; }
  /* pinned to the viewport: sized from the screen, never from the video's
     aspect ratio (which overflowed tall on wide windows and cut off the bottom) */
  video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; opacity: 0; background: #000; }
  video.above-pad { height: 55%; object-position: center top; }
  video.on { opacity: 1; }
  .wait { position: fixed; inset: 0; display: grid; place-items: center;
    background: linear-gradient(rgba(5,4,18,.85), rgba(5,4,18,.95)), var(--bg); background-size: cover; background-position: center; }
  .box { display: grid; gap: 0.6rem; justify-items: center; text-align: center; }
  .box img { width: 150px; border-radius: 12px; box-shadow: 0 25px 60px -10px #000; }
  .t { font-size: 1.5rem; font-weight: 700; }
  .small { font-size: 0.85rem; }
  .unmute { position: fixed; bottom: 2rem; left: 50%; transform: translateX(-50%); }
  .stats { position: fixed; top: 1rem; left: 1rem; padding: 0.5rem 0.75rem; border-radius: 10px; background: rgba(0,0,0,.7); color: #fff; font: 12px/1.5 ui-monospace, monospace; pointer-events: none; }
  .badge { position: fixed; top: 1rem; right: 1rem; padding: 0.2rem 0.6rem; border-radius: 8px; background: rgba(0,0,0,.55); color: #fff; font-weight: 800; font-size: 0.8rem; opacity: 0.7; }
  .menu-wrap { position: fixed; inset: 0; display: grid; place-items: center; background: rgba(4,3,14,.6); backdrop-filter: blur(4px); }
  .gmenu { width: min(380px, 92vw); display: grid; gap: 0.4rem; background: var(--surface-solid); }
  .title { font-weight: 700; font-size: 1.15rem; }
  .item { display: flex; gap: 0.8rem; align-items: center; padding: 0.8rem 1rem; border-radius: 12px; border: 1px solid transparent; background: none; cursor: pointer; color: var(--text); font-size: 1rem; text-align: left; }
  .item:focus, .item:hover { background: var(--grad-soft); outline: none; }
  .vol input { flex: 1; accent-color: var(--accent); }
  .exit { color: var(--danger); }
  .hint { display: flex; gap: 0.4rem; align-items: center; font-size: 0.78rem; margin-top: 0.4rem; }
</style>
