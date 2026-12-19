<script>
  // Choose a game's box art (or screenshot / title screen) from libretro's
  // artwork sets, or upload your own image. Admins only.
  import { onMount } from "svelte";
  import { api, media } from "../lib/api.js";
  import { app, toast } from "../lib/state.svelte.js";
  import { autoFocus } from "../lib/gamepad.js";

  let { game, onclose, ondone } = $props(); // game: {id, title, system_id, cover}
  let target = $state("cover");
  let q = $state(game.title);
  let system = $state(game.system_id);
  let results = $state(null);
  let busy = $state(false);
  let t;

  onMount(() => { search(); setTimeout(() => autoFocus(document.querySelector(".artpick")), 50); });

  function search() {
    clearTimeout(t);
    t = setTimeout(async () => {
      results = null;
      const r = await api.get(`/api/games/${game.id}/art/search?q=${encodeURIComponent(q)}&system=${system}&target=${target}`);
      results = r.results;
    }, 250);
  }

  async function pick(r) {
    busy = true;
    try {
      const res = await api.post(`/api/games/${game.id}/art`, { repo: r.repo, kind: r.kind, name: r.name, target });
      toast("Artwork updated");
      ondone?.(target, res.path);
      if (target === "cover") onclose?.();
    } catch (e) { toast(e.message, "error"); } finally { busy = false; }
  }

  async function upload(e) {
    const f = e.currentTarget.files[0];
    if (!f) return;
    busy = true;
    try {
      const res = await api.post(`/api/games/${game.id}/art/upload?target=${target}`, f, { headers: { "Content-Type": f.type || "application/octet-stream" } });
      toast("Artwork updated");
      ondone?.(target, res.path);
      onclose?.();
    } catch (err) { toast(err.message, "error"); } finally { busy = false; }
  }
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose?.()} />

<div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && onclose?.()}>
  <div class="artpick card" data-nav-scope role="dialog" aria-label="Fix artwork">
    <div class="head">
      <div>
        <h2>Fix artwork</h2>
        <div class="muted small">{game.title}</div>
      </div>
      <button class="btn small icon" onclick={() => onclose?.()} aria-label="Close">✕</button>
    </div>

    <div class="tabs">
      {#each [["cover", "Box art"], ["snap", "Screenshot"], ["title_img", "Title screen"]] as [id, label]}
        <button class:on={target === id} onclick={() => { target = id; search(); }}>{label}</button>
      {/each}
    </div>

    <div class="row">
      <input class="input grow" bind:value={q} oninput={search} placeholder="Search by name…" data-autofocus />
      <select class="input sys" bind:value={system} onchange={search} aria-label="Artwork set">
        {#each app.systems as s}<option value={s.id}>{s.name}</option>{/each}
      </select>
      <label class="btn">Upload image<input type="file" accept="image/*" hidden onchange={upload} /></label>
    </div>
    <p class="muted small hint">Results come from the libretro artwork sets. Pick another system's set if the game was also released there.</p>

    <div class="grid" class:busy>
      {#if results === null}
        <div class="spinner" style="margin:2rem auto; grid-column: 1/-1"></div>
      {:else}
        {#each results as r (r.name)}
          <button class="opt" onclick={() => pick(r)} title={r.name}>
            <span class="img"><img src={r.preview} alt="" loading="lazy" onerror={(e) => (e.currentTarget.parentElement.parentElement.style.display = "none")} /></span>
            <span class="nm">{r.name}</span>
          </button>
        {:else}
          <div class="muted empty">Nothing found. Try fewer words, another system's set, or upload an image.</div>
        {/each}
      {/if}
    </div>
  </div>
</div>

<style>
  .overlay { position: fixed; inset: 0; z-index: 150; display: grid; place-items: center; padding: 1.5rem; background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(6px); }
  .artpick { width: min(900px, 100%); max-height: 90vh; display: flex; flex-direction: column; gap: 0.8rem; background: var(--surface-solid); }
  .head { display: flex; justify-content: space-between; align-items: flex-start; }
  h2 { margin: 0; }
  .small { font-size: 0.85rem; }
  .hint { margin: -0.3rem 0 0; }
  .tabs { display: flex; gap: 4px; padding: 4px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); align-self: flex-start; }
  .tabs button { border: 0; background: none; padding: 0.45rem 0.9rem; border-radius: 9px; cursor: pointer; color: var(--muted); font-weight: 600; }
  .tabs button.on { background: var(--grad-soft); color: var(--text); }
  .row { display: flex; gap: 0.5rem; flex-wrap: wrap; }
  .sys { width: auto; max-width: 260px; }
  .grid { flex: 1; overflow-y: auto; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 0.7rem; padding: 0.2rem; min-height: 200px; }
  .grid.busy { opacity: 0.5; pointer-events: none; }
  .opt { all: unset; cursor: pointer; display: grid; gap: 0.35rem; padding: 6px; border-radius: 12px; border: 1px solid transparent; align-content: start; }
  .opt:hover, .opt:focus-visible, :global(.pad-mode) .opt:focus { border-color: var(--sky); background: var(--grad-soft); outline: none; }
  .img { aspect-ratio: 3/4; display: grid; place-items: center; background: var(--surface-2); border-radius: 8px; overflow: hidden; }
  .img img { max-width: 100%; max-height: 100%; object-fit: contain; }
  .nm { font-size: 0.72rem; color: var(--muted); line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .empty { grid-column: 1/-1; padding: 2rem; text-align: center; }
  .grid { overscroll-behavior: contain; }

  /* phones: the whole screen, and the results as a scrolling list with a small picture */
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    .overlay { padding: 0; place-items: stretch; }
    .artpick { width: 100%; max-height: none; height: 100dvh; border-radius: 0; border: 0; gap: 0.6rem;
      padding: max(0.9rem, env(safe-area-inset-top)) max(0.9rem, env(safe-area-inset-right)) 0 max(0.9rem, env(safe-area-inset-left)); }
    .tabs { align-self: stretch; overflow-x: auto; }
    .tabs button { flex: 1; white-space: nowrap; padding: 0.45rem 0.6rem; }
    .sys { flex: 1; min-width: 0; max-width: none; }
    .hint { display: none; }
    .grid { grid-template-columns: minmax(0, 1fr); gap: 2px; min-height: 0; padding: 0 0 max(0.9rem, env(safe-area-inset-bottom)); align-content: start; }
    .opt { grid-template-columns: 56px minmax(0, 1fr); align-items: center; gap: 0.75rem; padding: 6px 8px; border-radius: 10px; }
    .img { width: 56px; height: 56px; aspect-ratio: auto; border-radius: 6px; }
    .nm { font-size: 0.88rem; color: var(--text); }
  }
  @media (max-width: 600px) { .row .grow { flex: 1 1 100%; } }
  /* landscape phones: one row of inputs, results in two columns */
  @media (max-height: 500px) and (pointer: coarse), (max-height: 500px) and (max-width: 860px) {
    .head .muted { display: none; }
    .row { flex-wrap: nowrap; }
    .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
