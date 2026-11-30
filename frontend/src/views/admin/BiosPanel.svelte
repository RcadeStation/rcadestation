<script>
  // BIOS files come only from the admin's own dumps: import from a folder in a
  // source, or upload. Nothing is ever downloaded.
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  let { systems = [], sources = [] } = $props();
  let status = $state({});
  let srcId = $state(null);
  let path = $state("");
  let busy = $state(false);
  let picker = $state(null);

  onMount(async () => {
    status = await api.get("/api/admin/bios");
    if (sources.length) srcId = sources[0].id;
  });

  let enabledIds = $derived(new Set(systems.filter((s) => s.enabled || s.games).map((s) => s.id)));
  let rows = $derived(systems.filter((s) => status[s.id] && (enabledIds.has(s.id) || !enabledIds.size)));

  async function browse(p) {
    picker = await api.get(`/api/admin/sources/${srcId}/browse?whole=true&path=${encodeURIComponent(p)}`);
    path = picker.path;
  }
  async function doImport() {
    busy = true;
    try {
      const r = await api.post("/api/admin/bios/import", { source_id: Number(srcId), path });
      status = r.status;
      toast(r.imported.length ? `Imported ${r.imported.length} BIOS files` : "No new BIOS files found there");
    } catch (e) { toast(e.message, "error"); } finally { busy = false; }
  }
  async function upload(e) {
    const fd = new FormData();
    for (const f of e.currentTarget.files) fd.append("files", f);
    const r = await api.post("/api/admin/bios/upload", fd);
    status = r.status;
    toast(`Saved ${r.saved.length}${r.rejected.length ? `, skipped ${r.rejected.length} unrecognised` : ""}`);
    e.currentTarget.value = "";
  }
</script>

<div class="stack">
  <p class="muted">Some systems need BIOS files dumped from your own hardware. Point at the folder where you keep them and RcadeStation copies the ones it recognises.</p>

  {#if sources.length}
    <div class="card inner stack">
      <div class="row">
        <select class="input" style="max-width:260px" bind:value={srcId}>
          {#each sources as s}<option value={s.id}>{s.name}</option>{/each}
        </select>
        <input class="input grow" bind:value={path} placeholder="Folder with BIOS files (from the top of the share), e.g. emu/bios" />
        <button class="btn" onclick={() => browse(path)}><Icon name="folder" /> Browse</button>
        <button class="btn primary" onclick={doImport} disabled={busy}>Import</button>
      </div>
      {#if picker}
        <div class="picker">
          {#if picker.parent !== null}<button class="btn small" onclick={() => browse(picker.parent)}>..</button>{/if}
          {#each picker.dirs as d}<button class="btn small" onclick={() => browse(d.path)}><Icon name="folder" size={14} /> {d.name}</button>{/each}
        </div>
      {/if}
    </div>
  {/if}
  <label class="btn" style="justify-self:start">
    <Icon name="up" /> Upload BIOS files
    <input type="file" multiple hidden onchange={upload} />
  </label>

  <div class="list">
    {#each rows as s}
      <div class="sys">
        <div class="name">{s.name}</div>
        <div class="files">
          {#each status[s.id] as b}
            <span class="chip {b.present ? 'ok' : b.required ? 'bad' : ''}" title={b.note}>
              {b.present ? "✓" : b.required ? "✗" : "○"} {b.name}{b.required ? "" : " (optional)"}
            </span>
          {/each}
        </div>
      </div>
    {/each}
  </div>
</div>

<style>
  .inner { padding: 1rem; }
  .picker { display: flex; flex-wrap: wrap; gap: 0.4rem; max-height: 180px; overflow-y: auto; }
  .list { display: grid; gap: 0.5rem; }
  .sys { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; align-items: center; padding: 0.6rem 0.8rem; border-radius: 10px; background: var(--surface); }
  .name { font-weight: 600; }
  .files { display: flex; gap: 0.4rem; flex-wrap: wrap; }
</style>
