<script>
  // Choose a system, then a game (with search). Used when creating a lobby or changing its game.
  import { api, media } from "../lib/api.js";
  import { app } from "../lib/state.svelte.js";

  // systems: only these (the link cable takes Game Boy games only)
  // twoPlayer: games for two or more first, the rest behind a "show all" (the link cable: a
  // one-player game has nothing to do over it; a game whose player count isn't known can be shown)
  let { onpick, initialSystem = null, systems = null, twoPlayer = false } = $props();
  let all = $state(false);
  // (a system whose games have no player counts at all: nothing to go by, all of them)
  let sift = $derived(twoPlayer && !all && games.some((g) => g.players));
  let choices = $derived(app.systems.filter((s) => s.games && (!systems || systems.includes(s.id))));
  let system = $state(initialSystem || app.systems.find((s) => s.games && (!systems || systems.includes(s.id)))?.id || "");
  let q = $state("");
  let games = $state([]);
  let loading = $state(false);
  let limit = $state(150);   // grows as you scroll, so big libraries stay quick

  $effect(() => { if (system) { limit = 150; load(system); } });
  $effect(() => { q; limit = 150; });

  // A slow list for the system shown first can arrive after the one picked
  // since: only the newest request's answer is used.
  let wanted = "";
  async function load(sid) {
    wanted = sid;
    loading = true;
    try {
      const list = await api.get(`/api/games?system=${sid}`);
      if (wanted === sid) games = list;
    } finally { if (wanted === sid) loading = false; }
  }

  let matches = $derived.by(() => {
    const f = q.trim().toLowerCase();
    const pool = sift ? games.filter((g) => g.players >= 2) : games;
    return f ? pool.filter((g) => g.title.toLowerCase().includes(f) || (g.aka || "").toLowerCase().includes(f)) : pool;
  });
  let shown = $derived(matches.slice(0, limit));
  let hidden = $derived(sift ? games.length - games.filter((g) => g.players >= 2).length : 0);

  function onScroll(e) {
    const el = e.currentTarget;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 400 && limit < matches.length) limit += 150;
  }
</script>

<div class="picker">
  <div class="row">
    <select class="input" bind:value={system} aria-label="System">
      {#each choices as s}<option value={s.id}>{s.name}</option>{/each}
    </select>
    <input class="input" placeholder="Search games…" bind:value={q} />
  </div>
  <div class="list" onscroll={onScroll}>
    {#if loading}
      <div class="spinner" style="margin:2rem auto"></div>
    {:else}
      {#each shown as g (g.id)}
        <button class="g" onclick={() => onpick?.(g)}>
          {#if g.cover}<img src={media(g.cover)} alt="" loading="lazy" />{:else}<span class="ph"></span>{/if}
          <span class="t">{g.title}</span>
          {#if g.players}<span class="pl">{g.players}P</span>{/if}
        </button>
      {:else}
        <div class="muted empty">{hidden ? "No two-player games found." : "No games found."}</div>
      {/each}
      {#if hidden}
        <button class="more btn small" onclick={() => (all = true)}>Show one-player games too ({hidden.toLocaleString()})</button>
      {/if}
      {#if limit < matches.length}
        <button class="more btn small" onclick={() => (limit += 300)}>Show more ({(matches.length - limit).toLocaleString()} left)</button>
      {/if}
    {/if}
  </div>
</div>

<style>
  .picker { display: grid; gap: 0.8rem; }
  .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 0.6rem; }
  .list { max-height: 46vh; overflow-y: auto; display: grid; gap: 3px; padding-right: 4px; }
  .g { all: unset; box-sizing: border-box; cursor: pointer; display: flex; gap: 0.8rem; align-items: center; padding: 0.35rem 0.6rem; border-radius: 10px; }
  .g:hover, .g:focus-visible, :global(.pad-mode) .g:focus { background: var(--grad-soft); outline: none; }
  img, .ph { width: 34px; height: 44px; object-fit: contain; border-radius: 4px; background: var(--surface-2); flex: none; }
  .t { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pl { font-size: 0.75rem; color: var(--sky); }
  .empty { padding: 1rem; }
  .more { margin: 0.5rem auto; }
</style>
