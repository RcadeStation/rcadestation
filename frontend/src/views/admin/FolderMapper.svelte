<script>
  // Browse a source and say which folder holds which system. Names are
  // auto-suggested, never required: any folder can be any system.
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import Icon from "../../components/Icon.svelte";

  let { source, systems, onsaved } = $props();
  let path = $state("");
  let listing = $state(null);
  let rows = $state([]);
  let busy = $state(false);
  let err = $state("");

  onMount(() => browse(source.kind === "local" ? "" : ""));

  async function browse(p) {
    err = ""; busy = true;
    try {
      listing = await api.get(`/api/admin/sources/${source.id}/browse?path=${encodeURIComponent(p)}`);
      path = listing.path;
      rows = listing.dirs.map((d) => ({
        ...d,
        system_id: d.mapped || d.suggested || "",
        include: !!(d.mapped || d.suggested),
      }));
    } catch (e) { err = e.message; } finally { busy = false; }
  }

  let available = $derived(systems.filter((s) => s.available));
  let selected = $derived(rows.filter((r) => r.include && r.system_id));

  async function save() {
    busy = true;
    try {
      // keep mappings outside this folder; replace the ones in it
      const existing = (await api.get("/api/admin/folders")).filter((f) => f.source_id === source.id && !rows.some((r) => r.path === f.path));
      const folders = [
        ...existing.map((f) => ({ source_id: f.source_id, path: f.path, system_id: f.system_id })),
        ...selected.map((r) => ({ source_id: source.id, path: r.path, system_id: r.system_id })),
      ];
      const res = await api.post("/api/admin/folders", { folders, replace_source: source.id });
      onsaved?.(res);
    } catch (e) { err = e.message; } finally { busy = false; }
  }

  function setAll(v) { for (const r of rows) if (r.system_id) r.include = v; }
</script>

<div class="stack">
  <div class="crumbs">
    <Icon name="server" size={16} />
    <span class="muted">{source.name}</span>
    {#if path}<span>/ {path}</span>{/if}
    {#if listing?.parent !== null && listing?.parent !== undefined}
      <button class="btn small" onclick={() => browse(listing.parent)}>Up a level</button>
    {/if}
    <span class="grow"></span>
    <button class="btn small" onclick={() => setAll(true)}>Select all matched</button>
    <button class="btn small" onclick={() => setAll(false)}>Clear</button>
  </div>
  {#if err}<div class="err">{err}</div>{/if}

  {#if listing}
    {#if !rows.length}
      <div class="empty">No sub-folders here. {listing.files} files.</div>
    {/if}
    <div class="table">
      {#each rows as r (r.path)}
        <div class="tr" class:dim={!r.include}>
          <label class="toggle"><input type="checkbox" bind:checked={r.include} disabled={!r.system_id} /><span></span></label>
          <button class="fname" onclick={() => browse(r.path)} title="Open folder"><Icon name="folder" size={16} /> {r.name}</button>
          <select class="input" bind:value={r.system_id} onchange={() => (r.include = !!r.system_id)}>
            <option value="">— not a game folder —</option>
            {#each available as s}<option value={s.id}>{s.name}</option>{/each}
          </select>
        </div>
      {/each}
    </div>
    <div class="row">
      <span class="muted">{selected.length} folders selected</span>
      <span class="grow"></span>
      <button class="btn primary" onclick={save} disabled={busy}><Icon name="check" /> Save folders</button>
    </div>
  {:else if busy}
    <div class="spinner"></div>
  {/if}
</div>

<style>
  .crumbs { display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap; }
  .table { display: grid; gap: 4px; max-height: 55vh; overflow-y: auto; padding-right: 4px; }
  .tr { display: grid; grid-template-columns: auto 1fr minmax(200px, 300px); gap: 1rem; align-items: center; padding: 0.4rem 0.6rem; border-radius: 10px; background: var(--surface); }
  .tr.dim { opacity: 0.55; }
  .fname { all: unset; cursor: pointer; display: flex; gap: 0.5rem; align-items: center; font-weight: 500; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .fname:hover { color: var(--sky); }
  .tr .input { padding: 0.5em 0.8em; }
  .err { color: var(--danger); }
</style>
