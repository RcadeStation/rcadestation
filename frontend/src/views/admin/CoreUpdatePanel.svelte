<script>
  // Safe core updates: patched cores are rebuilt when upstream changes, boot-tested,
  // and installed only if the new build passes. See backend/app/coreupdate.py.
  import { onMount } from "svelte";
  import { api, fmtAgo } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  let d = $state(null);
  let timer;
  const RESULT = { built: "Built", installed: "Installed", rejected: "Not installed", build_failed: "Build failed",
                   upstream_failed: "Upstream unreachable", untested: "Test didn't finish", reverted: "Put back" };
  const CHIP = { installed: "ok", built: "", rejected: "bad", build_failed: "bad", upstream_failed: "warn", untested: "warn", reverted: "" };

  async function load() {
    clearTimeout(timer);
    try { d = await api.get("/api/admin/coreupdate"); } catch (e) { toast(e.message, "error"); }
    timer = setTimeout(load, d?.requested || d?.testing?.length || d?.waiting?.length ? 5000 : 30000);
  }
  onMount(() => { load(); return () => clearTimeout(timer); });

  async function save(body) {
    try { d.settings = await api.put("/api/admin/coreupdate/settings", body); } catch (e) { toast(e.message, "error"); }
  }
  async function checkNow() {
    await api.post("/api/admin/coreupdate/check", {});
    toast(builderUp ? "The check starts within ten minutes" : "Queued: it starts once the updater is up");
    load();
  }
  async function revert(core) {
    if (!confirm(`Put back the ${core} build this update replaced?`)) return;
    try { await api.post(`/api/admin/coreupdate/${core}/revert`, {}); toast("Earlier build put back"); load(); }
    catch (e) { toast(e.message, "error"); }
  }

  // the updater asks every ten minutes
  let builderUp = $derived(d?.builder?.seen_at && Date.now() / 1000 - d.builder.seen_at < 1500);
  const short = (c) => (c ? c.slice(0, 7) : "unknown");
  const hourLabel = (h) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
</script>

<div class="stack">
  <h3>Core updates</h3>
  <p class="muted">Each night the updater asks upstream whether a patched core's source changed. A changed core is rebuilt and boot-tested on every system that uses it (rollback games must also still play exactly the same twice). Players only get the new build if all of that passes; otherwise the installed one stays.</p>
  {#if d}
    <div class="card inner stack">
      {#if builderUp}
        <div class="row"><span class="chip ok"><Icon name="check" size={14} /> Updater connected</span>
          <span class="muted small">{d.builder.version} · checked in {fmtAgo(d.builder.seen_at)}</span></div>
      {:else}
        <div class="row"><span class="chip warn"><Icon name="info" size={14} /> No updater</span>
          <span class="muted small">{d.builder.seen_at ? `Last seen ${fmtAgo(d.builder.seen_at)}.` : "It hasn't checked in yet."}
            Start it with <code>docker compose --profile boottest --profile coreupdate up -d</code></span></div>
      {/if}
      <div class="row">
        <label class="toggle"><input type="checkbox" checked={d.settings.enabled} onchange={(e) => save({ enabled: e.currentTarget.checked })} /><span></span></label>
        <span>Check every night at</span>
        <select class="input" style="width:auto" value={d.settings.hour} disabled={!d.settings.enabled} onchange={(e) => save({ hour: Number(e.currentTarget.value) })}>
          {#each Array(24) as _, h}<option value={h}>{hourLabel(h)}</option>{/each}
        </select>
        <span class="muted small">(server time; before the boot tests)</span>
        <span class="grow"></span>
        {#if d.testing.length}
          <span class="chip"><Icon name="refresh" size={14} /> Testing {d.testing.join(", ")}</span>
        {:else if d.waiting.length}
          <span class="chip"><Icon name="clock" size={14} /> {d.waiting.join(", ")} waiting for a test</span>
        {:else if d.requested}
          <span class="chip"><Icon name="clock" size={14} /> Check starting soon</span>
        {:else}
          <button class="btn" onclick={checkNow}><Icon name="refresh" /> Check now</button>
        {/if}
      </div>
    </div>

    <div class="cores">
      {#each d.cores as c (c.core)}
        <div class="core card inner">
          <div class="grow">
            <div><b>{c.core}</b> <span class="muted small">{c.systems.join(", ")}</span></div>
            <div class="muted small">
              {#if c.held}Left alone: updated by hand
              {:else}
                Installed {short(c.installed)}{#if c.installed_at} · updated {fmtAgo(c.installed_at)}{/if}
                {#if c.checked_at} · checked {fmtAgo(c.checked_at)}{/if}
                {#if c.rejected} · <span class="err">{short(c.rejected)} not installed</span>{/if}
              {/if}
            </div>
          </div>
          {#if c.can_revert}<button class="btn small" onclick={() => revert(c.core)}><Icon name="restart" /> Put back earlier build</button>{/if}
        </div>
      {/each}
    </div>

    {#if d.log.length}
      <details>
        <summary>History</summary>
        <div class="log">
          {#each d.log as l (l.id)}
            <div class="small"><span class="chip {CHIP[l.result] ?? ''}">{RESULT[l.result] ?? l.result}</span>
              <b>{l.core}</b> <span class="muted">{short(l.source)} · {new Date(l.at * 1000).toLocaleString()}</span>
              {#if l.note}<div class="note muted">{l.note}</div>{/if}</div>
          {/each}
        </div>
      </details>
    {/if}
  {:else}
    <p class="muted">Loading…</p>
  {/if}
</div>

<style>
  h3 { margin: 1rem 0 0; }
  .row { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
  .small { font-size: 0.85rem; }
  code { font-size: 0.85em; padding: 0.1em 0.4em; border-radius: 6px; background: var(--surface-2); }
  .cores { display: grid; gap: 0.4rem; }
  .core { display: flex; gap: 0.8rem; align-items: center; padding: 0.5rem 0.8rem; }
  .err { color: var(--danger); }
  .log { display: grid; gap: 0.5rem; margin-top: 0.5rem; }
  .note { white-space: pre-wrap; max-height: 8rem; overflow: auto; font-size: 0.8rem; margin-top: 0.2rem; }
  summary { cursor: pointer; }
</style>
