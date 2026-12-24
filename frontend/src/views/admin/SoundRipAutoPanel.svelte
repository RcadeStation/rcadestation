<script>
  // Overnight rips: Sound Test's library fills itself while nobody needs the server.
  // See backend/app/soundrip_auto.py.
  import { onMount } from "svelte";
  import { api, fmtAgo } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";
  import { artId } from "../../lib/japanese.js";

  // line icons for the genre groups, drawn like the system icons (one colour, 24 x 24)
  const GENRE_ICON = {
    "Platform": "M3 20h5v-5h5v-5h5V5h3",
    "Action": "M14 4h6v6l-9 9-3-3 9-9 M6 15l3 3 M4 20l3-3",
    "Shooters": "M12 4a8 8 0 1 0 0.01 0 M12 2v5 M12 17v5 M2 12h5 M17 12h5",
    "RPG & Adventure": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M12 8v8 M9 11h6",
    "Sports & Racing": "M5 21V4 M5 4h13l-2 4 2 4H5 M9 4v8 M13 4v8",
    "Strategy & Simulation": "M5 21h14 M7 21v-9h10v9 M7 12V6h2v2h2V6h2v2h2V6h2v6",
    "Puzzle & Board": "M5 5h14v14H5z M9 9h.01 M15 9h.01 M12 12h.01 M9 15h.01 M15 15h.01",
    "Other": "M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z",
  };

  let d = $state(null);
  let timer;
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

  async function load() {
    clearTimeout(timer);
    try { d = await api.get("/api/soundtest/auto"); } catch (e) { toast(e.message, "error"); }
    loadNext();
    timer = setTimeout(load, 30000);
  }
  let next = $state(null);
  async function loadNext() {
    try { next = (await api.get("/api/soundtest/auto/next")).next; } catch {}
  }
  onMount(() => { load(); return () => clearTimeout(timer); });

  async function save(body) {
    // (shown at once; the server's answer follows)
    d.config = { ...d.config, ...body };
    // (one save at a time, in click order)
    chain = chain.then(async () => {
      try { const r = await api.put("/api/soundtest/auto", { ...body, tz }); d = { ...r, config: { ...r.config, ...pending() } }; next = null; loadNext(); }
      catch (e) { toast(e.message, "error"); load(); }
    });
    return chain;
  }
  let chain = Promise.resolve();
  async function forget() {
    try { d = await api.post("/api/soundtest/auto/forget"); loadNext(); toast("Games that failed before will be tried again"); } catch (e) { toast(e.message, "error"); }
  }
  // quick clicks: each sends the whole list as it stands, so an answer to an earlier click
  // doesn't undo a later one on screen
  let latest = {};
  const pending = () => latest;
  function toggle(list, item) {
    const s = new Set(d.config[list]);
    s.has(item) ? s.delete(item) : s.add(item);
    latest = { ...latest, [list]: [...s] };
    save({ [list]: [...s] });
  }
  const hourLabel = (h) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const sysName = (id) => d.systems.find((s) => s.id === id)?.name || id;
  const WHY = {
    "off": "Off",
    "outside the hours": "Waiting for the hours below",
    "tonight's rips are done": "Tonight's rips are done",
    "a rip is running": "Ripping…",
    "a boot test is running": "Waiting for the boot test to finish",
    "people are playing": "Waiting: people are playing",
    "nothing left to rip": "Nothing left to rip with these choices",
    "queued a rip": "Ripping…",
  };
</script>

<div class="stack">
  <p class="muted">While nobody needs the server, it rips soundtracks for games that don't have one yet, one at a time, so Sound Test fills itself. Each game is tried once; a curator names the songs afterwards as usual.</p>

  {#if d}
    <div class="card inner stack">
      <div class="row">
        <label class="toggle"><input type="checkbox" checked={d.config.enabled} onchange={(e) => save({ enabled: e.currentTarget.checked })} /><span></span></label>
        <span>Rip up to</span>
        <select class="input" style="width:auto" aria-label="Rips a night" value={d.config.per_night} disabled={!d.config.enabled} onchange={(e) => save({ per_night: Number(e.currentTarget.value) })}>
          {#each [1, 2, 3, 5, 8, 10, 15, 20, 30, 50] as n}<option value={n}>{n} {n === 1 ? "game" : "games"}</option>{/each}
        </select>
        <span>a night, between</span>
        <select class="input" style="width:auto" aria-label="From" value={d.config.start} disabled={!d.config.enabled} onchange={(e) => save({ start: Number(e.currentTarget.value) })}>
          {#each Array(24) as _, h}<option value={h}>{hourLabel(h)}</option>{/each}
        </select>
        <span>and</span>
        <select class="input" style="width:auto" aria-label="Until" value={d.config.end} disabled={!d.config.enabled} onchange={(e) => save({ end: Number(e.currentTarget.value) })}>
          {#each Array(24) as _, h}<option value={h}>{hourLabel(h)}</option>{/each}
        </select>
        <span class="muted small">({d.config.tz.replace(/_/g, " ")})</span>
      </div>
      <div class="row">
        <span>Only when</span>
        <select class="input" style="width:auto" aria-label="People playing" value={d.config.max_playing} disabled={!d.config.enabled} onchange={(e) => save({ max_playing: Number(e.currentTarget.value) })}>
          {#each [0, 1, 2, 3, 5, 10] as n}<option value={n}>{n === 0 ? "nobody is" : `${n} or fewer people are`}</option>{/each}
        </select>
        <span>playing</span>
      </div>
      <label class="row"><input type="checkbox" checked={d.config.quiet_anytime} disabled={!d.config.enabled} onchange={(e) => save({ quiet_anytime: e.currentTarget.checked })} />
        <span>Also outside those hours, whenever it's that quiet</span></label>
      <label class="row"><input type="checkbox" checked={d.config.popular_first} disabled={!d.config.enabled} onchange={(e) => save({ popular_first: e.currentTarget.checked })} />
        <span>Well-known games first <span class="muted small">(most rated on IGDB, most played here)</span></span></label>
      <div class="row small">
        <span class="chip">{WHY[d.why?.why] || (d.config.enabled ? "Starting…" : "Off")}</span>
        <span class="muted">{d.state.tonight} ripped tonight · {d.state.playing} playing now · {d.tried} games tried so far</span>
      </div>
    </div>

    <div class="card inner stack">
      <div class="row"><b>Systems</b><span class="muted small">{d.config.systems.length ? `${d.config.systems.length} chosen` : "none chosen: all of them"}</span></div>
      <div class="tiles">
        {#each d.systems as s}
          <button class="tile" class:on={d.config.systems.includes(s.id)} aria-pressed={d.config.systems.includes(s.id)} onclick={() => toggle("systems", s.id)}
            title={`${s.name}: ${s.with_music} of ${s.games} games have a soundtrack`}>
            <span class="ic sys" style:--icon={`url(/sys-icons/${artId(s.id)}.png)`}></span>
            <span class="nm">{s.name}</span><span class="n">{s.with_music}/{s.games}</span></button>
        {/each}
      </div>
      <div class="row"><b>Genres</b><span class="muted small">{d.config.genres.length ? `${d.config.genres.length} chosen` : "none chosen: all of them"}</span></div>
      <div class="tiles">
        {#each d.genres as g}
          <button class="tile" class:on={d.config.genres.includes(g.name)} aria-pressed={d.config.genres.includes(g.name)} onclick={() => toggle("genres", g.name)} title={g.name}>
            <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d={GENRE_ICON[g.name] || GENRE_ICON.Other} /></svg>
            <span class="nm">{g.name}</span><span class="n">{g.games}</span></button>
        {/each}
      </div>
      {#if d.config.genres.length}<p class="muted small">Games with no genre on record are left out while genres are chosen.</p>{/if}
    </div>

    <div class="card inner stack">
      <div class="row"><b>Up next</b></div>
      {#if !next}<p class="muted small">Looking…</p>
      {:else if next.length}
        <ol class="list">{#each next as g}<li>{g.title} <span class="muted small">{sysName(g.system_id)}</span></li>{/each}</ol>
      {:else}<p class="muted small">Nothing left to rip with these choices.</p>{/if}
      {#if d.recent.length}
        <div class="row"><b>Recent</b><span class="grow"></span>
          {#if d.recent.some((e) => e.result === "failed")}<button class="btn small" onclick={forget}><Icon name="restart" /> Try the failed ones again</button>{/if}</div>
        <ul class="list">
          {#each d.recent as e}
            <li><span class="chip {e.result === 'ok' ? 'ok' : e.result === 'failed' ? 'bad' : ''}">{e.result === "ok" ? "Ripped" : e.result === "failed" ? "Failed" : e.result === "interrupted" ? "Will retry" : "Ripping"}</span>
              {e.title} <span class="muted small">{sysName(e.system_id)} · {fmtAgo(e.at)}{e.note ? ` · ${e.note}` : ""}</span></li>
          {/each}
        </ul>
      {/if}
    </div>
  {/if}
</div>

<style>
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; }
  /* a pane of glass: dull and see-through until pressed, then lit from inside with a sheen across it */
  .tile {
    all: unset; box-sizing: border-box; cursor: pointer; position: relative; overflow: hidden;
    height: 46px; display: flex; align-items: center; gap: 10px; padding: 0 12px;
    border-radius: 12px; color: var(--muted);
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.05), rgba(255, 255, 255, 0.015));
    border: 1px solid rgba(255, 255, 255, 0.08);
    backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
    transition: color 0.15s, background 0.2s, border-color 0.2s, box-shadow 0.25s, transform 0.08s;
  }
  .tile::before {        /* the reflection: a soft diagonal band, there only when lit */
    content: ""; position: absolute; inset: -40% -10%; pointer-events: none; opacity: 0;
    background: linear-gradient(115deg, transparent 35%, rgba(255, 255, 255, 0.22) 45%, rgba(255, 255, 255, 0.05) 52%, transparent 60%);
    transform: translateX(-30%); transition: opacity 0.3s, transform 0.6s ease-out;
  }
  .tile:hover { border-color: rgba(255, 255, 255, 0.18); color: var(--text); }
  .tile:active { transform: scale(0.98); }
  .tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .tile.on {
    color: var(--text);
    background: linear-gradient(180deg, color-mix(in srgb, var(--accent) 30%, transparent), color-mix(in srgb, var(--accent) 12%, transparent));
    border-color: color-mix(in srgb, var(--accent) 70%, white 10%);
    box-shadow: 0 0 14px color-mix(in srgb, var(--accent) 45%, transparent), inset 0 1px 0 rgba(255, 255, 255, 0.25),
      inset 0 0 12px color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .tile.on::before { opacity: 1; transform: translateX(0); }
  .ic { width: 22px; height: 22px; flex: none; opacity: 0.55; transition: opacity 0.2s; }
  .ic.sys { background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  svg.ic { fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  .tile.on .ic { opacity: 1; color: color-mix(in srgb, var(--accent) 60%, white); filter: drop-shadow(0 0 4px color-mix(in srgb, var(--accent) 70%, transparent)); }
  .nm { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tile .n { font-size: 0.8em; opacity: 0.7; flex: none; }
  .list { margin: 0; padding-left: 20px; display: grid; gap: 4px; }
  ul.list { list-style: none; padding-left: 0; }
</style>
