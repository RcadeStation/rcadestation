<script>
  import { app } from "../lib/state.svelte.js";
  import { media } from "../lib/api.js";
  import { artId } from "../lib/japanese.js";
  import { marquee } from "../lib/marquee.js";
  let { game, showSystem = false, wide = false } = $props();
  let loaded = $state(false);
  let failed = $state(false);
  let fill = $state(false);
  // The box takes the system's typical cover shape (SNES landscape, GB square,
  // NES portrait). Covers within 8% of it fill the box edge to edge; odd ones
  // out are shown whole inside it.
  const TOLERANCE = 0.08;
  let ar = $derived(app.systems.find((s) => s.id === game.system_id)?.cover_ar || 0.75);
  function onload(e) {
    const im = e.currentTarget;
    if (im.naturalHeight) fill = Math.abs(im.naturalWidth / im.naturalHeight / ar - 1) <= TOLERANCE;
    loaded = true;
  }
  const short = (id) => app.systems.find((s) => s.id === id)?.short || id;
  const sysName = (id) => app.systems.find((s) => s.id === id)?.name || id;
</script>

<button class="card-g" class:wide style:--ar={ar} data-game-id={game.id} onclick={() => (app.sheet = game.id)} title={game.title}>
  <div class="art">
    {#if game.cover && !failed}
      <img src={media(wide && game.snap ? game.snap : game.cover)} alt="" loading="lazy" decoding="async"
        class:loaded class:fill onload={onload} onerror={() => (failed = true)} />
    {:else}
      <div class="ph">
        <span class="ph-sys display">{short(game.system_id)}</span>
        <span class="ph-title">{game.title}</span>
      </div>
    {/if}
    {#if game.fav}<span class="fav" aria-label="Favorite">★</span>{/if}
  </div>
  {#if app.prefs.ui.showTitles || wide}
    <div class="meta">
      <div class="t" use:marquee>{game.title}</div>
      {#if showSystem}
        <div class="s sys">
          {#if game.system_id === "arcade"}<span class="sysico" style:--icon="url(/sys-icons/arcade.png)"></span>
          {:else}<img class="sysimg" src={`/systems/thumb/${artId(game.system_id)}.webp`} alt="" loading="lazy" />{/if}
          <span use:marquee>{sysName(game.system_id)}{game.year ? ` · ${game.year}` : ""}</span>
        </div>
      {/if}
    </div>
  {/if}
</button>

<style>
  .card-g {
    all: unset; cursor: pointer; display: flex; flex-direction: column; gap: 0.55rem; border-radius: 14px;
    transition: transform 0.18s cubic-bezier(.2,.8,.3,1.2);
    width: 100%;
  }
  .art {
    position: relative; aspect-ratio: var(--ar, 0.75); border-radius: 12px; overflow: hidden;
    background: linear-gradient(160deg, var(--surface-2), var(--surface));
    border: 1px solid var(--line);
    display: grid; place-items: center;
    transition: box-shadow 0.2s, border-color 0.2s;
  }
  .wide .art { aspect-ratio: 4 / 3; }
  img { width: 100%; height: 100%; object-fit: contain; opacity: 0; transition: opacity 0.3s; padding: 6px; }
  img.fill, .wide img { object-fit: cover; padding: 0; }
  img.loaded { opacity: 1; }
  .card-g:hover, .card-g:focus-visible, :global(.pad-mode) .card-g:focus { transform: translateY(-4px) scale(1.035); }
  .card-g:hover .art { border-color: color-mix(in srgb, var(--accent) 60%, transparent); box-shadow: 0 14px 40px -14px var(--accent-2); }
  .card-g:focus-visible, :global(.pad-mode) .card-g:focus { outline: none !important; box-shadow: none !important; }
  .card-g:focus-visible .art, :global(.pad-mode) .card-g:focus .art {
    border-color: var(--sky); box-shadow: 0 0 0 3px var(--sky), 0 18px 50px -12px var(--accent-2);
  }
  .ph { padding: 1rem; text-align: center; display: grid; gap: 0.6rem; }
  .ph-sys { font-size: 0.7rem; color: var(--accent-2); font-weight: 700; }
  .ph-title { font-weight: 600; font-size: 0.95rem; line-height: 1.25; }
  .fav { position: absolute; top: 8px; right: 8px; color: #ffd34d; font-size: 1rem; text-shadow: 0 1px 6px #000; }
  .meta { padding: 0 0.2rem; min-width: 0; }
  .t { font-size: 0.88rem; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .s { font-size: 0.75rem; color: var(--muted); margin-top: 2px; }
  .sys { display: flex; align-items: center; gap: 0.35rem; min-width: 0; }
  .sys span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sysimg { width: 34px; height: 16px; object-fit: contain; flex: none; filter: drop-shadow(0 1px 2px rgba(0,0,0,.5)); }
  .sysico { width: 18px; height: 16px; flex: none; background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
</style>
