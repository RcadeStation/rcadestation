<script>
  // Icons view: small square tiles (a screenshot, else the box art) with the
  // title underneath. Many more games per screen than Boxes.
  import { onMount } from "svelte";
  import { app } from "../lib/state.svelte.js";
  import { media } from "../lib/api.js";
  import { launch, toggleFav, focusedGameId } from "../lib/actions.js";
  let { games } = $props();
  let failed = $state({});

  onMount(() => {
    const byId = (id) => games.find((g) => g.id === id);
    const y = () => { if (app.sheet !== null) return; const g = byId(focusedGameId()); if (g) toggleFav(g); };
    const start = () => { if (app.sheet !== null) return; const id = focusedGameId(); if (id) launch(id, { slot: 0 }); };
    window.addEventListener("rcade:y", y);
    window.addEventListener("rcade:start", start);
    return () => { window.removeEventListener("rcade:y", y); window.removeEventListener("rcade:start", start); };
  });
  const art = (g) => (g.snap && !failed[`s${g.id}`] ? ["s", g.snap] : g.cover && !failed[`c${g.id}`] ? ["c", g.cover] : null);
</script>

<div class="icons">
  {#each games as g (g.id)}
    {@const a = art(g)}
    <button class="ic" data-game-id={g.id} onclick={() => (app.sheet = g.id)} title={g.title}>
      <span class="tile" class:cover={a?.[0] === "c"}>
        {#if a}<img src={media(a[1])} alt="" loading="lazy" decoding="async" onerror={() => (failed[`${a[0]}${g.id}`] = true)} />
        {:else}<span class="ph">{g.title.slice(0, 2)}</span>{/if}
        {#if g.fav}<span class="fav">★</span>{/if}
      </span>
      <span class="t">{g.title}</span>
    </button>
  {/each}
</div>

<style>
  .icons { display: grid; gap: 1rem 0.8rem; grid-template-columns: repeat(auto-fill, minmax(calc(var(--card-w, 170px) * 0.62), 1fr)); }
  .ic { all: unset; cursor: pointer; display: grid; gap: 0.4rem; justify-items: center; text-align: center; min-width: 0; }
  .tile { position: relative; width: 100%; aspect-ratio: 1; border-radius: 16px; overflow: hidden; background: var(--surface); border: 1px solid var(--line);
    display: grid; place-items: center; transition: transform 0.15s, box-shadow 0.15s, border-color 0.15s; }
  .tile img { width: 100%; height: 100%; object-fit: cover; }
  .tile.cover img { object-fit: contain; padding: 6px; }
  .ph { font-weight: 800; font-size: 1.3rem; color: var(--muted); text-transform: uppercase; }
  .fav { position: absolute; top: 4px; right: 6px; color: #f5c542; font-size: 0.85rem; text-shadow: 0 1px 4px rgba(0,0,0,.8); }
  .t { font-size: 0.78rem; font-weight: 600; line-height: 1.2; width: 100%; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; }
  .ic:hover .tile { transform: translateY(-3px); border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
  .ic:focus-visible, :global(.pad-mode) .ic:focus { outline: none; }
  .ic:focus-visible .tile, :global(.pad-mode) .ic:focus .tile { border-color: var(--sky); box-shadow: 0 0 0 3px var(--sky); transform: translateY(-3px); }
</style>
