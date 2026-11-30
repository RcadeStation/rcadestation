<script>
  import { api } from "../lib/api.js";
  import { app, toast } from "../lib/state.svelte.js";
  import { COLORS, CRITTERS, PAD_SYSTEMS } from "../lib/avatars.js";
  import Avatar from "./Avatar.svelte";

  let tab = $state("critters");
  let padColor = $state(7);

  let uploading = $state(false);
  async function upload(e) {
    const f = e.currentTarget.files[0];
    if (!f) return;
    uploading = true;
    try {
      const r = await api.put("/api/me/avatar/upload", f, { headers: { "Content-Type": f.type || "application/octet-stream" } });
      app.user.avatar = r.avatar;
      toast("Avatar updated");
    } catch (err) { toast(err.message, "error"); } finally { uploading = false; e.currentTarget.value = ""; }
  }

  async function pick(av) {
    try {
      await api.put("/api/me/avatar", { avatar: av });
      app.user.avatar = av;
      toast("Avatar updated");
    } catch (e) { toast(e.message, "error"); }
  }
</script>

<div class="picker">
  <div class="current">
    <Avatar avatar={app.user?.avatar} name={app.user?.username} size={84} ring />
    <div>
      <div class="name">{app.user?.username}</div>
      <div class="muted small">This is how you appear in lobbies and around the site.</div>
      <label class="btn small up">{uploading ? "Uploading…" : "Upload your own picture"}<input type="file" accept="image/*" hidden onchange={upload} /></label>
    </div>
  </div>

  <div class="tabs">
    <button class:on={tab === "critters"} onclick={() => (tab = "critters")}>Pixel critters <span>{CRITTERS.length}</span></button>
    <button class:on={tab === "pads"} onclick={() => (tab = "pads")}>Controllers <span>{PAD_SYSTEMS.length * COLORS.length}</span></button>
  </div>

  {#if tab === "pads"}
    <div class="colors">
      {#each COLORS as c, i}
        <button class="sw" class:on={padColor === i} style:background={c} aria-label={`Colour ${i + 1}`} onclick={() => (padColor = i)}></button>
      {/each}
    </div>
  {/if}

  <div class="grid">
    {#if tab === "critters"}
      {#each CRITTERS as av}
        <button class="cell" class:on={app.user?.avatar === av} onclick={() => pick(av)}><Avatar avatar={av} size={52} /></button>
      {/each}
    {:else}
      {#each PAD_SYSTEMS as sid}
        {@const av = `pad:${sid}:${padColor}`}
        <button class="cell" class:on={app.user?.avatar === av} onclick={() => pick(av)}><Avatar avatar={av} size={52} /></button>
      {/each}
    {/if}
  </div>
</div>

<style>
  .picker { display: grid; gap: 1rem; }
  .current { display: flex; gap: 1.2rem; align-items: center; }
  .name { font-size: 1.4rem; font-weight: 700; }
  .up { margin-top: 0.5rem; }
  .small { font-size: 0.85rem; }
  .tabs { display: flex; gap: 4px; padding: 4px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); justify-self: start; }
  .tabs button { border: 0; background: none; padding: 0.5rem 0.9rem; border-radius: 9px; cursor: pointer; color: var(--muted); font-weight: 600; }
  .tabs button span { opacity: 0.6; font-weight: 500; margin-left: 0.3rem; }
  .tabs button.on { background: var(--grad-soft); color: var(--text); }
  .colors { display: flex; gap: 0.4rem; flex-wrap: wrap; }
  .sw { width: 26px; height: 26px; border-radius: 50%; border: 2px solid transparent; cursor: pointer; }
  .sw.on { border-color: var(--text); box-shadow: 0 0 0 2px var(--bg); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(64px, 1fr)); gap: 0.5rem; max-height: 420px; overflow-y: auto; padding: 0.3rem; }
  .cell { display: grid; place-items: center; padding: 5px; border-radius: 14px; border: 1px solid transparent; background: var(--surface); cursor: pointer; }
  .cell:hover { border-color: var(--line); }
  .cell.on { border-color: var(--sky); background: var(--grad-soft); }
</style>
