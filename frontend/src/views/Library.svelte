<script>
  import { onMount } from "svelte";
  import { api } from "../lib/api.js";
  import { app, navigate } from "../lib/state.svelte.js";
  import { autoFocus } from "../lib/gamepad.js";
  import GameGrid from "../components/GameGrid.svelte";
  import GameRow from "../components/GameRow.svelte";
  import GameIcons from "../components/GameIcons.svelte";
  import GameTable from "../components/GameTable.svelte";
  import { screen } from "../lib/phone.svelte.js";
  import { savePrefs, applyTheme } from "../lib/state.svelte.js";
  import SystemBanner from "../components/SystemBanner.svelte";
  import SystemContributors from "../components/SystemContributors.svelte";
  import CategoryRows from "../components/CategoryRows.svelte";
  import { CATEGORIES, categoryOf } from "../lib/genres.js";
  import { matchesCategory, categoryLabel } from "../components/CategoryRows.svelte";
  import { VARIANTS, artId, jpName } from "../lib/japanese.js";
  import { canPlayHere, desktopPitch, DOWNLOAD_URL, DESKTOP_AVAILABLE } from "../lib/desktop.js";

  let { systemId = null, favorites = false, japanese = false } = $props();
  let games = $state(null);
  let filter = $state("");
  let sort = $state("az");
  let favOnly = $state(false);
  let genre = $state("");
  let deal = $state(0);     // bumps on each category pick to replay the shuffle
  // how games are shown: boxes (box art), icons (small squares) or details (one per line with stats)
  // phones keep their own choice, a list by default: box art a screen wide shows one game at a time
  let view = $derived(screen.phone ? app.prefs.ui.libViewPhone || "details" : app.prefs.ui.libView || "boxes");
  const VIEWS = [{ id: "boxes", label: "Boxes", icon: "grid" }, { id: "icons", label: "Icons", icon: "palette" }, { id: "details", label: "Details", icon: "folder" }];
  function setView(v) { app.prefs.ui[screen.phone ? "libViewPhone" : "libView"] = v; savePrefs(); }
  function setSize(v) { app.prefs.ui.cardSize = v; applyTheme(); savePrefs(); }

  let system = $derived(app.systems.find((s) => s.id === systemId) || app.shelved.find((s) => s.id === systemId));
  // a system with no games yet (every system is listed on a new server): invite people to add some
  let empty = $derived(!!system && !favorites && Array.isArray(games) && games.length === 0);
  let comp = $state(null);
  $effect(() => {
    const id = systemId;
    comp = null;
    if (empty) api.get(`/api/systems/${id}/completeness`).then((r) => { if (id === systemId) comp = r; }).catch(() => {});
  });
  let canUpload = $derived(!!app.user?.is_admin || ["contributor", "curator"].includes(app.user?.rank));

  onMount(() => {
    load();
    const onFav = (e) => { const g = games?.find((x) => x.id === e.detail.id); if (g) g.fav = e.detail.fav; };
    const onPlayed = () => load(true);
    const onArt = (e) => { const g = games?.find((x) => x.id === e.detail.id); if (g) g[e.detail.target] = e.detail.path; };
    window.addEventListener("rcade:art", onArt);
    window.addEventListener("rcade:fav", onFav);
    window.addEventListener("rcade:played", onPlayed);
    window.addEventListener("rcade:library-changed", onPlayed);   // a contributor added a game
    return () => { window.removeEventListener("rcade:art", onArt); window.removeEventListener("rcade:fav", onFav); window.removeEventListener("rcade:played", onPlayed); window.removeEventListener("rcade:library-changed", onPlayed); };
  });

  async function load(keepFocus = false) {
    const qs = new URLSearchParams();
    if (systemId) qs.set("system", systemId);
    if (favorites) qs.set("favorites", "true");
    if (japanese) qs.set("region", "Japan");
    games = await api.get(`/api/games?${qs}`);
    if (!keepFocus) setTimeout(() => autoFocus(document.querySelector("main .grid") || document.querySelector("main")), 60);
  }

  let genres = $derived(CATEGORIES.filter((c) => (games || []).some((g) => categoryOf(g.genre) === c.id)));

  let shown = $derived.by(() => {
    if (!games) return [];
    let list = games;
    const f = filter.trim().toLowerCase();
    if (f) list = list.filter((g) => g.title.toLowerCase().includes(f) || (g.aka || "").toLowerCase().includes(f));   // (aka: its names elsewhere)
    if (favOnly) list = list.filter((g) => g.fav);
    if (genre) list = list.filter((g) => matchesCategory(g, genre));
    const t = (a, b) => a.sort_title.localeCompare(b.sort_title);
    const SORTS = {
      az: t,
      recent: (a, b) => (b.last_played || 0) - (a.last_played || 0) || t(a, b),
      most: (a, b) => (b.seconds || 0) - (a.seconds || 0) || t(a, b),
      year: (a, b) => (a.year || "9999").localeCompare(b.year || "9999") || t(a, b),
      size: (a, b) => (b.size || 0) - (a.size || 0) || t(a, b),
      popular: (a, b) => (b.played_by || 0) - (a.played_by || 0) || t(a, b),
    };
    // Arcade Legends: most famous first (Pac-Man, Ms. Pac-Man, Galaga…) unless another order is picked
    if (genre.startsWith("legend:") && sort === "az") return [...list].sort((a, b) => (a.famous || 999) - (b.famous || 999));
    // "-rev" (from the Details view's column headers) flips the order
    const rev = sort.endsWith("-rev");
    const by = SORTS[sort.replace(/-rev$/, "")] || t;
    return [...list].sort(rev ? (a, b) => by(b, a) : by);
  });

  // favorites: one group per system, in the sidebar's order
  let groups = $derived.by(() => {
    if (!favorites && !japanese) return [];
    const order = new Map(app.systems.map((sys, i) => [sys.id, i]));
    const by = new Map();
    for (const g of shown) {
      if (!by.has(g.system_id)) by.set(g.system_id, []);
      by.get(g.system_id).push(g);
    }
    return [...by.entries()]
      .sort((x, y) => (order.get(x[0]) ?? 999) - (order.get(y[0]) ?? 999))
      .map(([id, list]) => {
        const name = app.systems.find((sys) => sys.id === id)?.name || id;
        return { id, name: japanese && jpName(id) ? `${jpName(id)} (${name})` : name, games: list };
      });
  });
</script>

<div class="page">
  {#if system?.shelved}
    <div class="warn shelf">
      <b>In the works: {system.name} games can't be played yet.</b>
      {system.note} We're working on it{system.games ? `, and the ${system.games.toLocaleString()} games already here will be playable once it's ready` : ""}.
    </div>
    <SystemBanner {system} count={system.games || null} shelved />
  {:else}
  {#if system}<SystemBanner {system} count={games ? games.length : null} /><SystemContributors {system} />{/if}
  {#if VARIANTS[systemId]}<p class="muted jpnote">Japanese games: play them in English with Translate, in the game's menu (beta).</p>{/if}
  {#if system?.desktop && !canPlayHere(system)}
    <div class="warn desk" style="margin-top: 1rem">
      <b>Desktop app system.</b> {desktopPitch(system)} {DESKTOP_AVAILABLE ? "Its games are listed here, and Play opens them in the app once it's installed." : "Its games are listed here, ready for when it arrives."}
      {#if system.note}<span class="muted">{system.note}</span>{/if}
      {#if DESKTOP_AVAILABLE}<a class="btn" href={DOWNLOAD_URL} onclick={(e) => { e.preventDefault(); navigate(DOWNLOAD_URL); }}>Get the desktop app</a>{/if}
    </div>
  {/if}
  {#if system?.experimental}
    <div class="warn" style="margin-top: 1rem">Experimental: {system.short} games may run slowly on most computers, because browsers can't run this emulator at full speed. Lighter 2D games work best.</div>
  {/if}
  {#if empty}
    <div class="card emptysys">
      <span class="ico" style:--icon={`url(/sys-icons/${artId(system.id)}.png)`}></span>
      <div class="grow">
        <h2>No {system.short} games here yet</h2>
        {#if comp}
          <p class="muted">There are {comp.total.toLocaleString()} {comp.region === "TOSEC" ? "known" : `official ${comp.region_name}`} {system.short} releases.
            {canUpload ? "Own some of them? Upload your dumps and they're playable for everyone here in a minute." : "People with the contributor rank can add the ones they own."}</p>
        {:else}
          <p class="muted">An admin can add a {system.short} folder in Settings › Library, and its games show up here after a scan.</p>
        {/if}
      </div>
      {#if comp}<button class="btn primary" onclick={() => window.dispatchEvent(new CustomEvent("rcade:show-missing", { detail: system.id }))}>See what's missing</button>{/if}
    </div>
  {/if}
  {#if !empty}
  <header class="libhead" class:sys={!!system}>
    <div>
      {#if japanese}
        <div class="maker">Play in English with live translation (beta)</div>
        <h1>Japanese games</h1>
      {:else if !system}
        <div class="maker">Your collection</div>
        <h1>Favorites</h1>
      {/if}
      <!-- a system's page: its count is in the banner; here only while a filter narrows it -->
      {#if !games}<div class="muted">Loading…</div>
      {:else if !system || shown.length !== games.length}<div class="muted">{shown.length.toLocaleString()} of {games.length.toLocaleString()} games{#if genre} · {categoryLabel(genre) || genres.find((g) => g.id === genre)?.name}{/if}</div>{/if}
    </div>
    <div class="tools">
      <input class="input" placeholder="Filter…" bind:value={filter} />
      {#if system && games && !empty}<CategoryRows select {games} selected={genre} onpick={(id) => { genre = id; deal++; }} />{/if}
      <select class="input" bind:value={sort} aria-label="Sort">
        <option value="az">A – Z</option>
        <option value="recent">Recently played</option>
        <option value="most">Most played</option>
        <option value="year">Release year</option>
        <option value="popular">Most popular here</option>
        <option value="size">File size</option>
        {#if sort.endsWith("-rev")}<option value={sort}>{sort.startsWith("az") ? "Z – A" : "Reversed"}</option>{/if}
      </select>
      {#if !favorites}
        <div class="views" role="group" aria-label="View">
          {#each VIEWS as v}
            <button class="vbtn" class:on={view === v.id} aria-pressed={view === v.id} onclick={() => setView(v.id)} title={`${v.label} view`}>
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                {#if v.id === "boxes"}<path d="M4 3h6v8H4zM14 3h6v8h-6zM4 14h6v7H4zM14 14h6v7h-6z" />
                {:else if v.id === "icons"}<path d="M3 3h4v4H3zM10 3h4v4h-4zM17 3h4v4h-4zM3 10h4v4H3zM10 10h4v4h-4zM17 10h4v4h-4zM3 17h4v4H3zM10 17h4v4h-4zM17 17h4v4h-4z" />
                {:else}<path d="M3 5h3M9 5h12M3 12h3M9 12h12M3 19h3M9 19h12" />{/if}
              </svg>
              <span>{v.label}</span>
            </button>
          {/each}
        </div>
        {#if view !== "details"}
          <label class="size" title="Size">
            <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 5h5v5H5z" /></svg>
            <input type="range" min="110" max="280" step="10" value={app.prefs.ui.cardSize || 170} oninput={(e) => setSize(+e.currentTarget.value)} aria-label="Size" />
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18v18H3z" /></svg>
          </label>
        {/if}
      {/if}
      {#if !favorites}
        <button class="btn favbtn" class:on={favOnly} onclick={() => (favOnly = !favOnly)} aria-pressed={favOnly}
          title={favOnly ? "Showing favorites only" : "Show favorites only"} aria-label="Favorites only">★</button>
      {/if}
    </div>
  </header>

  {/if}

  {#if system?.bios_missing?.length}
    <div class="warn">Missing BIOS for {system.short}: {system.bios_missing.join(", ")}. Games may not start until an admin adds it.</div>
  {/if}

  {#if games === null}
    <div class="empty"><div class="spinner" style="margin:auto"></div></div>
  {:else if shown.length && (favorites || japanese)}
    <div class="groups">
    {#each groups as grp (grp.id)}
      <section class="sysgroup">
        <h2><span>{grp.name}</span> <span class="n">{grp.games.length}</span></h2>
        {#if screen.phone}<GameTable games={grp.games} />{:else}<GameRow games={grp.games} />{/if}
      </section>
    {/each}
    </div>
  {:else if shown.length && view === "details"}
    <GameTable games={shown} {sort} onsort={(v) => (sort = v)} />
  {:else if shown.length && view === "icons"}
    <GameIcons games={shown} />
  {:else if shown.length}
    {#key deal}<GameGrid games={shown} shuffle={deal > 0} />{/key}
  {:else if !empty}
    <div class="empty">{japanese ? "No Japanese games here yet." : favorites ? "No favorites yet. Press ★ (or Y on a controller) on any game." : "No games match."}</div>
  {/if}
  {/if}
</div>

<style>
  header { display: flex; justify-content: space-between; align-items: flex-end; gap: 0.6rem 1.5rem; flex-wrap: wrap; margin-bottom: 1.2rem; }
  .maker { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  h1 { margin: 0.3rem 0; font-size: clamp(1.6rem, 3.5vw, 2.4rem); }
  .tools { display: flex; gap: 0.5rem; flex-wrap: wrap; }
  /* a system's page: the tools first, a filter's count after them */
  .libhead.sys { justify-content: flex-start; align-items: center; }
  .libhead.sys > div:first-child { order: 2; }
  .tools .input { width: auto; min-width: 0; }
  .tools input.input { width: 130px; }
  .tools select.input { max-width: 150px; }
  .tools { align-items: center; }
  .views { display: flex; padding: 3px; gap: 2px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); }
  .vbtn { all: unset; cursor: pointer; display: flex; align-items: center; gap: 0.35rem; padding: 0.45rem 0.7rem; border-radius: 9px; font-size: 0.82rem; font-weight: 600; color: var(--muted); }
  .vbtn:hover, .vbtn:focus-visible { color: var(--text); background: var(--surface-2); }
  .vbtn.on { color: var(--text); background: var(--grad-soft); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 60%, transparent); }
  .size { display: flex; align-items: center; gap: 0.45rem; color: var(--muted); }
  .size input { width: 80px; accent-color: var(--accent); }
  .vbtn span { display: none; }      /* icons only (each has its name as a tooltip) */
  .btn.on { background: var(--grad-soft); border-color: var(--accent); }
  /* one system per line, each a horizontal row like Recently played */
  .groups { display: grid; gap: 1.4rem; }
  .sysgroup { min-width: 0; width: 100%; }
  .sysgroup h2 { display: flex; align-items: baseline; gap: 0.6rem; margin: 0 0 0.2rem; font-size: 1.1rem; }
  .sysgroup h2 .n { font-size: 0.85rem; font-weight: 500; color: var(--muted); }
  .jpnote { margin: 0 0 0.9rem; font-size: 0.88rem; }
  .favbtn { padding-inline: 0.85rem; font-size: 1.05rem; line-height: 1; }
  .favbtn:not(.on) { color: var(--muted); }
  .warn.shelf b { display: block; margin-bottom: 0.2rem; }
  .warn { margin-bottom: 1.5rem; padding: 0.7rem 1rem; border-radius: 12px; background: color-mix(in srgb, var(--warn) 12%, transparent); color: var(--warn); }
  /* phones: the grid already fills the width, so no size slider */
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) { .size { display: none; } }
  .emptysys { display: flex; align-items: center; gap: 1.2rem; margin: 1.2rem 0; padding: 1.3rem 1.5rem; }
  .emptysys h2 { margin: 0 0 0.3rem; font-size: 1.15rem; }
  .emptysys p { margin: 0; }
  .emptysys .grow { flex: 1; }
  .emptysys .ico { width: 54px; height: 44px; flex: none; background: var(--accent-2); opacity: 0.85;
    -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  @media (max-width: 640px) { .emptysys { flex-direction: column; align-items: flex-start; } }
</style>
