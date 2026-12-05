<script>
  // Runs the emulator in a same-origin iframe. Tearing the iframe down on exit
  // frees all of the core's memory, and the page keeps the user's
  // click activation, so audio is allowed to start.
  import { onMount } from "svelte";
  import { app, loadSystems, navigate } from "../lib/state.svelte.js";
  import { send, lobby } from "../lib/lobby.svelte.js";
  import Avatar from "./Avatar.svelte";
  import { autoFocus } from "../lib/gamepad.js";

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
  }
  if (p.watch) {
    qs.set("role", "watch");
    qs.set("source", p.watch.source);
    qs.set("wname", p.watch.name || "");
  }
  const src = `/player/${p.id}${qs.toString() ? "?" + qs : ""}`;
  const returnFocus = document.activeElement;

  onMount(() => {
    // tell everyone what we're playing (user list), and name the tab for Discord-style tools
    if (p.watch) send("presence", { watching: p.watch.target });
    else send("presence", { game_id: p.id, lobby: p.netplay?.lobby || null });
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
      if (e.data?.type === "rcade:fullscreen") toggleFs();
      if (e.data?.type === "rcade:title") document.title = e.data.title;
      // in-game quick chat: the lobby in multiplayer, otherwise the people watching you
      if (e.data?.type === "rcade:chat-send") send(p.netplay ? "chat" : "wchat", { text: String(e.data.text || "").slice(0, 300) });
    };
    window.addEventListener("message", onMsg);
    // lobby says the multiplayer game is over: guests leave; the host's own
    // player ends it itself
    const onEnd = () => { if (p.netplay?.role !== "host") close(); };
    window.addEventListener("rcade:netplay-end", onEnd);
    const onReqExit = () => frame?.contentWindow?.postMessage({ type: "rcade:exit-request" }, location.origin);
    window.addEventListener("rcade:request-exit", onReqExit);
    const onChat = (e) => frame?.contentWindow?.postMessage({ type: "rcade:chat", msg: e.detail }, location.origin);
    window.addEventListener("rcade:chat", onChat);
    setTimeout(() => frame?.focus(), 50);
    // watching plays on a TV over the middle column; the rest of the site stays usable
    const fit = () => {
      const m = document.querySelector(".shell > main")?.getBoundingClientRect();
      const top = document.querySelector(".topnav")?.getBoundingClientRect().bottom || 0;
      box = m ? { left: m.left, width: m.width, top } : { left: 0, width: window.innerWidth, top: 0 };
    };
    fit();
    window.addEventListener("resize", fit);
    return () => { document.title = prevTitle; window.removeEventListener("message", onMsg); window.removeEventListener("rcade:netplay-end", onEnd); window.removeEventListener("rcade:chat", onChat); window.removeEventListener("rcade:request-exit", onReqExit); window.removeEventListener("resize", fit); };
  });

  let box = $state(null);       // the middle column, for the watch TV
  let big = $state(false);      // watching: TV blown up to the whole window
  let tvMode = $derived(!!p.watch && !big);
  // The watch scene: the site's own picture if an admin added one
  // (data/media/overlays/scene.webp, screen opening in the same place as the
  // default's), else the CRT room (based on TreyM's "JCPenney Bedroom"
  // RetroArch overlay), else the drawn CRT scene.
  const SCENES = ["/media/overlays/scene.webp", "/overlays/crt-room.webp", "/overlays/crt-default.svg"];
  let sceneIdx = $state(0);
  let SCENE = $derived(SCENES[sceneIdx]);
  let sceneOk = $state(true);   // without any scene image, the game fills the frame

  function toggleFs() {
    if (p.watch) big = !big;
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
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
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    const id = p.id;
    send("presence", { game_id: null });
    if (p.watch) send("unwatch");
    app.playing = null;
    if (p.netplay) navigate(`/multiplayer/${p.netplay.lobby}`);
    window.dispatchEvent(new CustomEvent("rcade:played", { detail: { id } }));
    loadSystems().catch(() => {});
    setTimeout(() => {
      if (returnFocus && document.contains(returnFocus)) returnFocus.focus();
      else autoFocus();
    }, 60);
  }
</script>

<!-- watching: the game plays on a CRT in a room scene, filling the middle
     column like a page (the iframe never moves, so switching to full screen
     doesn't restart the game) -->
<div class={tvMode ? "theater" : "host"}
  style:left={tvMode ? (box ? `${box.left}px` : "250px") : null}
  style:width={tvMode ? (box ? `${box.width}px` : "calc(100vw - 250px)") : null}
  style:top={tvMode ? `${box?.top ?? 78}px` : null}
  style:--top={`${box?.top ?? 78}px`}>
  {#if tvMode}
    <header class="w-head">
      <div class="w-title">Watching <b>{p.watch.name || "a player"}</b></div>
      <div class="w-actions">
        <button class="btn" onclick={toggleFs}>Full screen</button>
        <button class="btn" onclick={stopWatching}>Stop watching</button>
      </div>
    </header>
  {/if}
  <div class="frame-wrap" class:scene={tvMode} class:plain={tvMode && !sceneOk}>
    <div class="frame-in" class:screen={tvMode}>
      <iframe bind:this={frame} {src} title={p.watch ? `Watching ${p.watch.name || ""}` : "Game"} allow="gamepad; fullscreen; autoplay; cross-origin-isolated"></iframe>
    </div>
    {#if tvMode && sceneOk}
      <img class="scene-img" src={SCENE} alt="" aria-hidden="true" onerror={() => { if (sceneIdx < SCENES.length - 1) sceneIdx++; else sceneOk = false; }} />
    {/if}
  </div>
  {#if tvMode}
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

  /* the watch page: a room scene with a CRT, the game in its screen.
     The default scene is public/overlays/crt-default.svg (1920x1080); a custom
     data/media/overlays/scene.webp must keep the screen opening below. */
  .theater { position: fixed; bottom: 0; z-index: 40; display: grid; grid-template-columns: minmax(0, 1fr) 300px; grid-template-rows: auto minmax(0, 1fr);
    column-gap: 1.2rem; row-gap: 0.9rem; padding: 1.2rem 1.6rem 1.4rem; background: var(--backdrop); overflow: hidden; }
  .w-head { grid-column: 1; display: flex; align-items: center; gap: 1rem; }
  .w-title { font-size: 1.15rem; }
  .w-actions { margin-left: auto; display: flex; gap: 0.5rem; }
  .scene { grid-column: 1; grid-row: 2; position: relative; align-self: start; justify-self: center; aspect-ratio: 16 / 9;
    width: min(100%, calc((100vh - var(--top) - 7rem) * 16 / 9)); border-radius: 18px; overflow: hidden; box-shadow: 0 30px 70px -20px rgba(0,0,0,.8); }
  .screen { position: absolute; left: 25.16%; top: 17.87%; width: 49.64%; height: 64.63%; background: #000; overflow: hidden; border-radius: 3% / 4%; }
  .screen iframe { position: absolute; inset: 0; }
  .scene-img { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 1; }
  .scene.plain .screen { inset: 0; width: auto; height: auto; border-radius: 18px; }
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
