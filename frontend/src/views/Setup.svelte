<script>
  import { onMount } from "svelte";
  import { api } from "../lib/api.js";
  import { app, navigate, refreshStatus, loadSystems } from "../lib/state.svelte.js";
  import Icon from "../components/Icon.svelte";
  import Logo from "../components/Logo.svelte";
  import SourceForm from "./admin/SourceForm.svelte";
  import FolderMapper from "./admin/FolderMapper.svelte";
  import BiosPanel from "./admin/BiosPanel.svelte";
  import ScanPanel from "./admin/ScanPanel.svelte";

  const STEPS = ["Account", "Library", "Folders", "BIOS", "Scan"];
  let step = $state(app.status?.needs_admin ? 0 : 1);
  let username = $state("");
  let password = $state("");
  let password2 = $state("");
  let err = $state("");
  let sources = $state([]);
  let active = $state(null);
  let systems = $state([]);
  let folders = $state([]);
  let scanned = $state(false);

  onMount(async () => {
    if (!app.status?.needs_admin) await loadAdmin();
  });

  async function loadAdmin() {
    [sources, systems, folders] = await Promise.all([
      api.get("/api/admin/sources"), api.get("/api/admin/systems"), api.get("/api/admin/folders"),
    ]);
    if (sources.length && !active) active = sources[0];
  }

  async function createAdmin(e) {
    e.preventDefault();
    err = "";
    if (password !== password2) return (err = "Passwords don't match");
    try {
      await api.post("/api/setup/admin", { username, password });
      await refreshStatus();
      await loadAdmin();
      step = 1;
    } catch (e) { err = e.message; }
  }

  async function finish() {
    await api.put("/api/admin/settings", { setup_complete: true });
    await refreshStatus();
    await loadSystems();
    navigate("/", { replace: true });
  }

  async function removeSource(s) {
    await api.del(`/api/admin/sources/${s.id}`);
    await loadAdmin();
    if (active?.id === s.id) active = sources[0] || null;
  }
</script>

<div class="wiz">
  <header>
    <Logo height={90} />
    <div class="muted sub">First-time setup</div>
  </header>

  <ol class="steps">
    {#each STEPS as s, i}
      <li class:done={i < step} class:on={i === step}><span>{i < step ? "✓" : i + 1}</span>{s}</li>
    {/each}
  </ol>

  <div class="card body">
    {#if step === 0}
      <form class="stack" onsubmit={createAdmin}>
        <h2>Create the admin account</h2>
        <p class="muted">This account manages the library and other users. You can invite more players later.</p>
        <label class="field"><span>Username</span><input class="input" bind:value={username} required autocomplete="username" /></label>
        <label class="field"><span>Password</span><input class="input" type="password" bind:value={password} required autocomplete="new-password" /></label>
        <label class="field"><span>Confirm password</span><input class="input" type="password" bind:value={password2} required autocomplete="new-password" /></label>
        {#if err}<div class="err">{err}</div>{/if}
        <div class="row"><span class="grow"></span><button class="btn primary">Continue</button></div>
      </form>
    {:else if step === 1}
      <div class="stack">
        <h2>Where are your games?</h2>
        <p class="muted">Add a network share or a folder. Keep your existing folder names: you'll tell RcadeStation which system each folder holds in the next step.</p>
        {#if sources.length}
          <div class="list">
            {#each sources as s}
              <div class="src">
                <Icon name={s.kind === "smb" ? "server" : "folder"} />
                <div class="grow"><b>{s.name}</b>{#if s.path}<span class="muted"> / {s.path}</span>{/if}</div>
                <button class="btn small danger" onclick={() => removeSource(s)}>Remove</button>
              </div>
            {/each}
          </div>
          <details><summary class="muted">Add another source</summary><div style="margin-top:1rem"><SourceForm onadded={async (s) => { await loadAdmin(); active = s; }} /></div></details>
        {:else}
          <SourceForm onadded={async (s) => { await loadAdmin(); active = s; step = 2; }} />
        {/if}
        <div class="row"><span class="grow"></span><button class="btn primary" data-autofocus disabled={!sources.length} onclick={() => (step = 2)}>Next</button></div>
      </div>
    {:else if step === 2}
      <div class="stack">
        <h2>Match folders to systems</h2>
        <p class="muted">We guessed from the folder names. Fix anything that's wrong, untick folders you don't want, or open a folder to look inside it.</p>
        {#if sources.length > 1}
          <div class="row">{#each sources as s}<button class="btn small" class:primary={active?.id === s.id} onclick={() => (active = s)}>{s.name}</button>{/each}</div>
        {/if}
        {#key active?.id}
          {#if active}<FolderMapper source={active} {systems} onsaved={async (f) => { folders = f; systems = await api.get("/api/admin/systems"); step = 3; }} />{/if}
        {/key}
        <div class="row"><button class="btn" onclick={() => (step = 1)}>Back</button></div>
      </div>
    {:else if step === 3}
      <div class="stack">
        <h2>BIOS files</h2>
        <BiosPanel {systems} {sources} />
        <div class="row"><button class="btn" onclick={() => (step = 2)}>Back</button><span class="grow"></span><button class="btn primary" data-autofocus onclick={() => (step = 4)}>Next</button></div>
      </div>
    {:else}
      <div class="stack">
        <h2>Build your library</h2>
        <p class="muted">{folders.length} folders mapped. Scanning reads file names only, then fetches box art and details from the open libretro databases.</p>
        <ScanPanel autostart ondone={() => (scanned = true)} />
        <div class="row">
          <button class="btn" onclick={() => (step = 3)}>Back</button><span class="grow"></span>
          <button class="btn primary" data-autofocus onclick={finish}><Icon name="play" /> {scanned ? "Start playing" : "Finish (scan continues)"}</button>
        </div>
      </div>
    {/if}
  </div>
</div>

<style>
  .wiz { max-width: 980px; margin: 0 auto; padding: 2.5rem 1.2rem 5rem; }
  header { display: flex; align-items: center; gap: 1.1rem; margin-bottom: 2rem; }
  header { justify-content: space-between; align-items: flex-end; }
  .sub { padding-bottom: 0.4rem; }
  h2 { margin: 0; }
  .steps { display: flex; gap: 0.5rem; list-style: none; padding: 0; margin: 0 0 1.4rem; flex-wrap: wrap; }
  .steps li { display: flex; align-items: center; gap: 0.5rem; padding: 0.45rem 0.9rem 0.45rem 0.45rem; border-radius: 999px; background: var(--surface); color: var(--muted); font-size: 0.9rem; }
  .steps li span { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; background: var(--surface-2); font-size: 0.78rem; font-weight: 700; }
  .steps li.on { color: var(--text); background: var(--grad-soft); }
  .steps li.on span { background: var(--grad); color: #fff; }
  .steps li.done span { background: var(--ok); color: #000; }
  .body { padding: 2rem; }
  .err { color: var(--danger); }
  .list { display: grid; gap: 0.5rem; }
  .src { display: flex; gap: 0.8rem; align-items: center; padding: 0.7rem 1rem; border-radius: 12px; background: var(--surface); }
  summary { cursor: pointer; }
</style>
