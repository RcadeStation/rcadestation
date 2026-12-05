<script>
  import { onMount } from "svelte";
  import { api, media, fmtTime, fmtAgo, fmtBytes } from "../lib/api.js";
  import { app, toast } from "../lib/state.svelte.js";
  import { launch, toggleFav } from "../lib/actions.js";
  import { autoFocus } from "../lib/gamepad.js";
  import Icon from "./Icon.svelte";
  import ArtPicker from "./ArtPicker.svelte";
  let fixing = $state(false);

  let { id } = $props();
  let g = $state(null);
  let err = $state("");

  onMount(() => {
    load();
    const y = () => g && toggleFav(g);
    const start = () => g && play();
    window.addEventListener("rcade:y", y);
    window.addEventListener("rcade:start", start);
    return () => {
      window.removeEventListener("rcade:y", y);
      window.removeEventListener("rcade:start", start);
    };
  });

  let beat = $state(null);
  async function loadBeat() {
    try { beat = await api.get(`/api/games/${id}/beat`); } catch { beat = null; }
  }
  // hours, to the nearest half: 3.5 h -> "3½ h"
  function hours(sec) {
    if (!sec) return "—";
    const h = Math.max(0.5, Math.round(sec / 1800) / 2);
    if (h >= 20) return `${Math.round(h)} h`;
    return `${Math.floor(h) || ""}${h % 1 ? "½" : ""} h`;
  }

  let ach = $state(null);
  async function loadAch() {
    try { ach = await api.get(`/api/games/${id}/achievements`); } catch { ach = null; }
  }

  async function load() {
    try {
      g = await api.get(`/api/games/${id}`);
      loadAch();
      loadBeat();
      setTimeout(() => autoFocus(document.querySelector(".sheet")), 30);
    } catch (e) {
      err = e.message;
    }
  }

  let auto = $derived(g?.states?.find((s) => s.slot === 0));
  let manual = $derived(g?.states?.filter((s) => s.slot > 0) || []);

  function play() {
    if (auto && app.prefs.play.autoResume) launch(g.id, { slot: 0 });
    else launch(g.id, { fresh: true });
  }

  async function delState(slot) {
    g.states = await api.del(`/api/games/${g.id}/states/${slot}`);
    toast("Save state deleted");
  }

  function onKey(e) {
    if (e.key === "Escape") app.sheet = null;
  }
</script>

<svelte:window onkeydown={(e) => !fixing && onKey(e)} />

{#if fixing && g}
  <ArtPicker game={{ id: g.id, title: g.title, system_id: g.system_id }} onclose={() => (fixing = false)}
    ondone={(target, path) => { g[target] = path; window.dispatchEvent(new CustomEvent("rcade:art", { detail: { id: g.id, target, path } })); }} />
{/if}

<div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (app.sheet = null)}>
  <div class="sheet" data-nav-scope role="dialog" aria-modal="true" aria-label={g?.title || "Game"}>
    {#if g}
      <div class="hero" style:--snap={g.snap ? `url(${media(g.snap)})` : "none"}>
        <button class="btn icon close" onclick={() => (app.sheet = null)} aria-label="Close"><Icon name="close" /></button>
      </div>
      <div class="body">
        <div class="cover">
          {#if g.cover}<img src={media(g.cover)} alt="" />{:else}<div class="ph display">{g.system.short}</div>{/if}
        </div>
        <div class="info">
          <div class="sys display">{g.system.name}</div>
          <h1>{g.title}</h1>
          <div class="chips">
            {#if g.year}<span class="chip">{g.year}</span>{/if}
            {#if g.genre}<span class="chip">{g.genre}</span>{/if}
            {#if g.players}<span class="chip">{g.players} player{g.players === "1" ? "" : "s"}</span>{/if}
            {#if g.developer}<span class="chip">{g.developer}</span>{/if}
            {#if g.publisher && g.publisher !== g.developer}<span class="chip">{g.publisher}</span>{/if}
            {#if g.discs > 1}<span class="chip"><Icon name="disc" size={14} /> {g.discs} discs</span>{/if}
            {#if g.region}<span class="chip">{g.region}</span>{/if}
          </div>

          {#if g.description}<p class="desc">{g.description}</p>{/if}
          {#if g.bios_missing?.length}
            <div class="warn">Missing BIOS: {g.bios_missing.join(", ")}. Ask your admin to add it under Settings → BIOS.</div>
          {/if}
          {#if g.system.threads && !window.crossOriginIsolated}
            <div class="warn">This system needs HTTPS (secure connection) to run. Open the site through its https:// address.</div>
          {/if}

          <div class="actions">
            <button class="btn primary big" data-autofocus onclick={play}>
              <Icon name="play" /> {auto && app.prefs.play.autoResume ? "Resume" : "Play"}
            </button>
            {#if auto && app.prefs.play.autoResume}
              <button class="btn" onclick={() => launch(g.id, { fresh: true })}><Icon name="restart" /> Start fresh</button>
            {/if}
            {#if app.user?.is_admin}
              <button class="btn" onclick={() => (fixing = true)} title="Change this game's box art, screenshot or title screen"><Icon name="palette" /> {g.cover ? "Change art" : "Fix box art"}</button>
            {/if}
            <button class="btn" onclick={() => toggleFav(g)}>
              <span style:color={g.fav ? "#ffd34d" : ""}>★</span> {g.fav ? "Favorited" : "Favorite"}
            </button>
          </div>

          {#if beat}
            <div class="beat">
              {#if beat.status === "ok"}
                {#each [["main", "Main story"], ["extra", "Main + extra"], ["complete", "Completionist"]] as [k, name]}
                  {@const t = beat.tiles[k]}
                  {#if t}
                    <div class="bt" title={`${t.src === "ra" ? "RetroAchievements" : "IGDB"}: median of ${t.players?.toLocaleString() || "a few"} players${t.note ? ` (${t.note})` : ""}`}>
                      <span>{name}</span><b>{hours(t.sec)}</b>
                    </div>
                  {/if}
                {/each}
              {/if}
              <div class="bsrc">
                {#if beat.status === "ok"}
                  {@const srcs = ["ra", "igdb"].map((src) => Object.values(beat.tiles).filter((t) => t.src === src)).filter((l) => l.length)}
                  <span class="muted">From {#each srcs as l, i}{#if i}{" · "}{/if}<a href={l[0].url} target="_blank" rel="noopener">{l[0].src === "ra" ? "RetroAchievements" : "IGDB"}</a>{#if l[0].src === "ra"}{" "}({Math.max(...l.map((t) => t.players || 0)).toLocaleString()} players){/if}{/each}</span>
                {/if}
                <a class="btn small" href={beat.hltb_url} target="_blank" rel="noopener"><Icon name="clock" size={14} /> {beat.status === "ok" ? "View on HowLongToBeat" : "How long to beat?"} ↗</a>
              </div>
            </div>
          {/if}

          <div class="stats">
            <div><Icon name="clock" size={16} /> <b>{fmtTime(g.stats.seconds)}</b> played</div>
            <div>Last played <b>{fmtAgo(g.stats.last_played)}</b></div>
            <div class="muted">{fmtBytes(g.size)} · {g.file_name}</div>
          </div>
        </div>
      </div>

      {#if ach && ach.status !== "not_linked" && ach.status !== "no_console"}
        <div class="ach">
          <div class="section-title"><Icon name="trophy" /> RetroAchievements
            {#if ach.status === "ok"}<span class="count">{ach.earned} of {ach.total} unlocked · {ach.points_earned}/{ach.points_total} points</span>{/if}
          </div>
          {#if ach.status === "ok"}
            <div class="bar"><span style:width={`${ach.total ? (ach.earned / ach.total) * 100 : 0}%`}></span></div>
            <div class="badges">
              {#each ach.achievements as a (a.id)}
                <div class="badge" class:got={a.earned || a.earned_hardcore} tabindex="0" title={`${a.title} (${a.points} pts)
${a.description}`}>
                  <img src={a.earned || a.earned_hardcore ? a.badge : a.badge_locked} alt="" loading="lazy" />
                  <div class="tip"><b>{a.title}</b><span>{a.description}</span><em>{a.points} points{a.earned_hardcore ? " · hardcore" : ""}</em></div>
                </div>
              {/each}
            </div>
          {:else if ach.status === "no_achievements"}
            <div class="muted">RetroAchievements knows this game, but it has no achievements yet.</div>
          {:else if ach.status === "no_match"}
            <div class="muted">This exact ROM isn't one RetroAchievements supports (it checks the file's hash). A different dump of the game may be.</div>
          {:else if ach.status === "unsupported"}
            <div class="muted">Achievement lookup for {g.system.name} disc images isn't available yet.</div>
          {:else if ach.status === "error"}
            <div class="muted">{ach.error}</div>
          {/if}
        </div>
      {/if}

      {#if manual.length || auto}
        <div class="states">
          <div class="section-title">Save states</div>
          <div class="state-row">
            {#each [...(auto ? [auto] : []), ...manual] as s (s.slot)}
              {@const stale = !!s.core && !!g.system?.core && s.core !== g.system.core}
              <div class="state">
                <button class="shot" class:stale disabled={stale} onclick={() => launch(g.id, { slot: s.slot })} aria-label={`Load ${s.slot ? "slot " + s.slot : "auto save"}`}
                  title={stale ? "Made with an earlier emulator for this system: it can't be loaded. In-game saves carry over." : undefined}>
                  <img src={`/api/games/${g.id}/states/${s.slot}/shot?t=${s.created_at}`} alt="" onerror={(e) => (e.currentTarget.style.opacity = 0)} />
                  <span class="lbl">{s.slot ? `Slot ${s.slot}` : "Auto save"}</span>
                </button>
                <div class="srow">
                  <span class="muted">{stale ? "Earlier emulator" : fmtAgo(s.created_at)}</span>
                  <button class="btn small icon" onclick={() => delState(s.slot)} aria-label="Delete state"><Icon name="trash" size={15} /></button>
                </div>
              </div>
            {/each}
          </div>
        </div>
      {/if}
    {:else if err}
      <div class="empty">{err}</div>
    {:else}
      <div class="empty"><div class="spinner" style="margin:auto"></div></div>
    {/if}
  </div>
</div>

<style>
  .overlay {
    position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 2rem;
    background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(8px); animation: fade 0.2s ease;
  }
  @keyframes fade { from { opacity: 0; } }
  .sheet {
    width: min(980px, 100%); max-height: calc(100vh - 4rem); overflow-y: auto; border-radius: 24px;
    background: var(--surface-solid); border: 1px solid var(--line); box-shadow: 0 40px 120px -20px rgba(0,0,0,.8);
    animation: rise 0.28s cubic-bezier(.2,.8,.3,1);
  }
  @keyframes rise { from { transform: translateY(24px) scale(0.98); opacity: 0; } }
  .hero {
    height: 220px; position: relative; background: var(--grad-soft);
    background-image: linear-gradient(180deg, transparent 30%, var(--surface-solid)), var(--snap);
    background-size: cover; background-position: center;
  }
  .close { position: absolute; top: 1rem; right: 1rem; background: rgba(0,0,0,.4); }
  .body { display: grid; grid-template-columns: 220px 1fr; gap: 2rem; padding: 0 2rem 1.5rem; margin-top: -120px; position: relative; }
  .cover img, .cover .ph {
    width: 100%; border-radius: 14px; box-shadow: 0 25px 60px -15px rgba(0,0,0,.85); background: var(--bg-2);
  }
  .cover .ph { aspect-ratio: 3/4; display: grid; place-items: center; color: var(--accent-2); }
  .info { padding-top: 120px; min-width: 0; }
  .sys { color: var(--accent-2); font-size: 0.75rem; font-weight: 700; }
  h1 { margin: 0.3rem 0 0.8rem; font-size: clamp(1.5rem, 3vw, 2.2rem); line-height: 1.1; }
  .chips { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .desc { margin: 1rem 0 0; line-height: 1.55; color: color-mix(in srgb, var(--text) 82%, transparent); font-size: 0.93rem; max-height: 7.8em; overflow-y: auto; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.7rem; margin: 1.5rem 0; }
  .big { font-size: 1.1rem; padding: 0.85em 2em; }
  .stats { display: flex; flex-wrap: wrap; gap: 1.5rem; color: var(--muted); font-size: 0.9rem; align-items: center; }
  .stats div { display: flex; gap: 0.4rem; align-items: center; }
  .stats b { color: var(--text); }
  .beat { display: flex; flex-wrap: wrap; align-items: stretch; gap: 0.6rem; margin: -0.4rem 0 1.3rem; }
  .bt { display: flex; flex-direction: column; gap: 0.1rem; padding: 0.5rem 0.9rem; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--line); min-width: 7.5rem; }
  .bt span { font-size: 0.75rem; color: var(--muted); }
  .bt b { font-size: 1.15rem; }
  .bsrc { display: flex; flex-direction: column; justify-content: center; gap: 0.35rem; font-size: 0.78rem; margin-left: 0.3rem; }
  .bsrc a.btn { text-decoration: none; }
  .warn { margin-top: 1rem; padding: 0.7rem 1rem; border-radius: 12px; background: color-mix(in srgb, var(--warn) 12%, transparent); color: var(--warn); font-size: 0.9rem; }
  .states { padding: 0 2rem 2rem; }
  .shot.stale { opacity: 0.45; filter: grayscale(1); cursor: not-allowed; }
  .ach { padding: 0 2rem 1.5rem; }
  .bar { height: 6px; border-radius: 6px; background: var(--surface-2); overflow: hidden; margin-bottom: 1rem; }
  .bar span { display: block; height: 100%; background: var(--grad); }
  .badges { display: grid; grid-template-columns: repeat(auto-fill, minmax(56px, 1fr)); gap: 0.5rem; }
  .badge { position: relative; aspect-ratio: 1; border-radius: 10px; overflow: visible; outline: none; }
  .badge img { width: 100%; height: 100%; border-radius: 10px; opacity: 0.55; }
  .badge.got img { opacity: 1; box-shadow: 0 0 0 2px #f5c84c; }
  .tip { display: none; position: absolute; z-index: 5; bottom: calc(100% + 8px); left: 50%; transform: translateX(-50%); width: 240px;
    padding: 0.7rem 0.8rem; border-radius: 10px; background: var(--bg-2); border: 1px solid var(--line); box-shadow: 0 12px 30px rgba(0,0,0,.6); font-size: 0.82rem; }
  .tip b, .tip span, .tip em { display: block; } .tip em { color: var(--sky); font-style: normal; margin-top: 0.3rem; }
  .badge:hover .tip, .badge:focus .tip { display: block; }
  .badge:focus { box-shadow: 0 0 0 3px var(--sky); border-radius: 10px; }
  .state-row { display: flex; gap: 1rem; overflow-x: auto; padding: 0.3rem; }
  .state { width: 200px; flex: none; }
  .shot { all: unset; cursor: pointer; display: block; position: relative; aspect-ratio: 4/3; width: 100%; border-radius: 10px; overflow: hidden; background: var(--bg-2); border: 1px solid var(--line); }
  .shot img { width: 100%; height: 100%; object-fit: cover; }
  .shot:focus-visible, :global(.pad-mode) .shot:focus { outline: 3px solid var(--sky); }
  .lbl { position: absolute; left: 0.5rem; bottom: 0.5rem; font-size: 0.78rem; font-weight: 600; background: rgba(0,0,0,.6); padding: 0.15rem 0.5rem; border-radius: 6px; }
  .srow { display: flex; justify-content: space-between; align-items: center; margin-top: 0.4rem; font-size: 0.8rem; }
  @media (max-width: 700px) {
    .overlay { padding: 0; }
    .sheet { max-height: 100vh; border-radius: 0; }
    .body { grid-template-columns: 1fr; margin-top: -80px; }
    .cover { width: 140px; }
    .info { padding-top: 0; }
  }
</style>
