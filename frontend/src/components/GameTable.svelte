<script>
  // Details view: one game per line, with its stats to the right. Column
  // headers sort (click again for the other direction).
  import { onMount } from "svelte";
  import { app } from "../lib/state.svelte.js";
  import { media, fmtTime, fmtAgo } from "../lib/api.js";
  import { launch, toggleFav, focusedGameId } from "../lib/actions.js";
  import Icon from "./Icon.svelte";
  // showSystem: lists that mix systems (search, favorites) name it on narrow screens
  let { games, sort = "az", onsort, showSystem = false } = $props();
  const sysName = (id) => app.systems.find((s) => s.id === id)?.short || "";
  const meta = (g) => [showSystem && sysName(g.system_id), g.year, g.genre].filter(Boolean).join(" · ");

  onMount(() => {
    const byId = (id) => games.find((g) => g.id === id);
    const y = () => { if (app.sheet !== null) return; const g = byId(focusedGameId()); if (g) toggleFav(g); };
    const start = () => { if (app.sheet !== null) return; const id = focusedGameId(); if (id) launch(id, { slot: 0 }); };
    window.addEventListener("rcade:y", y);
    window.addEventListener("rcade:start", start);
    return () => { window.removeEventListener("rcade:y", y); window.removeEventListener("rcade:start", start); };
  });

  const COLS = [
    { id: "az", label: "Title", cls: "title" },
    { id: "year", label: "Year", cls: "c-year" },
    { id: null, label: "Genre", cls: "c-genre" },
    { id: null, label: "Players", cls: "c-pl" },
    { id: "size", label: "Size", cls: "c-size" },
    { id: "popular", label: "Played by", cls: "c-by", title: "How many people on this site have played it" },
    { id: "most", label: "Your time", cls: "c-time" },
    { id: "recent", label: "Last played", cls: "c-last" },
  ];
  function fmtSize(b) {
    if (!b) return "–";
    if (b < 1 << 20) return `${Math.max(1, Math.round(b / 1024))} KB`;
    if (b < 1 << 30) return `${(b / (1 << 20)).toFixed(b < 10 << 20 ? 1 : 0)} MB`;
    return `${(b / (1 << 30)).toFixed(2)} GB`;
  }
  const players = (p) => (!p ? "–" : /^\d+$/.test(p) ? (p === "1" ? "1P" : `1–${p}P`) : p);
  let failed = $state({});
</script>

<div class="table" role="table" aria-label="Games">
  <div class="tr th" role="row">
    <span class="c-art"></span>
    {#each COLS as c}
      {#if c.id}
        <button class="hd {c.cls}" class:on={sort === c.id || sort === `${c.id}-rev`} title={c.title || `Sort by ${c.label.toLowerCase()}`}
          onclick={() => onsort?.(sort === c.id ? `${c.id}-rev` : c.id)}>
          {c.label}{#if sort === c.id}<span class="arr">▾</span>{:else if sort === `${c.id}-rev`}<span class="arr">▴</span>{/if}
        </button>
      {:else}
        <span class="hd {c.cls}" title={c.title}>{c.label}</span>
      {/if}
    {/each}
    <span class="c-go"></span>
  </div>
  {#each games as g (g.id)}
    <div class="tr" role="row">
      <button class="hit" data-game-id={g.id} onclick={() => (app.sheet = g.id)} aria-label={`${g.title}: details`}></button>
      <span class="c-art">{#if g.cover && !failed[g.id]}<img src={media(g.cover)} alt="" loading="lazy" decoding="async" onerror={() => (failed[g.id] = true)} />{/if}</span>
      <span class="title"><b>{g.title}</b>{#if g.fav} <span class="fav">★</span>{/if}{#if g.region} <span class="reg">{g.region}</span>{/if}<span class="meta">{meta(g)}</span></span>
      <span class="c-year">{g.year || "–"}</span>
      <span class="c-genre">{g.genre || "–"}</span>
      <span class="c-pl">{players(g.players)}</span>
      <span class="c-size">{fmtSize(g.size)}</span>
      <span class="c-by">{g.played_by ? `${g.played_by} ${g.played_by === 1 ? "person" : "people"}` : "–"}</span>
      <span class="c-time">{g.seconds ? fmtTime(g.seconds) : "–"}</span>
      <span class="c-last">{g.last_played ? fmtAgo(g.last_played) : "Never"}</span>
      <span class="c-go"><button class="play" tabindex="-1" onclick={() => launch(g.id, { slot: 0 })} title={`Play ${g.title}`} aria-label={`Play ${g.title}`}><Icon name="play" size={16} /></button></span>
    </div>
  {/each}
</div>

<style>
  .table { container-type: inline-size; display: grid; }
  .tr { --cols: 40px minmax(10rem, 1fr) 3.2rem 7.5rem 3.6rem 4.4rem 5.4rem 4.8rem 6rem 36px;
    position: relative; display: grid; grid-template-columns: var(--cols); gap: 0.7rem; align-items: center;
    padding: 0.35rem 0.6rem; border-bottom: 1px solid var(--line); font-size: 0.88rem; }
  .tr:not(.th):hover { background: var(--surface); }
  .th { position: sticky; top: var(--top-h, 78px); z-index: 2; background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(10px);
    font-size: 0.7rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); padding-block: 0.6rem; }
  .hd { all: unset; cursor: default; white-space: nowrap; }
  button.hd { cursor: pointer; }
  button.hd:hover, button.hd:focus-visible, .hd.on { color: var(--text); }
  .arr { margin-left: 0.25rem; }
  /* the whole row opens the game's details; the play button sits above it */
  .hit { all: unset; position: absolute; inset: 0; cursor: pointer; border-radius: 10px; }
  .hit:focus-visible, :global(.pad-mode) .hit:focus { box-shadow: inset 0 0 0 2px var(--sky); background: color-mix(in srgb, var(--sky) 8%, transparent); }
  .tr > span { pointer-events: none; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .th > span, .th > button { pointer-events: auto; }
  .c-art { width: 44px; height: 44px; display: grid; place-items: center; }
  .c-art img { max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 4px; }
  .title b { font-weight: 600; }
  .fav { color: #f5c542; }
  .reg { font-size: 0.72rem; color: var(--muted); }
  .c-year, .c-size, .c-pl, .c-by, .c-time, .c-last { color: var(--muted); font-variant-numeric: tabular-nums; }
  .c-genre { color: var(--muted); }
  .c-go { pointer-events: auto !important; position: relative; z-index: 1; }
  .play { all: unset; cursor: pointer; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; color: var(--text);
    background: var(--surface-2); opacity: 0; transition: opacity 0.15s, background 0.15s; }
  .tr:hover .play, .tr:focus-within .play { opacity: 1; }
  .play:hover { background: var(--accent); color: #fff; }
  /* narrower screens drop the least important columns */
  @container (max-width: 880px) { .tr { --cols: 40px minmax(9rem, 1fr) 3.2rem 7rem 3.6rem 4.8rem 6rem 36px; } .c-size, .c-by { display: none; } }
  @container (max-width: 640px) { .tr { --cols: 36px minmax(8rem, 1fr) 3.2rem 6rem 36px; } .c-genre, .c-pl, .c-time { display: none; } }
  /* phones: a list. Small box, title over system · year · genre, Play always showing */
  .meta { display: none; }
  @container (max-width: 520px) {
    .tr { --cols: 48px minmax(0, 1fr) 40px; padding: 0.45rem 0.3rem; gap: 0.75rem; }
    .th, .c-year, .c-last { display: none; }
    .c-art { width: 48px; height: 56px; }
    .title { white-space: normal !important; line-height: 1.25; }
    .title b { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    .meta { display: block; margin-top: 0.15rem; font-size: 0.78rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .play { opacity: 1; width: 38px; height: 38px; }
  }
</style>
