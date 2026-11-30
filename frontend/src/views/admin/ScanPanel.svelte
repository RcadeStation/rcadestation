<script>
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { loadSystems, toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  let { autostart = false, ondone } = $props();
  let st = $state(null);
  let timer;

  onMount(() => {
    poll();
    if (autostart) start();
    return () => clearTimeout(timer);
  });

  async function poll() {
    clearTimeout(timer);
    const prev = st?.running;
    st = await api.get("/api/admin/scan");
    if (st.running) timer = setTimeout(poll, 1000);
    else if (prev) { await loadSystems(); ondone?.(st); }
  }
  async function start() {
    try { st = await api.post("/api/admin/scan", { scrape: true }); poll(); }
    catch (e) { toast(e.message, "error"); poll(); }
  }
  async function rescrape() {
    await api.post("/api/admin/rescrape", {});
    toast("Refreshing artwork and metadata in the background");
  }
</script>

<div class="scan card">
  <div class="row">
    <div class="grow">
      {#if st?.running}
        <div class="phase display">{st.phase === "scraping" ? "Fetching art & info" : "Scanning folders"}</div>
        <div class="muted">{st.folder}</div>
      {:else if st?.finished_at}
        <div class="phase display">Library up to date</div>
        <div class="muted">{st.found.toLocaleString()} games · {st.added} new · {st.removed} removed{st.error ? ` · ${st.error}` : ""}</div>
      {:else}
        <div class="phase display">Ready to scan</div>
        <div class="muted">Finds games in your folders, then fetches box art and details.</div>
      {/if}
    </div>
    {#if st?.running}
      <div class="spinner"></div>
    {:else}
      <button class="btn" onclick={rescrape} title="Re-fetch artwork for every game"><Icon name="refresh" /> Refresh art</button>
      <button class="btn primary" onclick={start}><Icon name="refresh" /> Scan now</button>
    {/if}
  </div>
  {#if st?.running}<div class="bar"><span></span></div>{/if}
</div>

<style>
  .phase { font-weight: 700; font-size: 0.95rem; margin-bottom: 0.2rem; }
  .bar { height: 4px; border-radius: 4px; background: var(--surface-2); overflow: hidden; margin-top: 1rem; }
  .bar span { display: block; height: 100%; width: 40%; background: var(--grad); animation: slide 1.2s ease-in-out infinite; }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(250%); } }
</style>
