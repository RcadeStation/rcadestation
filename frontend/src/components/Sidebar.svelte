<script>
  // The systems, grouped by maker (the main menu is in TopNav).
  import { app, route, navigate } from "../lib/state.svelte.js";
  import Icon from "./Icon.svelte";
  import { artId } from "../lib/japanese.js";
  import { marquee } from "../lib/marquee.js";
  import { canPlayHere, desktopPitch } from "../lib/desktop.js";
  const needsApp = (s) => !!s.desktop && !canPlayHere(s);

  let groups = $derived.by(() => {
    const g = new Map();
    for (const s of [...app.systems.filter((x) => !x.experimental), ...app.shelved]) {   // experimental ones: search or a direct link
      if (!g.has(s.maker)) g.set(s.maker, []);
      g.get(s.maker).push(s);     // (Japan's own machines come right after their western ones: the server's order)
    }
    return [...g.entries()];
  });

  function go(e, to) {
    e.preventDefault();
    navigate(to);
  }
  const active = (p) => route.path === p;
</script>

<aside class:open={app.drawer === "systems"}>
  <div class="drawer-head">
    <span>Systems</span>
    <button class="close" onclick={() => (app.drawer = null)} aria-label="Close"><Icon name="close" size={22} /></button>
  </div>
  <div class="systems">
    {#each groups as [maker, systems]}
      <div class="maker">{maker}</div>
      {#each systems as s}
        <a href={`/system/${s.id}`} class:on={route.path === `/system/${s.id}`} class:shelved={s.shelved} class:desk={needsApp(s)} class:nogames={!s.shelved && !s.games} title={s.shelved ? `In the works: ${s.note}` : needsApp(s) ? desktopPitch(s) : !s.games ? "No games yet: see what's missing" : undefined} onclick={(e) => go(e, `/system/${s.id}`)}>
          <span class="ico" style:--icon={`url(/sys-icons/${artId(s.id)}.png)`}></span>
          <span class="name" use:marquee>{s.name}</span>
          {#if s.certified}<span class="cert" title="RcadeStation Certified: lag-free multiplayer, watch mode, RetroAchievements-ready"><svg viewBox="0 0 24 24" aria-label="Certified"><path d="m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z" /></svg></span>
          {:else if s.lockstep}<span class="cert lockstep" title="RcadeStation Lockstep Certified: online multiplayer in the desktop app, lag-free on a home network, a few frames of input delay over the internet"><svg viewBox="0 0 24 24" aria-label="Lockstep Certified"><path d="m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z" /></svg></span>{/if}
          {#if needsApp(s)}<span class="pc" aria-label="Desktop app"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="1.5" /><path d="M9 20h6M12 16v4" /></svg></span>{/if}
          {#if s.shelved}<span class="wip" aria-label="In the works"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.1L3.5 17.2a1.8 1.8 0 0 0 2.5 2.5l5.8-5.8a4 4 0 0 0 5.1-5.4l-2.6 2.6-2.3-.6-.6-2.3z" /></svg></span>{:else if s.games}<span class="n">{s.games}</span>{/if}
          <!-- (a tooltip never shows for controller or keyboard focus: this line does, under the name) -->
          {#if needsApp(s)}<span class="dtip">Needs the RcadeStation desktop app (Windows, Linux), which also runs every other system faster</span>{/if}
        </a>
      {/each}
    {:else}
      <div class="none muted">No systems yet</div>
    {/each}
  </div>

</aside>

<style>
  aside {
    position: sticky; top: var(--top-h, 78px); height: calc(100vh - var(--top-h, 78px)); display: flex; flex-direction: column;
    padding: 0.6rem 0.9rem 1.2rem; border-right: 1px solid var(--line);
    background: color-mix(in srgb, var(--bg) 70%, transparent); backdrop-filter: blur(20px);
  }
  .systems { position: relative; z-index: 1; flex: 1; overflow-y: auto; margin: 0 -0.4rem; padding: 0 0.4rem; }
  .systems a {
    display: flex; align-items: center; gap: 0.6rem; padding: 0.45rem 0.75rem; border-radius: 10px; font-size: 0.93rem;
    color: var(--muted); font-weight: 500; transition: background 0.15s, color 0.15s;
  }
  .systems a:hover { background: var(--surface); color: var(--text); }
  a.on { background: var(--grad-soft); color: var(--text); box-shadow: inset 3px 0 0 var(--accent-2); }
  .maker { font-size: 0.7rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); opacity: 0.7; padding: 1rem 0.75rem 0.35rem; }
  .systems .ico { width: 22px; height: 18px; flex: none; background: currentColor; opacity: 0.8;
    -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  .systems a.on .ico { opacity: 1; color: var(--sky); }
  .systems .name { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .systems .n { font-size: 0.75rem; opacity: 0.6; }
  .systems .cert { display: inline-flex; flex: none; margin-left: -0.3rem; }
  .systems .cert svg { width: 13px; height: 13px; fill: var(--gold, #ffc940); filter: drop-shadow(0 0 3px color-mix(in srgb, var(--gold, #ffc940) 55%, transparent)); }
  /* lockstep: an outlined star, the app's own tier */
  .systems .cert.lockstep svg { fill: none; stroke: #7fd8ff; stroke-width: 2; stroke-linejoin: round; filter: drop-shadow(0 0 3px rgba(127, 216, 255, 0.5)); }
  .systems a.shelved { opacity: 0.45; }
  .systems a.shelved:hover, .systems a.shelved.on { opacity: 0.75; }
  .systems .wip { display: inline-flex; flex: none; }
  /* desktop-only systems outside the desktop app: dimmed, with a PC mark; the reason unfolds on hover and focus */
  .systems a.desk { flex-wrap: wrap; opacity: 0.55; }
  .systems a.desk:hover, .systems a.desk:focus-visible, :global(.pad-mode) .systems a.desk:focus, .systems a.desk.on { opacity: 0.9; }
  .systems .pc { display: inline-flex; flex: none; }
  .systems .pc svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  .systems .dtip { display: none; flex-basis: 100%; padding-left: calc(22px + 0.6rem); font-size: 0.74rem; line-height: 1.3; color: var(--sky); }
  .systems a.desk:hover .dtip, .systems a.desk:focus-visible .dtip, :global(.pad-mode) .systems a.desk:focus .dtip, .systems a.desk.on .dtip { display: block; }
  .systems .wip svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linejoin: round; }
  .none { padding: 1rem 0.75rem; font-size: 0.9rem; }
  .drawer-head { display: none; }
  /* phones: a drawer from the left, opened from the menu button */
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    aside {
      position: fixed; top: 0; left: 0; bottom: 0; z-index: 60; width: min(86vw, 330px); height: auto;
      padding: max(0.6rem, env(safe-area-inset-top)) 0.9rem max(1rem, env(safe-area-inset-bottom));
      background: var(--bg); border-right: 1px solid var(--line); box-shadow: 20px 0 60px -20px rgba(0, 0, 0, 0.7);
      transform: translateX(-105%); transition: transform 0.22s ease; visibility: hidden;
    }
    aside.open { transform: none; visibility: visible; }
    .drawer-head { display: flex; align-items: center; justify-content: space-between; padding: 0.3rem 0.4rem 0.2rem 0.75rem; font-weight: 700; font-size: 1.1rem; }
    .close { all: unset; cursor: pointer; display: grid; place-items: center; width: 44px; height: 44px; border-radius: 12px; }
    .systems a { padding: 0.7rem 0.75rem; font-size: 1rem; }
  }
  a.nogames:not(.on):not(:hover) .name, a.nogames:not(.on):not(:hover) .ico { opacity: 0.45; }
</style>
