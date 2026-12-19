<script>
  import { onMount } from "svelte";
  import { api } from "../lib/api.js";
  import GameGrid from "../components/GameGrid.svelte";
  import GameTable from "../components/GameTable.svelte";
  import { screen } from "../lib/phone.svelte.js";
  let q = $state("");
  let results = $state([]);
  let busy = $state(false);
  let input;
  let t;
  onMount(() => input?.focus());
  function run() {
    clearTimeout(t);
    t = setTimeout(async () => {
      if (q.trim().length < 2) { results = []; return; }
      busy = true;
      try { results = await api.get(`/api/games?q=${encodeURIComponent(q.trim())}&limit=300`); } finally { busy = false; }
    }, 180);
  }
</script>

<div class="page">
  <div class="bar">
    <input bind:this={input} class="input big" placeholder="Search every system…" bind:value={q} oninput={run} />
    {#if busy}<div class="spinner"></div>{/if}
  </div>
  {#if results.length}
    <div class="section-title">Results <span class="count">{results.length}</span></div>
    {#if screen.phone}<GameTable games={results} showSystem />{:else}<GameGrid games={results} showSystem />{/if}
  {:else if q.trim().length >= 2 && !busy}
    <div class="empty">Nothing found for “{q}”.</div>
  {/if}
</div>

<style>
  .bar { display: flex; gap: 1rem; align-items: center; max-width: 720px; }
  .big { font-size: 1.3rem; padding: 0.9em 1.2em; border-radius: 16px; }
</style>
