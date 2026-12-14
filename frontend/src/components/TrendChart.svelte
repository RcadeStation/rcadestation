<script>
  // One measurement over time as a small line chart (plain SVG). Nights without a
  // number (a failed test) leave a gap; a dashed upright line marks a new core build.
  let { points: all, marks: allMarks = [], value, unit = "", from, to, label = "" } = $props();
  const H = 120, L = 34, R = 10, T = 12, B = 20;
  let W = $state(320);
  let hover = $state(null);       // index into points

  const tickStep = (max) => {
    const raw = max / 3, p = 10 ** Math.floor(Math.log10(raw || 1));
    return [1, 2, 5, 10].map((n) => n * p).find((s) => s >= raw);
  };
  let points = $derived(all.filter((p) => p.at >= from));
  let marks = $derived(allMarks.filter((m) => m.at >= from && m.at <= to));
  let vals = $derived(points.map(value));
  let known = $derived(vals.filter((v) => v != null));
  let step = $derived(tickStep(Math.max(...known, 0.1) * 1.05));
  let top = $derived(step * Math.ceil((Math.max(...known, 0.1) * 1.05) / step));
  let ticks = $derived(Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step));
  // at least a day wide, so one night (or a few runs on one day) sits in the middle
  let pad = $derived(Math.max(0, (86400 - (to - from)) / 2));
  const x = (at) => L + ((at - from + pad) / (to - from + 2 * pad)) * (W - L - R);
  const y = (v) => T + (1 - v / top) * (H - T - B);
  // an isolated point has no line to show it, so it gets a dot
  let runs = $derived.by(() => {
    const out = [];
    let cur = null;
    points.forEach((p, i) => {
      if (vals[i] == null) { cur = null; return; }
      if (!cur) out.push((cur = []));
      cur.push([x(p.at), y(vals[i])]);
    });
    return out;
  });
  let lastIdx = $derived(vals.findLastIndex((v) => v != null));
  const day = (at) => new Date(at * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
  const num = (v) => (v >= 100 ? Math.round(v) : Math.round(v * 10) / 10).toLocaleString();
  const tick = (v) => String(Math.round(v * 100) / 100);

  function move(e) {
    const r = e.currentTarget.getBoundingClientRect(), px = e.clientX - r.left;
    let best = null, dist = Infinity;
    points.forEach((p, i) => { const d = Math.abs(x(p.at) - px); if (d < dist) { dist = d; best = i; } });
    hover = best;
  }
  function key(e) {
    const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    hover = Math.max(0, Math.min(points.length - 1, (hover ?? points.length) + d));
  }
  let tip = $derived(hover != null ? points[hover] : null);
  let near = $derived(tip ? marks.filter((m) => Math.abs(x(m.at) - x(tip.at)) < 6) : []);
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div class="chart" bind:clientWidth={W} role="group" aria-label="{label}. Arrow keys step through the nights." tabindex="0"
  onpointermove={move} onpointerleave={() => (hover = null)} onkeydown={key} onblur={() => (hover = null)}>
  <svg width={W} height={H} aria-hidden="true">
    {#each ticks as t}
      <line class="grid" x1={L} x2={W - R} y1={y(t)} y2={y(t)} />
      <text x={L - 6} y={y(t) + 3.5} text-anchor="end">{tick(t)}</text>
    {/each}
    {#if day(from) === day(to)}
      <text x={L + (W - L - R) / 2} y={H - 4} text-anchor="middle">{day(to)}</text>
    {:else}
      <text x={L} y={H - 4}>{day(from)}</text>
      <text x={W - R} y={H - 4} text-anchor="end">{day(to)}</text>
    {/if}
    {#each marks as m}<line class="mark" x1={x(m.at)} x2={x(m.at)} y1={T - 6} y2={H - B} />{/each}
    {#if tip}<line class="cross" x1={x(tip.at)} x2={x(tip.at)} y1={T} y2={H - B} />{/if}
    {#each runs as r}
      {#if r.length > 1}<polyline points={r.map((p) => p.join(",")).join(" ")} />{:else}<circle class="lone" cx={r[0][0]} cy={r[0][1]} r="2.5" />{/if}
    {/each}
    {#if lastIdx >= 0}<circle class="end" cx={x(points[lastIdx].at)} cy={y(vals[lastIdx])} r="4" />{/if}
    {#if tip && vals[hover] != null}<circle class="end" cx={x(tip.at)} cy={y(vals[hover])} r="4" />{/if}
  </svg>
  {#if tip}
    <div class="tip" style={x(tip.at) > W / 2 ? `right:${W - x(tip.at) + 10}px` : `left:${x(tip.at) + 10}px`}>
      <b>{vals[hover] != null ? `${num(vals[hover])} ${unit}` : "No number"}</b>
      <span>{new Date(tip.at * 1000).toLocaleDateString([], { dateStyle: "medium" })}</span>
      <span>{tip.title || ""}</span>
      {#if tip.status !== "pass"}<span>{tip.error || "The test didn't pass"}</span>{/if}
      {#each near as m}<span>{m.result === "reverted" ? "Earlier build put back" : "New core build"}</span>{/each}
    </div>
  {/if}
</div>

<style>
  .chart { position: relative; height: 120px; min-width: 0; border-radius: 6px; touch-action: pan-y; }
  /* out of the flow: the chart takes the card's width, never the other way round */
  svg { position: absolute; inset: 0; overflow: visible; }
  text { fill: var(--muted); font-size: 10.5px; font-variant-numeric: tabular-nums; }
  .grid { stroke: var(--line); }
  .cross { stroke: var(--muted); }
  .mark { stroke: var(--muted); stroke-width: 1.5; stroke-dasharray: 5 4; }
  polyline { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .lone { fill: var(--accent); }
  .end { fill: var(--accent); stroke: var(--surface-solid); stroke-width: 2; }
  .tip { position: absolute; top: 0; z-index: 2; display: grid; gap: 0.1rem; max-width: 190px; padding: 0.45rem 0.6rem; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-solid); font-size: 0.78rem; pointer-events: none; }
  .tip span { color: var(--muted); overflow: hidden; text-overflow: ellipsis; }
</style>
