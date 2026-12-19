<script>
  import { onMount } from "svelte";
  import GameCard from "./GameCard.svelte";
  import { launch, toggleFav, focusedGameId } from "../lib/actions.js";
  import { app } from "../lib/state.svelte.js";
  let { games, showSystem = false, shuffle = false } = $props();
  // One system: widen the columns for landscape/square covers so they keep a
  // similar size to portrait boxes. Mixed systems: line cards up at the bottom.
  let sysIds = $derived(new Set(games.map((g) => g.system_id)));
  let colScale = $derived.by(() => {
    if (sysIds.size !== 1) return 1;
    const ar = app.systems.find((s) => s.id === games[0].system_id)?.cover_ar || 0.75;
    return Math.min(Math.max(Math.sqrt(ar / 0.75), 1), 1.45);
  });

  onMount(() => {
    const byId = (id) => games.find((g) => g.id === id);
    const y = () => { if (app.sheet !== null) return; const g = byId(focusedGameId()); if (g) toggleFav(g); };
    const start = () => { if (app.sheet !== null) return; const id = focusedGameId(); if (id) launch(id, { slot: 0 }); };
    window.addEventListener("rcade:y", y);
    window.addEventListener("rcade:start", start);
    return () => { window.removeEventListener("rcade:y", y); window.removeEventListener("rcade:start", start); };
  });
</script>

<div class="grid" class:shuffle class:mixed={sysIds.size > 1} style:--col={colScale}>
  {#each games as g, i (g.id)}
    <div class="cell" style:--i={Math.min(i, 36)}><GameCard game={g} {showSystem} /></div>
  {/each}
</div>

<style>
  .cell { min-width: 0; position: relative; }
  .cell > :global(*) { min-width: 0; max-width: 100%; }
  .cell:focus-within, .cell:hover { z-index: 2; }
  /* card-dealing shuffle when a category is picked */
  .shuffle .cell { animation: deal 0.42s cubic-bezier(0.2, 0.8, 0.25, 1.15) backwards; animation-delay: calc(var(--i) * 18ms); }
  .shuffle .cell:nth-child(odd) { --rot: -7deg; }
  .shuffle .cell:nth-child(even) { --rot: 6deg; }
  @keyframes deal {
    from { opacity: 0; transform: translate(-28px, 34px) rotate(var(--rot, -6deg)) scale(0.82); }
    to { opacity: 1; transform: none; }
  }
  @media (prefers-reduced-motion: reduce) { .shuffle .cell { animation-duration: 0.01s; animation-delay: 0s; } }
  .grid {
    display: grid; gap: 1.6rem 1.2rem;
    grid-template-columns: repeat(auto-fill, minmax(min(calc(var(--card-w, 170px) * var(--col, 1)), 30vw), 1fr));
  }
  .mixed { align-items: end; }
</style>
