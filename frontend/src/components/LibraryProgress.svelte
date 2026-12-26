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
  let RP = $derived({ c: rank("contributor").plural.toLowerCase(), cu: rank("curator").plural.toLowerCase(), a: rank("admin").plural.toLowerCase() });
  const focusNow = (node) => { setTimeout(() => node.focus(), 0); };
  let gate = $state(null);        // title someone without the rank tried to upload: explains why they can't
  let picker;
  let picking = null;
  function pick(title) {
    if (!canUpload) { gate = title; return; }      // no file picker: a pop-up says which rank it takes
    picking = title;
    picker.value = "";
    picker.click();
  }
  // Files go up in pieces (proxies such as Cloudflare refuse bodies over
  // 100 MB, and a disc is up to 700 MB), then the server checks them.
  async function send(fileList) {
    const title = picking;
    const files = Array.from(fileList || []);
    if (!files.length || !title) return;
    const total = files.reduce((n, f) => n + f.size, 0);
    const fail = async (r) => { const j = await r.json().catch(() => ({})); throw new Error(j.detail || `Upload failed (${r.status})`); };
    let id = null;
    try {
      up[title] = { state: "busy", msg: "Starting…" };
      const r0 = await fetch(`/api/systems/${systemId}/uploads`, { method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json" }, body: JSON.stringify({ title, files: files.map((f) => ({ name: f.name, size: f.size })) }) });
      if (!r0.ok) await fail(r0);
      const { id: uid, chunk } = await r0.json();
      id = uid;
      let sent = 0;
      for (let i = 0; i < files.length; i++) {
        for (let off = 0; off < files[i].size; off += chunk) {
          const part = files[i].slice(off, Math.min(files[i].size, off + chunk));
          const r = await fetch(`/api/uploads/${id}/${i}?offset=${off}`, { method: "PUT", body: part, credentials: "same-origin",
            headers: { "content-type": "application/octet-stream" } });
          if (!r.ok) await fail(r);
          sent += part.size;
          up[title] = { state: "busy", msg: `Uploading… ${Math.floor((100 * sent) / total)}% of ${(total / 1048576).toFixed(0)} MB` };
        }
      }
      let st = await (async () => { const r = await fetch(`/api/uploads/${id}/finish`, { method: "POST", credentials: "same-origin" }); if (!r.ok) await fail(r); return r.json(); })();
      while (st.state === "checking") {
        up[title] = { state: "busy", msg: st.msg || "Checking…" };
        await new Promise((r) => setTimeout(r, 1500));
        const r = await fetch(`/api/uploads/${id}`, { credentials: "same-origin" });
        if (!r.ok) await fail(r);
        st = await r.json();
      }
      if (st.state !== "done") throw new Error(st.msg || "The upload wasn't accepted.");
      up[title] = { state: "done", msg: st.msg };
      if (c) c = { ...c, owned: c.owned + 1, percent: Math.round((1000 * (c.owned + 1)) / c.total) / 10 };
      window.dispatchEvent(new CustomEvent("rcade:library-changed", { detail: { systemId } }));
    } catch (e) {
      up[title] = { state: "error", msg: e.message };
      if (id) fetch(`/api/uploads/${id}`, { method: "DELETE", credentials: "same-origin" }).catch(() => {});
    }
  }

  // (Japan's own machines, the Super Famicom: against Japan's own releases)
  let { systemId, compact = false } = $props();     // compact: one line, for the system's banner
  let c = $state(null);
  let open = $state(false);
  let missing = $state(null);
  let filter = $state("");

  // The system list reloads after every game. Only a real change of system may
  // clear this section, or the page below it jumps.
  let sid = $derived(systemId);
  $effect(() => {
    const id = sid;
    c = null; missing = null; open = false;
    api.get(`/api/systems/${id}/completeness`).then((r) => { if (id === sid) c = r; }).catch(() => {});
  });

  // the empty-system page's "See what's missing" button asks for the list
  $effect(() => {
    const on = (e) => { if (e.detail === systemId && c) showMissing(); };
    window.addEventListener("rcade:show-missing", on);
    return () => window.removeEventListener("rcade:show-missing", on);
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

{#if c && compact}
  <span class="lpc" title={`${c.owned} of ${c.total} ${c.region === "TOSEC" ? "" : "official "}${c.region_name} releases`}>
    <span class="mini"><span style:width={`${c.percent}%`}></span></span>
    <span><b>{Math.floor(c.percent)}%</b> of {c.region_name} releases</span>
    {#if c.owned < c.total}<button class="more" onclick={showMissing}>{(c.total - c.owned).toLocaleString()} missing</button>{/if}
  </span>
{:else if c}
  <div class="lp" title={`${c.owned} of ${c.total} ${c.region === "TOSEC" ? "" : "official "}${c.region_name} releases`}>
    <div class="lp-top">
      <span class="pct">{Math.floor(c.percent)}%</span>
      <span class="lbl">complete · {c.owned.toLocaleString()} of {c.total.toLocaleString()} {c.region_name} releases</span>
      {#if c.owned < c.total}<button class="more" onclick={showMissing}>See missing ({(c.total - c.owned).toLocaleString()})</button>{/if}
    </div>
    <div class="bar"><span style:width={`${c.percent}%`}></span></div>
  </div>
{/if}

{#if gate}
  <div class="scrim gate" use:portal role="presentation" onclick={(e) => { if (e.target === e.currentTarget) gate = null; }}
    onkeydown={(e) => { if (e.key === "Escape") { e.stopPropagation(); gate = null; } }}>
    <div class="dlg small" role="alertdialog" aria-modal="true" aria-labelledby="gate-h" data-nav-scope>
      <div class="lock"><Icon name="info" size={28} /></div>
      <h2 id="gate-h">Uploading needs the {R.c} rank</h2>
      <p class="muted">Only {RP.c}, {RP.cu} and {RP.a} can add games to the library. If you own <b>{gate}</b> and want to add your dump of it, ask an {R.a} or {R.cu} to give you the {R.c} rank.</p>
      <button class="btn primary" onclick={() => (gate = null)} use:focusNow data-autofocus>OK</button>
    </div>
  </div>
{/if}

{#if open}
  <div class="scrim" use:portal role="presentation" onclick={(e) => { if (e.target === e.currentTarget) open = false; }}>
    <div class="dlg" role="dialog" aria-modal="true" aria-label="Missing games" data-nav-scope>
      <header>
        <div>
          <h2>Missing games</h2>
          <div class="muted small">{c.region === "TOSEC" ? "Known" : "Official " + c.region_name} releases not in your library</div>
        </div>
        <button class="btn round" onclick={() => (open = false)} aria-label="Close" data-autofocus><Icon name="close" /></button>
      </header>
      {#if canUpload && disc}
        <div class="note ok"><Icon name="check" size={16} /> <span>You're a {R.c}: own one of these? Upload your dump of it: the <b>.bin</b> file (with its <b>.cue</b> if the disc has several tracks: select them all together), a <b>.zip</b> of the folder, or a <b>.chd</b>{systemId === "psp" ? " (or the .iso)" : ""}. Every track is checked against Redump's records, and discs are stored as CHD to save space. Multi-disc games: upload each disc.</span></div>
      {:else if canUpload}
        <div class="note ok"><Icon name="check" size={16} /> <span>You're a {R.c}: own one of these? Upload your dump of it. Only an unmodified dump that matches No-Intro's records is accepted.</span></div>
      {:else}
        <div class="note"><Icon name="info" size={16} /> <span>Uploading missing ROMs needs the <b>{R.c}</b> rank. Ask an {R.a} or {R.cu} to assign it to you.</span></div>
      {/if}
      <input class="input" placeholder="Filter…" bind:value={filter} />
      <input type="file" bind:this={picker} hidden multiple={disc} onchange={(e) => send(e.currentTarget.files)} />
      {#if missing === null}
        <div class="spinner" style="margin:2rem auto"></div>
      {:else}
        <ul>
          {#each shown as t}
            <li class:done={up[t]?.state === "done"}>
              <div class="row1">
                <span class="t">{t}</span>
                {#if up[t]?.state !== "done"}
                  <button class="up" class:locked={!canUpload} disabled={up[t]?.state === "busy"} onclick={() => pick(t)}
                    title={canUpload ? `Upload your dump of ${t}` : `Needs the ${R.c} rank`}>
                    {up[t]?.state === "busy" ? "Uploading…" : disc ? "Upload missing disc" : "Upload missing ROM"}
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
  .lpc { display: inline-flex; align-items: center; gap: 0.55rem; font-size: 0.88rem; color: var(--muted); flex-wrap: wrap; }
  .lpc b { color: var(--text); font-weight: 700; }
  .lpc .more { margin-left: 0; }
  .mini { width: 70px; height: 5px; border-radius: 999px; background: color-mix(in srgb, var(--text) 12%, transparent); overflow: hidden; }
  .mini span { display: block; height: 100%; border-radius: inherit; background: var(--grad, var(--accent)); }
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
  .scrim.gate { z-index: 310; }
  .dlg.small { width: min(440px, 100%); align-items: center; text-align: center; gap: 0.7rem; padding: 1.6rem 1.5rem 1.3rem; }
  .dlg.small h2 { margin: 0; font-size: 1.2rem; }
  .dlg.small p { margin: 0 0 0.4rem; line-height: 1.5; }
  .dlg.small .btn { min-width: 120px; }
  .lock { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 50%; color: var(--accent-2);
    background: color-mix(in srgb, var(--accent-2) 16%, transparent); }
</style>
