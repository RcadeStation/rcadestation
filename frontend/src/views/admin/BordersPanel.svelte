<script>
  // Handheld console borders: fetched on request from libretro, never shipped with
  // RcadeStation (the pictures carry the makers' logos). See backend/app/borders.py.
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  let d = $state(null);
  let timer;
  let open = $state(false);

  async function load() {
    clearTimeout(timer);
    const was = d?.job?.running;
    try { d = await api.get("/api/admin/borders"); } catch (e) { toast(e.message, "error"); return; }
    if (was && !d.job.running) {
      if (d.job.errors.length) toast(`${d.job.errors.length} border${d.job.errors.length > 1 ? "s" : ""} couldn't be downloaded`, "error");
      else toast("Console borders downloaded");
    }
    if (d.job.running) timer = setTimeout(load, 1500);
  }
  onMount(() => { load(); return () => clearTimeout(timer); });

  async function download(force = false) {
    try { d = await api.post(`/api/admin/borders/download${force ? "?force=true" : ""}`, {}); load(); }
    catch (e) { toast(e.message, "error"); }
  }
</script>

<div class="stack">
  <h3>Handheld console borders</h3>
  <p class="muted">Handheld games can play inside a picture of the console. The pictures show the console makers' logos, so they don't come with RcadeStation. This downloads them to your server from libretro's GitHub, the same pictures RetroArch uses. Players can turn the border off per system in the game's Display menu.</p>
  {#if d}
    <div class="card inner stack">
      <div class="row">
        {#if d.have === d.total}
          <span class="chip ok"><Icon name="check" size={14} /> All {d.total} borders installed</span>
        {:else if d.have}
          <span class="chip warn">{d.have} of {d.total} installed</span>
        {:else}
          <span class="chip">Not installed</span>
        {/if}
        <span class="grow"></span>
        {#if d.job.running}
          <span class="muted small">Downloading {d.job.done} / {d.job.total}…</span>
        {:else if d.have < d.total}
          <button class="btn primary" onclick={() => download()}>Download console borders</button>
        {:else}
          <button class="btn" onclick={() => download(true)}>Download again</button>
        {/if}
      </div>
      {#if d.job.errors.length && !d.job.running}
        <div class="small bad">{#each d.job.errors as e}<div>{e}</div>{/each}</div>
      {/if}
      <button class="linkish small" onclick={() => (open = !open)}>{open ? "Hide" : "Show"} the files</button>
      {#if open}
        <table class="small">
          <tbody>
            {#each d.files as f}
              <tr><td>{f.present ? "✓" : "–"}</td><td>{f.systems}</td><td class="muted">{f.from}</td></tr>
            {/each}
          </tbody>
        </table>
        <p class="muted small">Saved in <code>data/media/overlays/handheld/</code>. Pictures you put there yourself are kept. The DS border isn't on libretro's GitHub; add your own <code>dsi-border.webp</code> there if you have one.</p>
      {/if}
    </div>
  {/if}
</div>

<style>
  .bad { color: var(--bad, #ff4f6d); }
  .linkish { background: none; border: 0; padding: 0; color: var(--accent); cursor: pointer; text-align: left; justify-self: start; }
  table { border-collapse: collapse; }
  td { padding: 0.2rem 0.75rem 0.2rem 0; }
</style>
