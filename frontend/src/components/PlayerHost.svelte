<script>
  import CrtBezel from "./CrtBezel.svelte";
  import { BEZEL } from "../lib/bezel.js";
  // Runs the emulator in a same-origin iframe. Tearing the iframe down on exit
  // frees all of the core's memory, and the page keeps the user's
  // click activation, so audio is allowed to start.
  import { onMount } from "svelte";
  import { app, loadSystems, navigate, toast } from "../lib/state.svelte.js";
  import { send, lobby } from "../lib/lobby.svelte.js";
  import { sayRelay } from "../lib/relay.svelte.js";
  import Avatar from "./Avatar.svelte";
  import Icon from "./Icon.svelte";
  import { keepPlace } from "../lib/gamepad.js";
  import { inApp, playNative } from "../lib/desktop.js";

  let frame;
  const p = app.playing;
  const qs = new URLSearchParams();
  if (p.slot !== null && p.slot !== undefined) qs.set("slot", p.slot);
  if (p.fresh) qs.set("fresh", "1");
  if (p.netplay) {
    qs.set("lobby", p.netplay.lobby);
    qs.set("role", p.netplay.role);
    qs.set("pslot", p.netplay.slot);
    qs.set("host", p.netplay.host);
    if (p.netplay.sync) { qs.set("sync", "1"); qs.set("slots", (p.netplay.slots || []).join(",")); }
    if (p.netplay.lockstep) qs.set("lockstep", "1");
    if (p.netplay.stream) qs.set("stream", "1");   // (the host's app streams its emulator program: hoststream.rs)
    if (p.netplay.lan) { qs.set("lan", "1"); qs.set("pname", p.netplay.name || ""); }                // (LAN Play: everyone their own game, lobby.py LAN_SYSTEMS)     // (the app's big 3D systems: sync.js "Lockstep")
    if (p.netplay.link) { qs.set("link", p.netplay.link.join(",")); qs.set("run", p.netplay.run); }
  }
  if (p.relay) qs.set("relay", p.relay);
  if (p.watch) {
    qs.set("role", "watch");
    qs.set("source", p.watch.source);
    qs.set("wname", p.watch.name || "");
    if (p.watch.native) qs.set("snative", "1");
  }
  const src = `/player/${p.id}${qs.toString() ? "?" + qs : ""}`;

  onMount(() => {
    // tell everyone what we're playing (user list), and name the tab for Discord-style tools
    if (p.watch) send("presence", { watching: p.watch.target });
    else send("presence", { game_id: p.id, lobby: p.netplay?.lobby || null, relay: p.relay || null });
    const prevTitle = document.title;
    if (!p.watch && document.documentElement.requestFullscreen && navigator.userActivation?.isActive) {
      document.documentElement.requestFullscreen({ navigationUI: "hide" }).catch(() => {});
    }
    const onMsg = (e) => {
      if (e.origin !== location.origin || e.source !== frame?.contentWindow) return;
      if (e.data?.type === "rcade:exit") {
        // the host's lobby connection outlives the game page, so it carries "end" reliably
        if (p.netplay?.role === "host") send("end");
        close();
      }
      if (e.data?.type === "rcade:relay-done" && e.data.msg) toast(String(e.data.msg));
      // a desktop-only system's game: inside the desktop app, the app runs it
      if (e.data?.type === "rcade:native" && inApp()) {
        close();
        playNative(Number(e.data.id) || p.id, { lobby: e.data.lobby || null, lan: e.data.lan || null, ice: e.data.ice || [] }).catch((err) => toast(err?.message || String(err), "error"));
      }
      if (e.data?.type === "rcade:fullscreen") toggleFs();
      // the app's engine draws the game under the page: let it show through
      if (e.data?.type === "rcade:native-layer") {
        document.documentElement.classList.toggle("native-host", !!e.data.on);
        // (spectators of a core whose states differ between the engines need to know)
        if (!p.watch) send("presence", { game_id: p.id, lobby: p.netplay?.lobby || null, relay: p.relay || null, native: !!e.data.on });
      }
      // a TV-era system: on the CRT or not (the player's CRT TV button); the choice is kept
      if (e.data?.type === "rcade:crt-capable") { crtOk = !!e.data.on; }
      if (e.data?.type === "rcade:overlay") { overlay = !!e.data.on; }
      if (e.data?.type === "rcade:crt-view" && crtOk) setCrt(!crt);
      // the first touch after the back gesture took full screen away
      if (e.data?.type === "rcade:fullscreen-on" && !document.fullscreenElement)
        document.documentElement.requestFullscreen?.({ navigationUI: "hide" }).catch(() => {});
      if (e.data?.type === "rcade:hud") { hudVol = Number(e.data.volume) || 0; if (!e.data.quiet) pokeHud(); }
      if (e.data?.type === "rcade:title") document.title = e.data.title;
      // in-game quick chat: the lobby in multiplayer, otherwise the people watching you
      if (e.data?.type === "rcade:chat-send") {
        const text = String(e.data.text || "").slice(0, 300);
        if (p.relay) sayRelay(p.relay, text);   // the relay's chat (everyone in it, kept with the relay)
        else send(p.netplay ? "chat" : "wchat", { text });
      }
    };
    window.addEventListener("message", onMsg);
    // Phones: the system back gesture steps back through the game menu (submenu ->
    // menu -> game, and from the game opens the menu) instead of leaving. Out of
    // full screen it arrives as a history step: a same-URL entry catches it. In
    // full screen, Android spends it on leaving full screen; that counts as the
    // back step too, and full screen returns at the next touch in the game.
    let unguard = () => {};
    if (!p.watch && matchMedia("(pointer: coarse)").matches) {
      history.pushState({ ...history.state, rcadeGame: true }, "");
      guarded = true;
      let lastBack = 0;
      const back = () => {
        const now = performance.now();
        if (now - lastBack < 600) return;      // one gesture can bring both signals
        lastBack = now;
        frame?.contentWindow?.postMessage({ type: "rcade:sys-back" }, location.origin);
      };
      const onPop = () => {
        if (leaving || !guarded) return;
        history.pushState({ ...history.state, rcadeGame: true }, "");
        back();
      };
      const onFs = () => {
        if (document.fullscreenElement) { fsByUs = false; return; }
        if (leaving || fsByUs) { fsByUs = false; return; }
        back();
        frame?.contentWindow?.postMessage({ type: "rcade:want-fullscreen" }, location.origin);
      };
      window.addEventListener("popstate", onPop);
      document.addEventListener("fullscreenchange", onFs);
      unguard = () => { window.removeEventListener("popstate", onPop); document.removeEventListener("fullscreenchange", onFs); };
    }
    // lobby says the multiplayer game is over: guests leave; the host's own
    // player ends it itself
    const onEnd = () => { if (p.netplay?.role !== "host") close(); };
    window.addEventListener("rcade:netplay-end", onEnd);
    const onReqExit = () => frame?.contentWindow?.postMessage({ type: "rcade:exit-request" }, location.origin);
    window.addEventListener("rcade:request-exit", onReqExit);
    const onChat = (e) => frame?.contentWindow?.postMessage({ type: "rcade:chat", msg: e.detail }, location.origin);
    window.addEventListener("rcade:chat", onChat);
    const onRequest = (e) => frame?.contentWindow?.postMessage({ type: "rcade:relay-request", name: e.detail.name }, location.origin);
    window.addEventListener("rcade:relay-request", onRequest);
    setTimeout(() => frame?.focus(), 50);
    // watching plays on a TV over the middle column; the rest of the site stays usable
    const fit = () => {
      const m = document.querySelector(".shell > main")?.getBoundingClientRect();
      const top = document.querySelector(".topnav")?.getBoundingClientRect().bottom || 0;
      box = m ? { left: m.left, width: m.width, top } : { left: 0, width: window.innerWidth, top: 0 };
    };
    fit();
    window.addEventListener("resize", fit);
    // the desktop app's Guide button (Windows: the page can't see it): the player's menu
    const onGuide = () => frame?.contentWindow?.postMessage({ type: "rcade:menu-toggle" }, location.origin);
    window.addEventListener("rcade:guide", onGuide);
    return () => { window.removeEventListener("rcade:guide", onGuide); document.documentElement.classList.remove("native-host"); window.rcadeDesktop?.engine?.stop().catch(() => {}); unguard(); document.title = prevTitle; window.removeEventListener("message", onMsg); window.removeEventListener("rcade:netplay-end", onEnd); window.removeEventListener("rcade:chat", onChat); window.removeEventListener("rcade:relay-request", onRequest); window.removeEventListener("rcade:request-exit", onReqExit); window.removeEventListener("resize", fit); };
  });

  let box = $state(null);       // the middle column, for the watch TV
  let big = $state(false);      // watching: TV blown up to the whole window
  // playing a TV-era system: the same TV, the whole window, on the player's CRT TV button
  let crtOk = $state(false);
  let overlay = $state(false);   // the player shows its menu (or other UI) over the game
  let crt = $state(localStorage.getItem("rcade.crtView") === "1");
  function setCrt(on) {
    crt = on;
    try { localStorage.setItem("rcade.crtView", on ? "1" : "0"); } catch {}
    setTimeout(() => frame?.focus(), 0);       // (the keyboard stays with the game)
  }
  let playTv = $derived(!p.watch && crt && crtOk);
  let tvMode = $derived((!!p.watch && !big) || playTv);
  // the watch page's TV: a glossy black CRT bezel with the game reflected on it
  const scr = BEZEL.screen;
  // the player's volume bar is under the CRT layer: the TV shows its own,
  // with the full-screen switch, on mouse movement (over the game the player
  // reports it with rcade:hud)
  let hudShown = $state(false), hudVol = $state(1), hudHover = false, hudTimer, preMute = 0.6;
  function pokeHud() {
    hudShown = true;
    clearTimeout(hudTimer);
    hudTimer = setTimeout(() => { if (!hudHover) hudShown = false; }, 2500);
  }
  function setHudVol(v) {
    hudVol = v;
    frame?.contentWindow?.postMessage({ type: "rcade:set-volume", volume: v }, location.origin);
  }

  let guarded = false;    // our same-URL history entry is on top (phones, see onMount)
  let leaving = false;
  let fsByUs = false;     // a full-screen exit we asked for, not the back gesture
  function toggleFs() {
    if (p.watch) big = !big;
    if (document.fullscreenElement) { fsByUs = true; document.exitFullscreen().catch(() => {}); }
    else if (!p.watch || big) document.documentElement.requestFullscreen?.().catch(() => {});
  }
  // chat with the player you're watching
  let chatText = $state("");
  let chatList = $state();
  function sendChat(t) {
    t = (t ?? chatText).trim();
    if (!t) return;
    send("wchat", { text: t.slice(0, 300) });
    chatText = "";
  }
  $effect(() => { lobby.wchat.length; if (chatList) setTimeout(() => chatList.scrollTop = chatList.scrollHeight, 0); });

  function stopWatching() {
    frame?.contentWindow?.postMessage({ type: "rcade:exit-request" }, location.origin);
    setTimeout(() => { if (app.playing === p) close(); }, 1500);
  }

  function close() {
    leaving = true;
    // take our history entry back off first, or the back gesture would need a
    // second swipe later; navigating has to wait until that step has happened
    if (guarded && history.state?.rcadeGame) {
      guarded = false;
      let done = false;
      const go = () => { if (!done) { done = true; window.removeEventListener("popstate", go); finishClose(); } };
      window.addEventListener("popstate", go);
      setTimeout(go, 400);
      history.back();
      return;
    }
    finishClose();
  }
  function finishClose() {
    // Take focus back from the game frame before it goes away: removing a
    // focused iframe leaves the page itself unfocused, and the controller
    // stays ignored until the user clicks somewhere.
    window.focus();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    const id = p.id;
    send("presence", { game_id: null });
    if (p.watch) send("unwatch");
    app.playing = null;
    if (p.netplay) navigate(`/multiplayer/${p.netplay.lobby}`);
    if (p.relay) navigate(`/relay/${p.relay}`);
    window.dispatchEvent(new CustomEvent("rcade:played", { detail: { id } }));
    loadSystems().catch(() => {});
    keepPlace(id);   // back to the game you just left, not the top of the page
  }
</script>

<!-- watching: the game plays on a CRT in a room scene, filling the middle
     column like a page (the iframe never moves, so switching to full screen
     doesn't restart the game) -->
<div class={tvMode ? "theater" : "host"} class:play={playTv}
  style:left={tvMode && !playTv ? (box ? `${box.left}px` : "250px") : null}
  style:width={tvMode && !playTv ? (box ? `${box.width}px` : "calc(100vw - 250px)") : null}
  style:top={tvMode && !playTv ? `${box?.top ?? 78}px` : null}
  style:--top={playTv ? "0px" : `${box?.top ?? 78}px`}>
  {#if tvMode && !playTv}
    <header class="w-head">
      <div class="w-title">Watching <b>{p.watch.name || "a player"}</b></div>
      <div class="w-actions">
        <button class="btn" onclick={toggleFs}>Full screen</button>
        <button class="btn" onclick={stopWatching}>Stop watching</button>
      </div>
    </header>
  {/if}
  <div class="frame-wrap" class:scene={tvMode} role="presentation" onpointermove={() => tvMode && pokeHud()} style:--bx={BEZEL.box}
    style:--sx={`${scr.x * 100}%`} style:--sy={`${scr.y * 100}%`} style:--sw={`${scr.w * 100}%`} style:--sh={`${scr.h * 100}%`}>
    <div class="frame-in" class:screen={tvMode} class:lift={playTv && overlay}>
      <iframe bind:this={frame} {src} title={p.watch ? `Watching ${p.watch.name || ""}` : "Game"} allow="gamepad; fullscreen; autoplay; cross-origin-isolated"></iframe>
    </div>
    {#if tvMode}
      <CrtBezel {frame} />
      <div class="tv-hud" role="presentation" onpointermove={pokeHud}>
        <div class="hudbar" class:shown={hudShown} role="group" aria-label="Volume"
          onpointerenter={() => { hudHover = true; pokeHud(); }} onpointerleave={() => { hudHover = false; pokeHud(); }}>
          <button tabindex="-1" onclick={(e) => { if (hudVol > 0) { preMute = hudVol; setHudVol(0); } else setHudVol(preMute || 0.6); e.currentTarget.blur(); }}
            aria-label={hudVol > 0 ? "Mute" : "Unmute"} title={hudVol > 0 ? "Mute" : "Unmute"}><Icon name={hudVol > 0 ? "volume" : "mute"} size={20} /></button>
          <input tabindex="-1" type="range" min="0" max="1" step="0.05" value={hudVol} style:--pct={`${hudVol * 100}%`}
            oninput={(e) => setHudVol(Number(e.currentTarget.value))} onpointerup={(e) => e.currentTarget.blur()} aria-label="Volume" />
          <span class="pct">{Math.round(hudVol * 100)}</span>
        </div>
        <div class="hudbar right" class:shown={hudShown} role="group" aria-label="Screen"
          onpointerenter={() => { hudHover = true; pokeHud(); }} onpointerleave={() => { hudHover = false; pokeHud(); }}>
          <button class="wide" tabindex="-1" onclick={(e) => { if (playTv) setCrt(false); else toggleFs(); e.currentTarget.blur(); }} title="Full screen"><Icon name="expand" size={20} /><span>Full screen</span></button>
        </div>
      </div>
    {/if}
  </div>
  {#if tvMode && !playTv}
    <aside class="tv-chat" aria-label="Chat">
      <div class="tc-h">Chat with {p.watch.name || "the player"}</div>
      <div class="tc-list" bind:this={chatList}>
        {#each lobby.wchat as m (m.id)}
          <div class="tc-msg"><Avatar avatar={m.user?.avatar} name={m.user?.name} size={20} /><div><b>{m.user?.id === app.user?.id ? "You" : m.user?.name}</b> {m.text}</div></div>
        {:else}
          <p class="tc-empty">Say hi. {p.watch.name || "The player"} sees your messages in their game.</p>
        {/each}
      </div>
      <div class="tc-quick">
        {#each ["Nice!", "GG!", "Wow", "Go go go!"] as q}<button class="btn small" onclick={() => sendChat(q)}>{q}</button>{/each}
      </div>
      <form class="tc-form" onsubmit={(e) => { e.preventDefault(); sendChat(); }}>
        <input class="input" placeholder="Message…" bind:value={chatText} maxlength="300" />
        <button class="btn small primary">Send</button>
      </form>
    </aside>
  {:else if p.watch}
    <button class="btn back-to-tv" onclick={toggleFs}>Back to TV</button>
  {/if}
</div>

<style>
  .host { position: fixed; inset: 0; z-index: 500; background: #000; }
  iframe { width: 100%; height: 100%; border: 0; display: block; }
  .host .frame-wrap, .host .frame-in { width: 100%; height: 100%; }
  .back-to-tv { position: absolute; top: 12px; right: 12px; z-index: 1; opacity: 0.8; }

  /* the watch page: the game on a CRT (components/CrtBezel.svelte draws the
     set around the screen opening; lib/bezel.js holds the geometry) */
  .theater { position: fixed; bottom: 0; z-index: 40; display: grid; grid-template-columns: minmax(0, 1fr) 300px; grid-template-rows: auto minmax(0, 1fr);
    column-gap: 1.2rem; row-gap: 0.9rem; padding: 1.2rem 1.6rem 1.4rem; background: var(--backdrop); overflow: hidden; }
  .w-head { grid-column: 1; display: flex; align-items: center; gap: 1rem; }
  /* playing on the TV: the whole window, the TV alone */
  .theater.play { inset: 0; z-index: 500; grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); padding: 1.2rem; }
  .theater.play .scene { grid-row: 1; width: min(100%, calc((100vh - 2.4rem) * var(--bx))); }
  .w-title { font-size: 1.15rem; }
  .w-actions { margin-left: auto; display: flex; gap: 0.5rem; }
  .scene { grid-column: 1; grid-row: 2; position: relative; align-self: center; justify-self: center; aspect-ratio: var(--bx);
    width: min(100%, calc((100vh - var(--top) - 7rem) * var(--bx))); }
  .screen { position: absolute; left: var(--sx); top: var(--sy); width: var(--sw); height: var(--sh); background: #000; overflow: hidden; border-radius: 1% / 1.3%; }
  .screen iframe { position: absolute; inset: 0; }
  /* CRT View: the player's menu or other UI is up, over the TV's copy of the picture */
  .screen.lift { z-index: 4; }
  /* volume + full screen over the TV (bottom corners of the frame), shown on mouse movement */
  .tv-hud { position: absolute; inset: 0; z-index: 3; pointer-events: none; }
  .hudbar { position: absolute; left: 3%; bottom: 2.5%; display: flex; align-items: center; gap: 0.6rem; padding: 0.35rem 0.9rem 0.35rem 0.4rem;
    border-radius: 99px; background: rgba(8, 6, 24, 0.72); border: 1px solid rgba(255,255,255,.12); backdrop-filter: blur(10px); color: #fff;
    opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.3s, transform 0.3s; }
  .hudbar.right { left: auto; right: 3%; padding: 0.35rem; }
  .hudbar.shown { opacity: 1; transform: none; pointer-events: auto; }
  .hudbar button { all: unset; cursor: pointer; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; }
  .hudbar button.wide { width: auto; height: 34px; padding: 0 0.9rem 0 0.6rem; border-radius: 99px; display: flex; gap: 0.5rem; font-size: 0.85rem; font-weight: 600; }
  .hudbar button:hover { background: rgba(255,255,255,.12); }
  .hudbar input { appearance: none; width: 140px; height: 6px; border-radius: 99px; cursor: pointer;
    background: linear-gradient(90deg, var(--accent) var(--pct), rgba(255,255,255,.22) var(--pct)); }
  .hudbar input::-webkit-slider-thumb { appearance: none; width: 16px; height: 16px; border-radius: 50%; background: #fff; }
  .hudbar input::-moz-range-thumb { width: 16px; height: 16px; border: 0; border-radius: 50%; background: #fff; }
  .hudbar .pct { min-width: 2ch; font-size: 0.8rem; font-weight: 600; font-variant-numeric: tabular-nums; opacity: 0.8; }
  .tv-chat { grid-column: 2; grid-row: 1 / span 2; display: flex; flex-direction: column; min-height: 0; border-radius: 18px;
    background: var(--surface-solid, var(--bg)); border: 1px solid var(--line); padding: 0.9rem; gap: 0.6rem; align-self: stretch; }
  .tc-h { font-weight: 700; font-size: 0.95rem; }
  .tc-list { flex: 1; overflow-y: auto; display: grid; align-content: start; gap: 0.55rem; min-height: 120px; }
  .tc-msg { display: flex; gap: 0.5rem; align-items: flex-start; font-size: 0.88rem; line-height: 1.35; overflow-wrap: anywhere; }
  .tc-empty { color: var(--muted); font-size: 0.85rem; margin: 0; }
  .tc-quick { display: flex; flex-wrap: wrap; gap: 0.3rem; }
  .tc-form { display: flex; gap: 0.4rem; }
  .tc-form .input { min-width: 0; flex: 1; }
</style>
