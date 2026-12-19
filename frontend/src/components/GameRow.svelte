<script>
  import GameCard from "./GameCard.svelte";
  import { app } from "../lib/state.svelte.js";
  let { games, wide = false } = $props();
  // Same art height for every card in a row: wider covers get wider cells.
  const ar = (g) => app.systems.find((s) => s.id === g.system_id)?.cover_ar || 0.75;
</script>

<div class="row-scroll" class:wide>
  {#each games as g (g.id)}
    <div class="cell" style:--w={Math.min(ar(g) / 0.75, 2)}><GameCard game={g} showSystem {wide} /></div>
  {/each}
</div>

<style>
  .row-scroll { display: flex; gap: 1.2rem; overflow-x: auto; padding: 0.6rem 0.4rem 1rem; margin: 0 -0.4rem; scroll-snap-type: x proximity; }
  .cell { flex: none; width: min(calc(var(--card-w, 170px) * var(--w, 1)), 36vw); scroll-snap-align: start; }
  .wide .cell { width: min(calc(var(--card-w, 170px) * 1.7), 60vw); }
</style>
