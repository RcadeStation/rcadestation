<script>
  import { onMount } from "svelte";
  import { app, route, navigate, match, refreshStatus, loadSystems, applyTheme } from "./lib/state.svelte.js";
  import { startGamepadNav, autoFocus } from "./lib/gamepad.js";
  import Sidebar from "./components/Sidebar.svelte";
  import TopNav from "./components/TopNav.svelte";
  import GameSheet from "./components/GameSheet.svelte";
  import PlayerHost from "./components/PlayerHost.svelte";
  import Toast from "./components/Toast.svelte";
  import UpdateNotice from "./components/UpdateNotice.svelte";
  import PadHints from "./components/PadHints.svelte";
  import UserList from "./components/UserList.svelte";
  import InviteCards from "./components/InviteCards.svelte";
  import TvShell from "./components/TvShell.svelte";
  import Icon from "./components/Icon.svelte";
  import TabBar from "./components/TabBar.svelte";
  import Home from "./views/Home.svelte";
  import Library from "./views/Library.svelte";
  import Search from "./views/Search.svelte";
  import Settings from "./views/Settings.svelte";
  import Setup from "./views/Setup.svelte";
  import Login from "./views/Login.svelte";
  import Help from "./views/Help.svelte";
  import Desktop from "./views/Desktop.svelte";
  import Multiplayer from "./views/Multiplayer.svelte";
  import Lobby from "./views/Lobby.svelte";
  import Relay from "./views/Relay.svelte";
  import SoundTest from "./views/SoundTest.svelte";
  import SoundTestMini from "./components/SoundTestMini.svelte";
  import { snd, pause as pauseMusic } from "./lib/soundtest.svelte.js";
  import { bridge as desktopBridge } from "./lib/desktop.js";
  // (the desktop app's version, small in a corner: which build am I on?)
  const appVersion = desktopBridge()?.version || "";
  import { connectLobby } from "./lib/lobby.svelte.js";

  onMount(async () => {
    applyTheme();
    const s = await refreshStatus();
    gate(s);
    if (app.user) { loadSystems().catch(() => {}); connectLobby(); }
    startGamepadNav({
      isSuspended: () => app.playing !== null,
      onConnectedCount: (n) => (app.gamepads = n),
      onPadStyle: (st) => {
        app.padStyle = st;
        try { localStorage.setItem("rcade.pad", st); } catch {}   // the controller guide shows this pad
      },
    });
    window.addEventListener("rcade:back", onBack);
    window.addEventListener("rcade:x", () => !app.sheet && navigate("/search"));
    window.addEventListener("rcade:tab", onTab);
    setTimeout(() => autoFocus(document.querySelector("main")), 300);
  });

  function gate(s) {
    if (s.needs_admin || (s.user?.is_admin && !s.setup_complete)) return navigate("/setup", { replace: true });
    if (!s.user) return navigate("/login", { replace: true });
    if (["/setup", "/login"].includes(route.path)) navigate("/", { replace: true });
  }

  // B steps focus outward: game grid -> this system in the sidebar -> the
  // first system at the top of the sidebar (and stays there).
  function onBack() {
    if (app.playing !== null) return;
    if (app.sheet !== null) {
      app.sheet = null;
      return;
    }
    if (app.prefs.ui.tvMode) {
      if (route.path !== "/") navigate("/");
      return;
    }
    const first = document.querySelector("aside .systems a");
    const el = document.activeElement;
    const toFirst = () => {
      if (!first) return document.querySelector(".topnav .links a[href='/']")?.focus();
      first.focus();
      first.closest("aside")?.scrollTo?.({ top: 0 });
      first.scrollIntoView({ block: "nearest" });
    };
    const inSidebar = el && el.closest?.("aside");
    if (!inSidebar && !el?.closest?.(".topnav")) {
      const current = document.querySelector("aside a.on");
      if (current && current !== el) {
        current.focus();
        current.scrollIntoView({ block: "nearest" });
        return;
      }
    }
    toFirst();
  }

  // LB/RB: previous/next system
  function onTab(e) {
    if (app.sheet !== null || !app.systems.length) return;
    const m = match("/system/:id");
    const ids = app.systems.filter((s) => !s.experimental).map((s) => s.id);
    let i = m ? ids.indexOf(m.id) : -1;
    if (i < 0 && e.detail < 0) i = 0;
    i = (i + e.detail + ids.length) % ids.length;
    navigate(`/system/${ids[i]}`);
    setTimeout(() => autoFocus(document.querySelector("main")), 250);
  }

  // a game's own sound takes over: Sound Test pauses when one starts
  $effect(() => { if (app.playing !== null) pauseMusic(); });

  let page = $derived.by(() => {
    const p = route.path;
    let m;
    if (p === "/setup") return { c: Setup, bare: true };
    if (p === "/login") return { c: Login, bare: true };
    if (p === "/") return { c: Home };
    if (p === "/favorites") return { c: Library, props: { favorites: true } };
    if (p === "/japanese") return { c: Library, props: { japanese: true }, key: "japanese" };
    if (p === "/search") return { c: Search };
    if (p === "/help") return { c: Help };
    if (p === "/desktop") return { c: Desktop };
    if (p === "/soundtest") return { c: SoundTest };
    if (p === "/multiplayer") return { c: Multiplayer };
    m = match("/multiplayer/:id");
    if (m) return { c: Lobby, props: { id: m.id }, key: "lobby-" + m.id };
    m = match("/relay/:id");
    if (m) return { c: Relay, props: { id: Number(m.id) }, key: "relay-" + m.id };
    m = match("/system/:id");
    if (m) return { c: Library, props: { systemId: m.id }, key: m.id };
    m = match("/settings/:tab");
    if (m || p === "/settings") return { c: Settings, props: { tab: m?.tab || "display" }, key: "settings" };
    return { c: Home };
  });
</script>

{#if !app.ready}
  <div class="boot"><img src="/logo-full.png" alt="" /><div class="spinner"></div></div>
{:else if page.bare}
  <page.c {...page.props || {}} />
{:else if app.user && app.prefs.ui.tvMode}
  <!-- TV mode: the crossbar; other pages open over it -->
  <div inert={app.playing !== null && !app.playing.watch}>
    <TvShell />
    {#if route.path !== "/"}
      <div class="tv-panel">
        <button class="btn tv-back" onclick={() => navigate("/")}><Icon name="back" /> Back</button>
        <main>
          {#key page.key}
            <page.c {...page.props || {}} />
          {/key}
        </main>
      </div>
    {/if}
  </div>
  {#if app.sheet !== null}
    {#key app.sheet}<GameSheet id={app.sheet} />{/key}
  {/if}
{:else if app.user}
  <div class="shell" class:with-users={app.prefs.ui.showUsers !== false} inert={app.playing !== null && !app.playing.watch}>
    <TopNav />
    <Sidebar />
    <main>
      {#key page.key}
        <page.c {...page.props || {}} />
      {/key}
    </main>
    {#if app.prefs.ui.showUsers !== false}<div class="userscol" class:open={app.drawer === "users"}><UserList /></div>{/if}
    {#if app.drawer}<button class="scrim" aria-label="Close" onclick={() => (app.drawer = null)}></button>{/if}
    <TabBar />
  </div>
  {#if app.sheet !== null}
    {#key app.sheet}<GameSheet id={app.sheet} />{/key}
  {/if}
  {#if app.gamepads && app.playing === null}
    <PadHints />
  {/if}
  {#if snd.index >= 0 && route.path !== "/soundtest" && app.playing === null}
    <SoundTestMini />
  {/if}
{/if}

{#if app.playing !== null}
  <PlayerHost />
{/if}
{#if app.user}<InviteCards />{/if}
<Toast />
{#if app.user}<UpdateNotice />{/if}
{#if appVersion && app.playing === null}
  <div class="app-version" aria-hidden="true">RcadeStation app {appVersion}</div>
{/if}

<style>
  .app-version { position: fixed; left: 6px; bottom: 4px; z-index: 5; font-size: 10px; opacity: 0.45; pointer-events: none; user-select: none; color: var(--muted, #999); }
  .boot { height: 100vh; display: grid; place-items: center; align-content: center; gap: 2rem; }
  .boot img { height: 210px; margin: -30px 0; animation: pulse 1.6s ease-in-out infinite; }
  @keyframes pulse { 50% { transform: scale(1.04); opacity: 0.85; } }
  .shell { display: grid; grid-template-columns: 250px 1fr; grid-template-rows: auto 1fr; min-height: 100vh; --top-h: 78px; }
  .shell > :global(.topnav) { grid-column: 1 / -1; }
  .tv-panel { position: fixed; inset: 0; z-index: 50; overflow-y: auto; background: var(--backdrop); }
  .tv-panel main { max-width: 1500px; margin: 0 auto; }
  .tv-back { position: sticky; top: 1rem; left: 1rem; margin: 1rem; z-index: 2; }
  .shell.with-users { grid-template-columns: 250px minmax(0, 1fr) 260px; }
  main { min-width: 0; }
  .scrim { all: unset; position: fixed; inset: 0; z-index: 55; background: rgba(0, 0, 0, 0.5); backdrop-filter: blur(2px); }
  /* narrower windows: the player list slides in from the right */
  @media (max-width: 1250px) {
    .shell.with-users { grid-template-columns: 250px minmax(0, 1fr); }
    .userscol { position: fixed; top: 0; right: 0; bottom: 0; z-index: 60; width: min(86vw, 330px); background: var(--bg);
      border-left: 1px solid var(--line); box-shadow: -20px 0 60px -20px rgba(0, 0, 0, 0.7);
      transform: translateX(105%); transition: transform 0.22s ease; visibility: hidden; padding-top: env(safe-area-inset-top); }
    .userscol.open { transform: none; visibility: visible; }
    .userscol :global(.users) { position: static; height: 100%; border-left: 0; }
  }
  /* phones: one column; systems in a drawer, the main sections in a tab bar */
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    .shell, .shell.with-users { grid-template-columns: minmax(0, 1fr); --top-h: 60px; }
    main { padding-bottom: calc(76px + env(safe-area-inset-bottom)); }
  }
  @media (max-width: 860px) and (max-height: 500px), (max-height: 500px) and (pointer: coarse) {
    .shell, .shell.with-users { --top-h: 48px; }
    main { padding-bottom: calc(50px + env(safe-area-inset-bottom)); }
  }
</style>
