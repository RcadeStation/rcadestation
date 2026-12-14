<script>
  // Nightly boot tests: each system boots one game in a headless browser (the
  // optional rcadestation-boottest container). See backend/app/boottest.py.
  import { onMount } from "svelte";
  import { api, fmtAgo } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";
  import GamePicker from "../../components/GamePicker.svelte";

  let d = $state(null);
  let picking = $state(null);     // system id whose test game is being changed
  let big = $state(null);         // screenshot shown large
  let timer;

  const LABEL = { pass: "Passed", blank: "Blank picture", nostart: "Didn't load", stalled: "Stalled", fail: "Failed", skipped: "Skipped" };
  const CHIP = { pass: "ok", blank: "warn", nostart: "bad", stalled: "warn", fail: "bad", skipped: "" };

  async function load() {
    clearTimeout(timer);
    try { d = await api.get("/api/admin/boottest"); } catch (e) { toast(e.message, "error"); }
    timer = setTimeout(load, d?.running || d?.requested ? 4000 : 30000);
  }
  onMount(() => { load(); return () => clearTimeout(timer); });

  async function runNow(systems = null) {
    await api.post("/api/admin/boottest/run", { systems });
    toast(d?.runner?.seen_at ? "The test starts within a minute" : "Queued: it starts once the runner is up");
    load();
  }
  async function retest(games) {
    await api.post("/api/admin/boottest/run", { games });
    toast(d?.runner?.seen_at ? "The test starts within a minute" : "Queued: it starts once the runner is up");
    load();
  }
  /** "This isn't the game": the picture is the console's own start screen */
  async function notTheGame(r) {
    if (!confirm("Is this the console's own start screen instead of the game? From now on, games of this system that end on this picture count as \"didn't load\".")) return;
    try {
      await api.post("/api/admin/boottest/screens", r.run_id && !r.gameshot ? { run_id: r.run_id, system_id: r.system_id } : { game_id: r.game_id });
      toast("Noted: that screen counts as not loaded"); big = null; load();
    } catch (e) { toast(e.message, "error"); }
  }
  const sysName = (id) => d.systems.find((s) => s.id === id)?.short || id;
  async function save(body) {
    try { d.settings = await api.put("/api/admin/boottest/settings", body); load(); } catch (e) { toast(e.message, "error"); }
  }
  async function pin(sid, gid) { picking = null; await save({ pin: { [sid]: gid } }); }

  // the runner asks every minute: quiet for 3+ minutes means it isn't running
  let runnerUp = $derived(d?.runner?.seen_at && Date.now() / 1000 - d.runner.seen_at < 180);
  let running = $derived(d?.running);
  let total = $derived(running ? running.systems + (running.extra || 0) : 0);
  let last = $derived(d?.runs.find((r) => r.finished_at));
  const hourLabel = (h) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const secs = (ms) => (ms == null ? "" : `${(ms / 1000).toFixed(1)} s`);
  const shotUrl = (r) => (r.gameshot ? `/api/admin/boottest/gameshot/${r.game_id}.png?${r.at}` : `/api/admin/boottest/shot/${r.run_id}/${r.system_id}.png`);
</script>

<div class="stack">
  <p class="muted">Every night each system boots a game in a headless browser on this server, so a broken core shows up here before players find it. A test passes when the game starts, its frames keep coming and the picture isn't blank or the console's own "nothing loaded" screen. A few random games per system are tried as well, so over time the whole library gets checked.</p>

  {#if d}
    <div class="card inner stack">
      {#if runnerUp}
        <div class="row"><span class="chip ok"><Icon name="check" size={14} /> Runner connected</span>
          <span class="muted small">{d.runner.version} · checked in {fmtAgo(d.runner.seen_at)}</span></div>
      {:else}
        <div class="row"><span class="chip warn"><Icon name="info" size={14} /> No test runner</span>
          <span class="muted small">{d.runner.seen_at ? `Last seen ${fmtAgo(d.runner.seen_at)}.` : "It hasn't checked in yet."}
            Start it next to RcadeStation with <code>docker compose --profile boottest up -d</code></span></div>
      {/if}
      <div class="row">
        <label class="toggle"><input type="checkbox" checked={d.settings.enabled} onchange={(e) => save({ enabled: e.currentTarget.checked })} /><span></span></label>
        <span>Test every night at</span>
        <select class="input" style="width:auto" value={d.settings.hour} disabled={!d.settings.enabled} onchange={(e) => save({ hour: Number(e.currentTarget.value) })}>
          {#each Array(24) as _, h}<option value={h}>{hourLabel(h)}</option>{/each}
        </select>
        <span class="muted small">(server time)</span>
        <span>plus</span>
        <select class="input" style="width:auto" aria-label="Random games per system" value={d.settings.extra} disabled={!d.settings.enabled} onchange={(e) => save({ extra: Number(e.currentTarget.value) })}>
          {#each [0, 1, 2, 3, 5, 10] as n}<option value={n}>{n === 0 ? "no random games" : n === 1 ? "1 random game" : `${n} random games`}</option>{/each}
        </select>
        <span>per system</span>
        <span class="grow"></span>
        {#if running}
          <span class="chip"><Icon name="refresh" size={14} /> {running.trigger === "candidate" ? `Testing new core builds (${running.systems} systems)…` : `Testing… ${running.done} of ${total}`}</span>
        {:else if d.requested}
          <span class="chip"><Icon name="clock" size={14} /> Starting soon</span>
        {:else}
          <button class="btn primary" onclick={() => runNow()} disabled={!d.systems.length}><Icon name="play" /> Run now</button>
        {/if}
      </div>
      {#if last}
        <div class="row small">
          <span class="muted">Last run {fmtAgo(last.started_at)} ({last.trigger === "nightly" ? "nightly" : "started by hand"}, took {Math.max(1, Math.round((last.finished_at - last.started_at) / 60))} min):</span>
          {#each Object.entries(last.counts) as [st, n]}<span class="chip {CHIP[st]}">{n} {LABEL[st].toLowerCase()}</span>{/each}
          {#if last.extra}<span class="muted">and {last.extra_done} random games, {last.extra_bad ? `${last.extra_bad} with a problem` : "no problems"}</span>{/if}
        </div>
      {/if}
    </div>

    {#if d.coverage?.tested}
      <div class="card inner stack">
        <div class="row">
          <b>Random games</b>
          <span class="muted small">{d.coverage.tested.toLocaleString()} of {d.coverage.total.toLocaleString()} games tried so far, {d.coverage.passed.toLocaleString()} passed</span>
          <span class="grow"></span>
          {#if d.failing.length}<button class="btn small" disabled={!!running || d.requested} onclick={() => retest(d.failing.map((g) => g.game_id))}><Icon name="restart" /> Test these again</button>{/if}
        </div>
        {#if d.failing.length}
          <div class="fails">
            {#each d.failing as g (g.game_id)}
              <div class="fail">
                <button class="thumb" disabled={!g.shot} onclick={() => (big = { ...g, gameshot: true })} aria-label="Show the picture">
                  {#if g.shot}<img src={shotUrl({ ...g, gameshot: true })} alt="" loading="lazy" />{:else}<Icon name="monitor" />{/if}
                </button>
                <div class="grow small">
                  <div><b>{g.title}</b> <span class="muted">{sysName(g.system_id)}</span></div>
                  <div><span class="chip {CHIP[g.status]}">{LABEL[g.status]}</span> <span class="muted">{fmtAgo(g.at)}</span></div>
                  {#if g.error}<div class="err">{g.error}</div>{/if}
                </div>
              </div>
            {/each}
          </div>
        {:else}<p class="muted small">No problems found.</p>{/if}
      </div>
    {/if}

    {#if !d.systems.length}
      <p class="muted">No enabled systems with games yet.</p>
    {:else}
      <div class="list">
        {#each d.systems as s (s.id)}
          {@const r = s.latest}
          <div class="sys card inner">
            <button class="thumb" disabled={!r?.shot} onclick={() => (big = r)} aria-label="Show the picture">
              {#if r?.shot}<img src={shotUrl(r)} alt="" loading="lazy" />{:else}<Icon name="monitor" />{/if}
            </button>
            <div class="grow">
              <div><b>{s.name}</b> <span class="muted small">{s.core}</span></div>
              <div class="muted small">
                {#if s.game}{s.game.title} · {s.game.pinned ? "chosen by you" : "most played"}{:else}No game{/if}
                <button class="link" onclick={() => (picking = s.id)}>Change</button>
                {#if s.game?.pinned}<button class="link" onclick={() => pin(s.id, null)}>Use most played</button>{/if}
              </div>
              {#if r}
                <div class="small">
                  <span class="chip {CHIP[r.status]}">{LABEL[r.status]}</span>
                  {#if r.start_ms != null}<span class="muted">started in {secs(r.start_ms)}</span>{/if}
                  {#if r.fps != null}<span class="muted"> · {r.fps} fps in the test browser</span>{/if}
                  {#if r.ms_frame != null}<span class="muted" title="Main-thread time per emulated frame in the test browser: lower is better, and it shows a core getting slower even while it still makes 60 fps"> · {r.ms_frame} ms per frame</span>{/if}
                  {#if r.exact === 1}<span class="chip ok" title="Played twice from the same state, it ended the same: rollback netplay stays in step">Exact</span>
                  {:else if r.exact === 0}<span class="chip warn" title="Played twice from the same state, it ended differently: rollback netplay may drift">Not exact</span>{/if}
                  {#if r.title && r.title !== s.game?.title}<span class="muted"> · tested with {r.title}</span>{/if}
                </div>
                {#if r.error && (r.status !== "pass" || r.exact === 0)}<div class="err small">{r.error}</div>{/if}
              {:else}
                <div class="muted small">Not tested yet</div>
              {/if}
            </div>
            <div class="hist" title="Last {s.history.length} runs, newest on the right">
              {#each [...s.history].reverse() as h}<span class="dot {h.status}" title="{LABEL[h.status]} · {new Date(h.at * 1000).toLocaleString()}"></span>{/each}
            </div>
            <button class="btn small" disabled={!!running || d.requested} onclick={() => runNow([s.id])}><Icon name="restart" /> Test</button>
          </div>
        {/each}
      </div>
    {/if}
  {:else}
    <p class="muted">Loading…</p>
  {/if}
</div>

{#if picking}
  <div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (picking = null)}>
    <div class="dialog card" data-nav-scope role="dialog" aria-label="Choose the test game">
      <h3>Test game for {d.systems.find((s) => s.id === picking)?.name}</h3>
      <p class="muted small">Pick a game that starts on its own (shows a title screen or demo without a button press).</p>
      <GamePicker initialSystem={picking} onpick={(g) => pin(picking, g.id)} />
      <button class="btn" onclick={() => (picking = null)}>Cancel</button>
    </div>
  </div>
{/if}

{#if big}
  <div class="overlay" role="presentation" onclick={() => (big = null)}>
    <figure class="big card">
      <img src={shotUrl(big)} alt="" />
      <figcaption class="small">{big.title} · {LABEL[big.status]} · {new Date(big.at * 1000).toLocaleString()}
        {#if big.markable && big.status === "pass"}<button class="link" onclick={(e) => { e.stopPropagation(); notTheGame(big); }}>This isn't the game</button>{/if}</figcaption>
    </figure>
  </div>
{/if}

<style>
  .row { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
  .small { font-size: 0.85rem; }
  code { font-size: 0.85em; padding: 0.1em 0.4em; border-radius: 6px; background: var(--surface-2); }
  .list { display: grid; gap: 0.5rem; }
  .sys { display: flex; gap: 0.9rem; align-items: center; padding: 0.6rem 0.8rem; }
  .thumb { flex: none; width: 96px; height: 72px; border: 0; padding: 0; border-radius: 8px; overflow: hidden; background: #000; color: var(--muted); display: grid; place-items: center; cursor: zoom-in; }
  .thumb:disabled { cursor: default; background: var(--surface-2); }
  .thumb img { width: 100%; height: 100%; object-fit: contain; image-rendering: pixelated; }
  .link { border: 0; background: none; padding: 0 0.3rem; color: var(--accent); cursor: pointer; font: inherit; }
  .err { color: var(--danger); margin-top: 0.2rem; }
  .hist { display: flex; gap: 3px; flex: none; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--surface-2); }
  .dot.pass { background: var(--ok); }
  .dot.blank, .dot.stalled { background: var(--warn); }
  .dot.fail, .dot.nostart { background: var(--danger); }
  .fails { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 0.6rem; max-height: 26rem; overflow: auto; }
  .fail { display: flex; gap: 0.7rem; align-items: flex-start; }
  .overlay { position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 1.5rem; background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(6px); }
  .dialog { width: min(620px, 100%); display: grid; gap: 0.8rem; background: var(--surface-solid); }
  .dialog h3 { margin: 0; }
  .big { margin: 0; display: grid; gap: 0.5rem; background: var(--surface-solid); }
  .big img { width: min(80vw, 960px); max-height: 75vh; object-fit: contain; image-rendering: pixelated; background: #000; border-radius: 8px; }
  @media (max-width: 700px) { .hist { display: none; } .thumb { width: 72px; height: 54px; } }
</style>
