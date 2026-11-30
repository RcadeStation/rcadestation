<script>
  // Add a ROM source: a folder mounted into the container, or an SMB share.
  import { api } from "../../lib/api.js";
  import Icon from "../../components/Icon.svelte";
  let { onadded } = $props();
  let kind = $state("smb");
  let f = $state({ smb_host: "", smb_share: "", path: "", smb_user: "", smb_pass: "", smb_domain: "", name: "" });
  let busy = $state(false);
  let err = $state("");
  let preview = $state(null);

  const body = () => ({ kind, ...f, path: f.path.trim() });

  async function test() {
    err = ""; busy = true; preview = null;
    try { preview = await api.post("/api/admin/sources/test", body()); } catch (e) { err = e.message; } finally { busy = false; }
  }
  async function add() {
    err = ""; busy = true;
    try { const s = await api.post("/api/admin/sources", body()); onadded?.(s); } catch (e) { err = e.message; } finally { busy = false; }
  }
</script>

<div class="stack">
  <div class="seg">
    <button class:on={kind === "smb"} onclick={() => (kind = "smb")}><Icon name="server" /> Network share (SMB)</button>
    <button class:on={kind === "local"} onclick={() => (kind = "local")}><Icon name="folder" /> Folder on this server</button>
  </div>

  {#if kind === "smb"}
    <div class="g2">
      <label class="field"><span>Server (name or IP)</span><input class="input" bind:value={f.smb_host} placeholder="192.168.1.10" /></label>
      <label class="field"><span>Share</span><input class="input" bind:value={f.smb_share} placeholder="Games" /></label>
      <label class="field"><span>Folder inside the share (optional)</span><input class="input" bind:value={f.path} placeholder="roms" /></label>
      <label class="field"><span>Domain (optional)</span><input class="input" bind:value={f.smb_domain} /></label>
      <label class="field"><span>Username</span><input class="input" bind:value={f.smb_user} autocomplete="off" /></label>
      <label class="field"><span>Password</span><input class="input" type="password" bind:value={f.smb_pass} autocomplete="new-password" /></label>
    </div>
    <p class="muted small">The password is stored on this server so it can read your games. Use a read-only account if you can.</p>
  {:else}
    <label class="field"><span>Folder path inside the container</span><input class="input" bind:value={f.path} placeholder="/roms" /></label>
    <p class="muted small">Mount your games into the container (the default compose file maps a host folder to <code>/roms</code>).</p>
  {/if}

  {#if err}<div class="err">{err}</div>{/if}
  {#if preview}
    <div class="ok">Connected: {preview.dirs.length} folders found{preview.dirs.length ? ` (${preview.dirs.slice(0, 6).join(", ")}${preview.dirs.length > 6 ? ", …" : ""})` : ""}.</div>
  {/if}
  <div class="row">
    <button class="btn" onclick={test} disabled={busy}>Test connection</button>
    <button class="btn primary" onclick={add} disabled={busy}><Icon name="plus" /> Add source</button>
  </div>
</div>

<style>
  .seg { display: inline-flex; gap: 4px; padding: 4px; border-radius: 14px; background: var(--surface); border: 1px solid var(--line); justify-self: start; flex-wrap: wrap; }
  .seg button { display: flex; gap: 0.5rem; align-items: center; border: 0; background: none; padding: 0.6rem 1rem; border-radius: 10px; cursor: pointer; color: var(--muted); font-weight: 500; }
  .seg button.on { background: var(--grad-soft); color: var(--text); }
  .g2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; }
  .small { font-size: 0.85rem; margin: 0; }
  .err { color: var(--danger); }
  .ok { color: var(--ok); }
  code { background: var(--surface-2); padding: 0.1em 0.4em; border-radius: 5px; }
</style>
