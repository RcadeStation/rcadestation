<script>
  // How complete a system's library is against every official release for its
  // home region (North America, or Japan for Japan-only systems), with the
  // list of what's missing.
  import { api } from "../lib/api.js";
  import { app } from "../lib/state.svelte.js";
  import Icon from "./Icon.svelte";
  import { rank } from "../lib/ranks.js";

  // Contributors (and curators/admins) can add a missing game by uploading
  // their own dump; the server accepts only a verified, unmodified dump of that
  // exact title. Everyone sees the buttons; others get a note about the rank.
  let canUpload = $derived(!!app.user?.is_admin || ["contributor", "curator"].includes(app.user?.rank));
  let R = $derived({ c: rank("contributor").name, cu: rank("curator").name.toLowerCase(), a: rank("admin").name.toLowerCase() });
  let disc = $derived(!!app.systems.find((s) => s.id === systemId)?.disc);
  let up = $state({});            // title -> { state: "busy" | "done" | "error", msg }
  let picker;
  let picking = null;
  function pick(title) {
    if (!canUpload) { up[title] = { state: "error", msg: `You need the ${R.c} rank to upload. Ask an ${R.a} or ${R.cu} to give it to you.` }; return; }
    picking = title;
    picker.value = "";
    picker.click();
  }
  async function send(file) {
    const title = picking;
    if (!file || !title) return;
    up[title] = { state: "busy", msg: `Checking ${file.name}…` };
    try {
      const r = await fetch(`/api/systems/${systemId}/upload?title=${encodeURIComponent(title)}&filename=${encodeURIComponent(file.name)}`,
        { method: "POST", body: file, credentials: "same-origin", headers: { "content-type": "application/octet-stream" } });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || `Upload failed (${r.status})`);
      up[title] = { state: "done", msg: `Added as ${j.file_name}. Thank you!` };
      if (c) c = { ...c, owned: c.owned + 1, percent: Math.round((1000 * (c.owned + 1)) / c.total) / 10 };
      window.dispatchEvent(new CustomEvent("rcade:library-changed", { detail: { systemId } }));
    } catch (e) {
      up[title] = { state: "error", msg: e.message };
    }
  }

  let { systemId } = $props();
  let c = $state(null);
  let open = $state(false);
  let missing = $state(null);
  let filter = $state("");

  $effect(() => {
    const id = systemId;
    c = null; missing = null; open = false;
    api.get(`/api/systems/${id}/completeness`).then((r) => { if (id === systemId) c = r; }).catch(() => {});
  });

  async function showMissing() {
    open = true;
    if (!missing) missing = (await api.get(`/api/systems/${systemId}/completeness?missing=true`)).missing;
  }
  // render the dialog at the end of <body>, above everything on the page
  function portal(node) {
    document.body.appendChild(node);
    return { destroy() { node.remove(); } };
  }
  let shown = $derived((missing || []).filter((t) => !filter.trim() || t.toLowerCase().includes(filter.trim().toLowerCase())));
</script>

{#if c}
  <div class="lp" title={`${c.owned} of ${c.total} official ${c.region_name} releases`}>
    <div class="lp-top">
      <span class="pct">{Math.floor(c.percent)}%</span>
      <span class="lbl">complete · {c.owned.toLocaleString()} of {c.total.toLocaleString()} {c.region_name} releases</span>
      {#if c.owned < c.total}<button class="more" onclick={showMissing}>See missing ({(c.total - c.owned).toLocaleString()})</button>{/if}
    </div>
    <div class="bar"><span style:width={`${c.percent}%`}></span></div>
  </div>
{/if}

{#if open}
  <div class="scrim" use:portal role="presentation" onclick={(e) => { if (e.target === e.currentTarget) open = false; }}>
    <div class="dlg" role="dialog" aria-modal="true" aria-label="Missing games" data-nav-scope>
      <header>
        <div>
          <h2>Missing games</h2>
          <div class="muted small">Official {c.region_name} releases not in your library</div>
        </div>
        <button class="btn round" onclick={() => (open = false)} aria-label="Close" data-autofocus><Icon name="close" /></button>
      </header>
      {#if disc}
        <div class="note">Disc games can't be uploaded here yet: only cartridge systems.</div>
      {:else if canUpload}
        <div class="note ok"><Icon name="check" size={16} /> <span>You're a {R.c}: own one of these? Upload your dump of it. Only an unmodified dump that matches No-Intro's records is accepted.</span></div>
      {:else}
        <div class="note"><Icon name="info" size={16} /> <span>Uploading missing ROMs needs the <b>{R.c}</b> rank. Ask an {R.a} or {R.cu} to assign it to you.</span></div>
      {/if}
      <input class="input" placeholder="Filter…" bind:value={filter} />
      <input type="file" bind:this={picker} hidden onchange={(e) => send(e.currentTarget.files?.[0])} />
      {#if missing === null}
        <div class="spinner" style="margin:2rem auto"></div>
      {:else}
        <ul>
          {#each shown as t}
            <li class:done={up[t]?.state === "done"}>
              <div class="row1">
                <span class="t">{t}</span>
                {#if !disc && up[t]?.state !== "done"}
                  <button class="up" class:locked={!canUpload} disabled={up[t]?.state === "busy"} onclick={() => pick(t)}
                    title={canUpload ? `Upload your dump of ${t}` : `Needs the ${R.c} rank`}>
                    {up[t]?.state === "busy" ? "Uploading…" : "Upload missing ROM"}
                  </button>
                {/if}
              </div>
              {#if up[t]?.msg}<div class="msg" class:err={up[t].state === "error"}>{up[t].msg}</div>{/if}
            </li>
          {/each}
        </ul>
        <div class="muted small foot">{shown.length.toLocaleString()} titles · matched by name, so a few may be in your library under another name</div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .lp { display: grid; gap: 0.45rem; margin: 0.8rem 0 0.2rem; max-width: 560px; }
  .lp-top { display: flex; align-items: baseline; gap: 0.6rem; flex-wrap: wrap; }
  .pct { font-size: 1.35rem; font-weight: 800; }
  .lbl { color: var(--muted); font-size: 0.9rem; }
  .more { all: unset; cursor: pointer; font-size: 0.88rem; font-weight: 600; color: var(--sky); margin-left: auto; }
  .more:hover, .more:focus-visible { text-decoration: underline; }
  .bar { height: 8px; border-radius: 999px; background: color-mix(in srgb, var(--text) 10%, transparent); overflow: hidden; }
  .bar span { display: block; height: 100%; border-radius: inherit; background: var(--grad, var(--accent)); }

  .scrim { position: fixed; inset: 0; z-index: 300; display: grid; place-items: center; padding: 2rem; background: color-mix(in srgb, var(--bg) 70%, transparent); backdrop-filter: blur(6px); }
  .dlg { width: min(640px, 100%); max-height: min(80vh, 900px); display: flex; flex-direction: column; gap: 0.8rem; padding: 1.3rem;
    border-radius: 22px; background: var(--surface-solid, var(--bg)); border: 1px solid var(--line); box-shadow: 0 30px 80px -20px rgba(0,0,0,.7); }
  header { display: flex; justify-content: space-between; gap: 1rem; align-items: flex-start; }
  h2 { margin: 0 0 0.2rem; font-size: 1.3rem; }
  .btn.round { width: 40px; height: 40px; padding: 0; display: grid; place-items: center; border-radius: 50%; flex: none; }
  ul { list-style: none; margin: 0; padding: 0; overflow-y: auto; }
  li { padding: 0.4rem 0; font-size: 0.92rem; border-bottom: 1px solid var(--line); }
  li.done .t { color: var(--ok); }
  .row1 { display: flex; align-items: center; gap: 0.8rem; }
  .row1 .t { flex: 1; min-width: 0; }
  .up { all: unset; cursor: pointer; flex: none; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px;
    border: 1px solid color-mix(in srgb, var(--accent) 50%, transparent); color: var(--text); }
  .up:hover, .up:focus-visible { background: var(--grad-soft); }
  .up.locked { opacity: 0.55; border-color: var(--line); }
  .up:disabled { opacity: 0.6; cursor: progress; }
  .msg { font-size: 0.8rem; color: var(--ok); padding-top: 0.25rem; }
  .msg.err { color: var(--warn, #f5a524); }
  .note :global(svg) { flex: none; }
  .note { display: flex; gap: 0.5rem; align-items: center; font-size: 0.85rem; padding: 0.6rem 0.8rem; border-radius: 12px;
    background: color-mix(in srgb, var(--text) 6%, transparent); color: var(--muted); }
  .note.ok { color: var(--text); }
  .foot { padding-top: 0.2rem; }
</style>
