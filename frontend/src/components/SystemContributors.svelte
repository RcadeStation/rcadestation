<script>
  // The people who added games to a system's library (contributors, curators,
  // admins): a leaderboard with a placemarker (1st, 2nd, 3rd…) per person.
  // Click a person to see the games they added.
  import { api } from "../lib/api.js";
  import { app } from "../lib/state.svelte.js";
  import { rank } from "../lib/ranks.js";
  import Avatar from "./Avatar.svelte";

  let { system } = $props();
  let data = $state(null);
  let open = $state(null);        // id of the person whose games are listed
  let board = $state(false);      // the full leaderboard (one line until then)

  // The system list reloads after every game. Only a real change of system may
  // clear this section, or the page below it jumps.
  let sid = $derived(system.id);
  function load() {
    const id = sid;
    api.get(`/api/systems/${id}/contributors`).then((r) => { if (id === sid) data = r; }).catch(() => {});
  }
  $effect(() => { sid; data = null; open = null; board = false; load(); });
  $effect(() => {
    const on = (e) => { if (e.detail?.systemId === sid) load(); };
    window.addEventListener("rcade:library-changed", on);
    return () => window.removeEventListener("rcade:library-changed", on);
  });

  let canUpload = $derived(!!app.user?.is_admin || ["contributor", "curator"].includes(app.user?.rank));
  const MEDAL = { 1: "gold", 2: "silver", 3: "bronze" };
  function ord(n) {
    const t = n % 100;
    return n + (t >= 11 && t <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"));
  }
  const who = (p) => rank(p.is_admin ? "admin" : p.rank);
  function size(b) {
    if (!b) return "0 MB";
    if (b < 1 << 20) return `${Math.max(1, Math.round(b / 1024))} KB`;
    if (b < 1 << 30) return `${(b / (1 << 20)).toFixed(b < 10 << 20 ? 1 : 0)} MB`;
    return `${(b / (1 << 30)).toFixed(1)} GB`;
  }
  function ago(t) {
    const s = Date.now() / 1000 - t;
    if (s < 3600) return "just now";
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    if (s < 86400 * 30) return `${Math.floor(s / 86400)} d ago`;
    return new Date(t * 1000).toLocaleDateString(undefined, { month: "short", year: "numeric" });
  }
</script>

{#if data?.people?.length}
  <section class="sc" class:open={board} aria-label="Library builders">
    <button class="strip" onclick={() => (board = !board)} aria-expanded={board}>
      <span class="faces">{#each data.people.slice(0, 3) as p (p.id)}<Avatar avatar={p.avatar} name={p.username} size={24} />{/each}</span>
      <span class="sum">Added by <b>{data.people.slice(0, 2).map((p) => p.username).join(", ")}</b>{data.people.length > 2 ? ` +${data.people.length - 2}` : ""}
        <span class="muted"> · {data.games.toLocaleString()} {data.games === 1 ? "game" : "games"}</span></span>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
    </button>
    {#if board}
    <div class="muted small total">{data.games.toLocaleString()} {data.games === 1 ? "game" : "games"} added by {data.people.length === 1 ? "1 person" : `${data.people.length} people`} · {size(data.bytes)} of verified dumps</div>
    <ol class="board">
      {#each data.people as p (p.id)}
        {@const r = who(p)}
        <li class={MEDAL[p.place] || "rest"} class:sel={open === p.id} style:--rank={r.color || "var(--text)"}>
          <button class="card" onclick={() => (open = open === p.id ? null : p.id)} aria-expanded={open === p.id}
            title={`${p.username}: ${p.games} ${p.games === 1 ? "game" : "games"} added to ${system.short || system.name}`}>
            <span class="place" aria-label={`${ord(p.place)} place`}>{p.place}</span>
            <Avatar avatar={p.avatar} name={p.username} size={34} ring={!!MEDAL[p.place]} />
            <span class="who">
              <span class="name">{p.username}</span>
              <span class="meta">
                {#if r.name && (p.is_admin || p.rank)}<span class="rk">{r.name}</span>{" · "}{/if}{size(p.bytes)}{" · "}{ago(p.last_at)}
              </span>
            </span>
            <span class="count"><b>{p.games.toLocaleString()}</b><small>{p.games === 1 ? "game" : "games"}</small></span>
          </button>
          {#if open === p.id}
            <ul class="titles">
              {#each p.titles as t}<li>{t}</li>{/each}
            </ul>
          {/if}
        </li>
      {/each}
    </ol>
    {/if}
  </section>
{:else if data && canUpload && system.release_list && system.games}
  <div class="sc empty muted small">Nobody has added a game to {system.short || system.name} yet. Upload one from <b>See missing</b> above to take 1st place.</div>
{/if}

<style>
  .sc { margin: -0.4rem 0 1rem; }
  .sc.open { padding: 0.8rem 1rem 1rem; border-radius: 18px; border: 1px solid var(--line);
    background: linear-gradient(120deg, color-mix(in srgb, var(--bg-2) 85%, transparent), color-mix(in srgb, var(--surface-solid) 70%, transparent)); }
  .strip { all: unset; cursor: pointer; display: inline-flex; align-items: center; gap: 0.6rem; padding: 0.3rem 0.4rem; border-radius: 999px; font-size: 0.85rem; }
  .strip:hover, .strip:focus-visible { background: color-mix(in srgb, var(--text) 6%, transparent); }
  .strip svg { width: 16px; height: 16px; fill: none; stroke: var(--muted); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; transition: transform 0.2s; }
  .strip[aria-expanded="true"] svg { transform: rotate(180deg); }
  .faces { display: inline-flex; }
  .faces > :global(*) { margin-left: -6px; box-shadow: 0 0 0 2px var(--bg); border-radius: 50%; }
  .faces > :global(*:first-child) { margin-left: 0; }
  .total { margin: 0.5rem 0 0.7rem; }
  .sc.empty { padding: 0.8rem 1.2rem; }
  .board { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.5rem; align-items: start; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); }
  .board > li { --m: color-mix(in srgb, var(--text) 30%, transparent); position: relative; overflow: hidden; border-radius: 12px;
    border: 1px solid color-mix(in srgb, var(--text) 8%, transparent); background: color-mix(in srgb, var(--text) 3%, transparent); }
  .board > li.gold { --m: #f5c542; }
  .board > li.silver { --m: #c9d3e0; }
  .board > li.bronze { --m: #d38a4f; }
  /* medal winners: a thin bar in the medal's color and a faint wash behind */
  .board > li:not(.rest) { border-color: color-mix(in srgb, var(--m) 28%, transparent);
    background: linear-gradient(90deg, color-mix(in srgb, var(--m) 10%, transparent), transparent 70%); }
  .board > li:not(.rest)::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px; background: var(--m);
    box-shadow: 0 0 10px var(--m); }
  .board > li.sel { border-color: color-mix(in srgb, var(--m) 60%, transparent); }
  .card { all: unset; box-sizing: border-box; width: 100%; cursor: pointer; display: flex; align-items: center; gap: 0.65rem; padding: 0.45rem 0.75rem 0.45rem 0.7rem; }
  .card:hover, .card:focus-visible { background: color-mix(in srgb, var(--text) 5%, transparent); }
  .place { flex: none; width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%;
    font-size: 0.72rem; font-weight: 800; font-variant-numeric: tabular-nums; color: var(--muted); }
  li:not(.rest) .place { color: #1a1426; background: radial-gradient(circle at 35% 30%, color-mix(in srgb, var(--m) 55%, #fff), var(--m) 70%);
    box-shadow: 0 0 8px color-mix(in srgb, var(--m) 50%, transparent); }
  .who { flex: 1; min-width: 0; display: grid; line-height: 1.25; }
  .name { font-weight: 700; font-size: 0.92rem; color: var(--rank); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta { font-size: 0.72rem; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rk { color: var(--rank); font-weight: 600; }
  .count { flex: none; display: grid; justify-items: end; line-height: 1.05; }
  .count b { font-size: 1.05rem; font-weight: 800; font-variant-numeric: tabular-nums; }
  .count small { font-size: 0.62rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); }
  .titles { list-style: none; margin: 0; padding: 0 0.75rem 0.55rem 4.1rem; max-height: 200px; overflow-y: auto; font-size: 0.8rem; }
  .titles li { padding: 0.2rem 0; border-top: 1px solid var(--line); color: color-mix(in srgb, var(--text) 85%, transparent); }
</style>
