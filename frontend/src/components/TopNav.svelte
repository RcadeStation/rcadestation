<script>
  // The main menu, across the top of every page: logo, the main sections as
  // large buttons, then TV mode and your profile.
  import { app, route, navigate, savePrefs } from "../lib/state.svelte.js";
  import { lobby } from "../lib/lobby.svelte.js";
  import Icon from "./Icon.svelte";
  import Logo from "./Logo.svelte";
  import Avatar from "./Avatar.svelte";
  import { bridge, detectOS, DESKTOP_AVAILABLE, DOWNLOAD_URL } from "../lib/desktop.js";

  // In the desktop app: leave full screen and quit (someone who doesn't know Alt+Enter has
  // no window bar to close the app with). In a browser on a computer: get the app.
  const desk = bridge();
  let fs = $state(false);
  async function readFs() { try { fs = !!(await desk.isFullscreen()); } catch {} }
  if (desk?.isFullscreen) {
    readFs();
    window.addEventListener("resize", () => setTimeout(readFs, 150));
  }
  async function toggleFs() { try { fs = !!(await desk.toggleFullscreen()); } catch {} }
  // (the app is for Windows and Linux PCs: not on phones and tablets)
  const offerApp = !desk && DESKTOP_AVAILABLE && ["windows", "linux"].includes(detectOS()) && !matchMedia("(pointer: coarse)").matches;

  const LINKS = [
    { to: "/", label: "Home", icon: "home", on: (p) => p === "/" },
    { to: "/favorites", label: "Favorites", icon: "star", on: (p) => p === "/favorites" },
    { to: "/search", label: "Search", icon: "search", on: (p) => p === "/search" },
    { to: "/soundtest", label: "Sound Test", icon: "music", on: (p) => p === "/soundtest" },
    { to: "/multiplayer", label: "Multiplayer", icon: "users", on: (p) => p.startsWith("/multiplayer") || p.startsWith("/relay") },
    { to: "/help", label: "How to play", icon: "help", on: (p) => p === "/help" },
    { to: "/settings", label: "Settings", icon: "settings", on: (p) => p.startsWith("/settings") && p !== "/settings/account" },
  ];
  function go(e, to) {
    e.preventDefault();
    navigate(to);
  }
</script>

<header class="topnav">
  <button class="iconbtn drawer-btn" onclick={() => (app.drawer = app.drawer === "systems" ? null : "systems")} aria-label="Systems" aria-expanded={app.drawer === "systems"}>
    <Icon name="menu" size={24} />
  </button>
  <a class="brand" href="/" onclick={(e) => go(e, "/")} tabindex="-1" aria-label="RcadeStation home"><Logo height={58} /></a>

  <nav class="links" aria-label="Main">
    {#each LINKS as l}
      <a href={l.to} class="pill" class:on={l.on(route.path)} aria-current={l.on(route.path) ? "page" : undefined} onclick={(e) => go(e, l.to)}>
        <Icon name={l.icon} size={20} /> <span>{l.label}</span>
        {#if l.to === "/multiplayer" && lobby.current}<span class="live">{lobby.current.status === "playing" ? "In game" : "In lobby"}</span>{/if}
      </a>
    {/each}
  </nav>

  <div class="right">
    {#if app.prefs.ui.showUsers !== false}
      <button class="iconbtn users-btn" onclick={() => (app.drawer = app.drawer === "users" ? null : "users")} aria-label="Players" aria-expanded={app.drawer === "users"}>
        <Icon name="users" size={22} /><span class="cnt">{lobby.users.filter((u) => u.online).length}</span>
      </button>
    {/if}
    <button class="pill tv" class:on={app.prefs.ui.tvMode} onclick={() => { app.prefs.ui.tvMode = !app.prefs.ui.tvMode; savePrefs(); }}
      aria-pressed={!!app.prefs.ui.tvMode} title="A crossbar interface for the couch"><Icon name="monitor" size={20} /> <span>TV mode</span><span class="beta">Beta</span></button>
    {#if offerApp}
      <a href={DOWNLOAD_URL} class="pill slim getapp" class:on={route.path === DOWNLOAD_URL} onclick={(e) => go(e, DOWNLOAD_URL)} title="The RcadeStation app for Windows and Linux">
        <Icon name="download" size={20} /> <span>Get the app</span></a>
    {/if}
    {#if desk?.quit}
      <button class="pill slim" onclick={toggleFs} title={fs ? "Show the window bar (Alt+Enter)" : "Full screen (Alt+Enter)"}>
        <Icon name={fs ? "shrink" : "expand"} size={20} /> <span>{fs ? "Exit full screen" : "Full screen"}</span></button>
      <button class="pill slim" onclick={() => desk.quit()} title="Close RcadeStation"><Icon name="exit" size={20} /> <span>Quit</span></button>
    {/if}
    <a href="/settings/account" class="pill me" class:on={route.path === "/settings/account"} onclick={(e) => go(e, "/settings/account")} title="Profile & account">
      <Avatar avatar={app.user?.avatar} name={app.user?.username} size={28} /> <span>{app.user?.username}</span>
    </a>
  </div>
</header>

<style>
  .topnav {
    position: sticky; top: 0; z-index: 30; height: var(--top-h, 78px); display: flex; align-items: center; gap: 1.2rem;
    padding: 0 1.4rem 0 0; border-bottom: 1px solid var(--line);
    background: color-mix(in srgb, var(--bg) 78%, transparent); backdrop-filter: blur(20px);
  }
  .brand { width: 250px; flex: none; display: flex; justify-content: center; }
  .links { display: flex; gap: 0.45rem; align-items: center; min-width: 0; overflow-x: auto; scrollbar-width: none;
    /* room for the focus ring, which the scrolling strip would otherwise clip */
    padding: 12px; margin: -12px; }
  .right { margin-left: auto; display: flex; gap: 0.45rem; align-items: center; flex: none; padding-left: 12px; }
  .pill {
    all: unset; box-sizing: border-box; cursor: pointer; flex: none; display: inline-flex; align-items: center; gap: 0.55rem; height: 46px; padding: 0 1.15rem;
    border-radius: 14px; font-weight: 600; font-size: 1rem; color: var(--muted); border: 1px solid transparent; transition: background 0.15s, color 0.15s, border-color 0.15s;
  }
  .pill:hover { background: var(--surface); color: var(--text); }
  .beta { font-size: 0.58rem; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase; padding: 0.08rem 0.32rem; border-radius: 4px; background: var(--accent-2); color: #fff; margin-left: -0.1rem; }
  .pill.on { color: var(--text); background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 55%, transparent); box-shadow: 0 6px 24px -12px var(--accent); }
  .me { padding-left: 0.5rem; }
  .live { font-size: 0.7rem; font-weight: 700; color: var(--bg); background: var(--ok); padding: 0.12rem 0.45rem; border-radius: 999px; }
  /* (the app's and the download's buttons: icons only before the main links get squeezed) */
  @media (max-width: 1700px) { .right .slim span { display: none; } .right .slim { padding: 0 0.9rem; } }
  @media (max-width: 1400px) { .links .pill span:not(.live), .right .pill:not(.me) span { display: none; } .pill { padding: 0 0.9rem; } }
  .iconbtn { all: unset; box-sizing: border-box; cursor: pointer; display: none; align-items: center; justify-content: center; gap: 0.3rem;
    height: 44px; min-width: 44px; padding: 0 0.6rem; border-radius: 12px; color: var(--text); -webkit-tap-highlight-color: transparent; }
  .iconbtn:hover, .iconbtn[aria-expanded="true"] { background: var(--surface); }
  .cnt { font-size: 0.8rem; font-weight: 700; color: var(--ok); }
  @media (max-width: 1250px) { .users-btn { display: inline-flex; } }
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    .topnav { height: var(--top-h); padding: 0 0.6rem; padding-top: env(safe-area-inset-top); gap: 0.4rem; }
    .drawer-btn { display: inline-flex; }
    .brand { width: auto; }
    .brand :global(img), .brand :global(svg) { height: 48px !important; width: auto; }
    .links, .tv, .getapp { display: none; }
    .me span { display: none; }
    .me { padding: 0 0.35rem; height: 44px; }
    .right { padding-left: 0; gap: 0.2rem; }
  }
  @media (max-width: 860px) and (max-height: 500px), (max-height: 500px) and (pointer: coarse) {
    .topnav { padding-left: max(0.6rem, env(safe-area-inset-left)); padding-right: max(0.6rem, env(safe-area-inset-right)); }
    .brand :global(img), .brand :global(svg) { height: 36px !important; }
  }
</style>
