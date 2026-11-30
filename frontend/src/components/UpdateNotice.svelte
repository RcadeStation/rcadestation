<script>
  // "Update available" for admins: a card in the corner with the release
  // notes, Install update and Later. Also the full-screen "Updating…" view.
  import { onMount } from "svelte";
  import { app, navigate } from "../lib/state.svelte.js";
  import { upd, loadUpdate, later, installUpdate, notesHtml } from "../lib/updates.svelte.js";
  import Icon from "./Icon.svelte";

  let expanded = $state(false);
  onMount(() => {
    if (!app.user?.is_admin) return;
    const t = setTimeout(loadUpdate, 4000);
    const iv = setInterval(loadUpdate, 3 * 3600 * 1000);
    return () => { clearTimeout(t); clearInterval(iv); };
  });
  let show = $derived(!!app.user?.is_admin && app.playing === null && upd.status?.available && !upd.status?.dismissed && !upd.installing);
</script>

{#if show || upd.manual || upd.error}
  <div class="upd" role="dialog" aria-label="Update available">
    <div class="head">
      <span class="badge"><Icon name="refresh" size={16} /></span>
      <div>
        <b>Update available</b>
        <div class="muted small">RcadeStation {upd.status?.latest?.version} · you have {upd.status?.current}</div>
      </div>
    </div>
    {#if upd.status?.latest?.notes}
      <div class="notes" class:expanded>{@html notesHtml(upd.status.latest.notes)}</div>
      <button class="more" onclick={() => (expanded = !expanded)}>{expanded ? "Show less" : "Show all changes"}</button>
    {/if}
    {#if upd.manual}
      <div class="manual">
        This server doesn't have the updater helper. Update from the server with:
        <code>docker compose pull &amp;&amp; docker compose up -d</code>
        (On ZimaOS or CasaOS, update the app from its App Store page.)
      </div>
    {/if}
    {#if upd.error}<div class="err">{upd.error}</div>{/if}
    <div class="btns">
      <button class="btn" onclick={() => { later(); upd.manual = false; upd.error = ""; }}>Later</button>
      {#if !upd.manual}<button class="btn primary" onclick={installUpdate}><Icon name="check" size={16} /> Install update</button>{/if}
      {#if upd.manual}<button class="btn" onclick={() => { upd.manual = false; navigate("/settings/site"); }}>Settings</button>{/if}
    </div>
  </div>
{/if}

{#if upd.installing}
  <div class="installing" role="alertdialog" aria-live="polite" aria-label="Updating RcadeStation">
    <div class="box">
      <div class="spinner"></div>
      <h2>Updating RcadeStation</h2>
      <p>{upd.phase}</p>
      <p class="muted small">Everyone's games pause for a minute while it restarts. This page reloads by itself when it's done.</p>
    </div>
  </div>
{/if}

<style>
  .upd { position: fixed; right: 1.2rem; bottom: 1.2rem; z-index: 400; width: min(380px, calc(100vw - 2.4rem)); display: grid; gap: 0.7rem;
    padding: 1rem 1.1rem; border-radius: 18px; background: var(--surface-solid, var(--bg)); border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--line));
    box-shadow: 0 24px 60px -20px rgba(0,0,0,.7); animation: rise 0.3s ease-out; }
  @keyframes rise { from { opacity: 0; transform: translateY(14px); } }
  .head { display: flex; gap: 0.7rem; align-items: center; }
  .badge { width: 34px; height: 34px; border-radius: 50%; display: grid; place-items: center; background: var(--grad-soft); color: var(--accent-2); flex: none; }
  .notes { max-height: 7.5rem; overflow: hidden; font-size: 0.85rem; line-height: 1.45; color: var(--muted);
    mask-image: linear-gradient(#000 70%, transparent); }
  .notes.expanded { max-height: 45vh; overflow-y: auto; mask-image: none; }
  .notes :global(h4) { margin: 0.4rem 0 0.2rem; font-size: 0.85rem; color: var(--text); }
  .notes :global(p) { margin: 0.2rem 0; }
  .notes :global(ul) { margin: 0.2rem 0; padding-left: 1.1rem; }
  .notes :global(code) { font-size: 0.8em; }
  .notes :global(pre) { margin: 0; font-size: 0.78rem; white-space: pre-wrap; }
  .more { all: unset; cursor: pointer; font-size: 0.8rem; font-weight: 600; color: var(--sky); justify-self: start; }
  .manual { font-size: 0.85rem; line-height: 1.5; }
  .manual code { display: block; margin: 0.4rem 0; padding: 0.45rem 0.6rem; border-radius: 8px; background: var(--surface); user-select: all; }
  .err { font-size: 0.85rem; color: var(--warn, #f5a524); }
  .btns { display: flex; justify-content: flex-end; gap: 0.5rem; }
  .installing { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; background: color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter: blur(8px); }
  .installing .box { text-align: center; display: grid; gap: 0.5rem; justify-items: center; max-width: 26rem; padding: 2rem; }
  .installing h2 { margin: 0.6rem 0 0; }
  .installing p { margin: 0; }
</style>
