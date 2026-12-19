<script>
  // Phones: the main sections as a tab bar along the bottom, in thumb reach.
  import { route, navigate } from "../lib/state.svelte.js";
  import { lobby } from "../lib/lobby.svelte.js";
  import Icon from "./Icon.svelte";

  const TABS = [
    { to: "/", label: "Home", icon: "home", on: (p) => p === "/" },
    { to: "/favorites", label: "Favorites", icon: "star", on: (p) => p === "/favorites" },
    { to: "/search", label: "Search", icon: "search", on: (p) => p === "/search" },
    { to: "/soundtest", label: "Sound Test", icon: "music", on: (p) => p === "/soundtest" },
    { to: "/multiplayer", label: "Multiplayer", icon: "users", on: (p) => p.startsWith("/multiplayer") || p.startsWith("/relay") },
    { to: "/settings", label: "Settings", icon: "settings", on: (p) => p.startsWith("/settings") || p === "/help" },
  ];
</script>

<nav class="tabbar" aria-label="Main">
  {#each TABS as t}
    <a href={t.to} class:on={t.on(route.path)} aria-current={t.on(route.path) ? "page" : undefined}
      onclick={(e) => { e.preventDefault(); navigate(t.to); }}>
      <span class="i"><Icon name={t.icon} size={22} />{#if t.to === "/multiplayer" && lobby.current}<span class="dot"></span>{/if}</span>
      <span class="l">{t.label}</span>
    </a>
  {/each}
</nav>

<style>
  .tabbar {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 40;
    padding: 0.35rem 0.4rem max(0.4rem, env(safe-area-inset-bottom));
    background: color-mix(in srgb, var(--bg) 86%, transparent); backdrop-filter: blur(20px);
    border-top: 1px solid var(--line);
  }
  a { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 0.18rem; padding: 0.35rem 0 0.2rem; border-radius: 12px;
    color: var(--muted); font-size: 0.68rem; font-weight: 600; -webkit-tap-highlight-color: transparent;
    min-width: 0; white-space: nowrap; }
  a.on { color: var(--text); }
  a.on .i { background: var(--grad-soft); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 50%, transparent); }
  .i { position: relative; display: grid; place-items: center; width: 52px; height: 30px; border-radius: 999px; }
  .dot { position: absolute; top: 3px; right: 12px; width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) { .tabbar { display: flex; } }
  /* phones on their side: one slim row, icon beside the label */
  @media (max-width: 860px) and (max-height: 500px), (max-height: 500px) and (pointer: coarse) {
    .tabbar { padding: 0.2rem max(0.4rem, env(safe-area-inset-right)) max(0.2rem, env(safe-area-inset-bottom)) max(0.4rem, env(safe-area-inset-left)); }
    a { flex-direction: row; justify-content: center; gap: 0.3rem; padding: 0.15rem 0; font-size: 0.72rem; }
    .i { width: 40px; height: 28px; }
  }
</style>
