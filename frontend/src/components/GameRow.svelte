<script>
  import GameCard from "./GameCard.svelte";
  let { games, wide = false } = $props();
</script>

<div class="row-scroll" class:wide>
  {#each games as g (g.id)}
    <div class="cell"><GameCard game={g} showSystem {wide} /></div>
  {/each}
</div>

<style>
  .row-scroll { display: flex; gap: 1.2rem; overflow-x: auto; padding: 0.6rem 0.4rem 1rem; margin: 0 -0.4rem; scroll-snap-type: x proximity; }
  .cell { flex: none; width: var(--card-w, 170px); scroll-snap-align: start; }
  .wide .cell { width: calc(var(--card-w, 170px) * 1.7); }
</style>
