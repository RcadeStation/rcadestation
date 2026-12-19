<script>
  // Core health: the nightly boot tests' numbers over time, one chart per system.
  // See health() in backend/app/boottest.py.
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";
  import TrendChart from "../../components/TrendChart.svelte";
  import DeviceBench from "./DeviceBench.svelte";
  import TranslationHealth from "./TranslationHealth.svelte";

  let d = $state(null);
  let days = $state(30);
  let metric = $state("ms");
  let table = $state(false);
  let busy = $state(false);

  const METRICS = {
    ms: { name: "Work per frame", unit: "ms", value: (p) => p.ms },
    start: { name: "Time to start", unit: "s", value: (p) => (p.start_ms == null ? null : p.start_ms / 1000) },
  };
  async function load() {
    busy = true;
    try { d = await api.get(`/api/admin/boottest/health?days=${days}`); } catch (e) { toast(e.message, "error"); }
    busy = false;
  }
  onMount(load);

  let m = $derived(METRICS[metric]);
  const last = (s) => s.points.at(-1);
  const failing = (s) => last(s) && !["pass", "skipped"].includes(last(s).status);
  const rank = (s) => (failing(s) ? 0 : s.trend === "slower" ? 1 : last(s)?.exact === 0 ? 2 : 3);
  // whatever needs a look comes first; the rest keeps its usual order
  let systems = $derived(d ? d.systems.filter((s) => s.points.length).sort((a, b) => rank(a) - rank(b)) : []);
  let bad = $derived(systems.filter(failing).length);
  let slow = $derived(systems.filter((s) => s.trend === "slower").length);
  let range = $derived.by(() => {
    // the same stretch on every chart, from the first night with a number
    const all = systems.flatMap((s) => s.points.filter((p) => m.value(p) != null).map((p) => p.at));
    return { from: Math.min(...all), to: Math.max(...all) };
  });
  const num = (v) => (v == null ? "–" : v >= 100 ? Math.round(v) : Math.round(v * 10) / 10);
  const newest = (s, f) => { const p = s.points.findLast((q) => f(q) != null); return p ? f(p) : null; };
</script>

<div class="stack">
  <p class="muted">How each system's core does over time, from the nightly boot tests. The numbers come from this server's own test browser, so watch how they change: for how fast games run on your players' devices, test one under This device.</p>
  <DeviceBench />

  {#if d && !systems.length}
    <div class="card inner"><p class="muted">Nothing here yet. Turn on the nightly tests under Settings › Boot tests; each night adds a point.</p></div>
  {:else if d}
    <div class="row">
      <select class="input" style="width:auto" aria-label="Time range" bind:value={days} onchange={load}>
        <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option>
        <option value={90}>Last 90 days</option><option value={365}>Last year</option>
      </select>
      <select class="input" style="width:auto" aria-label="Measurement" bind:value={metric}>
        {#each Object.entries(METRICS) as [id, x]}<option value={id}>{x.name}</option>{/each}
      </select>
      <button class="btn small" aria-pressed={table} onclick={() => (table = !table)}><Icon name={table ? "chart" : "menu"} /> {table ? "Charts" : "Table"}</button>
      <span class="grow"></span>
      {#if bad}<span class="chip bad"><Icon name="info" size={14} /> {bad} failing</span>{/if}
      {#if slow}<span class="chip warn"><Icon name="clock" size={14} /> {slow} slower than before</span>{/if}
      {#if !bad && !slow}<span class="chip ok"><Icon name="check" size={14} /> All {systems.length} systems fine</span>{/if}
    </div>
    <p class="muted small">
      {#if metric === "ms"}Milliseconds the browser works on one frame; lower is better, and a game needs to stay under about 16 to run at full speed.{:else}Seconds from opening the player to the game running, downloads included.{/if}{" "}A dashed line marks the night a new core build was installed.
    </p>

    <div class:busy>
      {#if table}
        <div class="scroll"><table>
          <thead><tr><th>System</th><th>Core</th><th>Tests passed</th><th>Work per frame</th><th>Before</th><th>Time to start</th><th>Rollback</th></tr></thead>
          <tbody>
            {#each systems as s (s.id)}
              <tr><td>{s.name}</td><td class="muted">{s.core}</td><td>{s.passed} of {s.tested}</td>
                <td>{num(newest(s, METRICS.ms.value))} ms</td><td>{s.base != null ? `${num(s.base)} ms` : "–"}</td>
                <td>{num(newest(s, METRICS.start.value))} s</td>
                <td>{last(s).exact === 1 ? "Exact" : last(s).exact === 0 ? "Not exact" : "–"}</td></tr>
            {/each}
          </tbody>
        </table></div>
      {:else}
        <div class="cards">
          {#each systems as s (s.id)}
            {@const now = newest(s, m.value)}
            <div class="card inner one">
              <div class="row head"><b>{s.name}</b><span class="grow"></span>
                <span class="now">{num(now)} <small>{now == null ? "" : m.unit}</small></span></div>
              {#if now != null}
                <TrendChart points={s.points} marks={s.changes} value={m.value} unit={m.unit} from={range.from} to={range.to} label="{s.name}: {m.name.toLowerCase()}" />
              {:else}<p class="muted small none">No measurement in this period.</p>{/if}
              <div class="row small">
                {#if failing(s)}<span class="chip bad" title={last(s).error}><Icon name="info" size={13} /> Failed last time</span>{/if}
                {#if s.trend === "slower"}<span class="chip warn"><Icon name="clock" size={13} /> Slower: was {num(s.base)} ms</span>
                {:else if s.trend === "faster"}<span class="chip ok"><Icon name="check" size={13} /> Faster: was {num(s.base)} ms</span>{/if}
                {#if last(s).exact === 0}<span class="chip warn" title="Played twice from the same state, it ended differently: rollback netplay may drift"><Icon name="info" size={13} /> Not exact</span>{/if}
                <span class="muted">{s.core} · {s.passed} of {s.tested} tests passed</span>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>
  {:else}
    <p class="muted">Loading…</p>
  {/if}
  <TranslationHealth />
</div>

<style>
  .row { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
  p { max-width: 980px; }
  .small { font-size: 0.85rem; }
  .busy { opacity: 0.5; }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 0.8rem; }
  .one { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.5rem; align-content: start; min-width: 0; }
  .head { flex-wrap: nowrap; align-items: baseline; }
  .head b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .now { font-size: 1.2rem; font-weight: 600; white-space: nowrap; }
  .now small { font-size: 0.8rem; font-weight: 400; color: var(--muted); }
  .none { height: 120px; display: grid; place-items: center; margin: 0; }
  .scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 0.45rem 0.6rem; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { color: var(--muted); font-weight: 500; }
</style>
