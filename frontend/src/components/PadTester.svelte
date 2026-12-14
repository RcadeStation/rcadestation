<script>
  // Live view of what the browser reports for each controller: handy when a
  // button "doesn't work" (non-standard layouts, wrong controller order…).
  import { onMount } from "svelte";
  import { hatBase } from "../lib/padfix.js";
  import { STYLES, styleOf } from "../lib/padstyle.js";
  let pads = $state([]);
  onMount(() => {
    let raf;
    const tick = () => {
      pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean).map((p) => ({
        index: p.index, id: p.id, name: STYLES[styleOf(p)].name, standard: p.mapping === "standard", normalized: !!p.__normalized, hat: hatBase(p),
        buttons: Array.from(p.buttons, (b, i) => ({ i, on: b.pressed })),
        axes: Array.from(p.axes, (v, i) => ({ i, v })),
      }));
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  });
</script>

<div class="tester">
  {#each pads as p (p.index)}
    <div class="pad">
      <div class="top">
        <b>Controller {p.index + 1}</b> <span class="muted">{p.name}</span>
        <span class="chip {p.standard ? 'ok' : 'warn'}">{p.normalized ? "Standard layout (corrected for this controller)" : p.standard ? "Standard layout" : "Raw layout: remap if buttons feel wrong"}</span>
        {#if p.hat >= 0}<span class="chip">D-pad hat → buttons {p.hat}–{p.hat + 3}</span>{/if}
        {#if p.standard && p.buttons.length < 17}<span class="chip warn">Guide button not reported by this browser: use Select + Start for the menu</span>{/if}
      </div>
      <div class="muted id">{p.id}</div>
      <div class="cells">
        {#each p.buttons as b (b.i)}<span class="b" class:on={b.on}>{b.i}</span>{/each}
      </div>
      <div class="cells">
        {#each p.axes as a (a.i)}
          <span class="a" class:on={Math.abs(a.v) > 0.5 && Math.abs(a.v) <= 1.01}>
            <span class="lbl">Axis {a.i}</span>
            <span class="bar"><span style:left={`${Math.max(0, Math.min(100, (a.v + 1) * 50))}%`}></span></span>
            <span class="val">{a.v.toFixed(2)}</span>
          </span>
        {/each}
      </div>
    </div>
  {:else}
    <div class="muted">No controller detected yet. Plug one in and press any button.</div>
  {/each}
</div>

<style>
  .tester { display: grid; gap: 0.8rem; }
  .pad { padding: 0.9rem 1rem; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); display: grid; gap: 0.5rem; }
  .top { display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap; }
  .id { font-size: 0.78rem; word-break: break-all; }
  .cells { display: flex; flex-wrap: wrap; gap: 4px; }
  .b { min-width: 28px; height: 24px; display: grid; place-items: center; border-radius: 6px; background: var(--surface-2); font-size: 0.72rem; color: var(--muted); }
  .b.on { background: var(--accent); color: #fff; box-shadow: 0 0 10px var(--accent); }
  .a { display: flex; gap: 0.4rem; align-items: center; padding: 3px 6px; border-radius: 6px; background: var(--surface-2); font-size: 0.72rem; color: var(--muted); }
  .a.on { color: var(--text); box-shadow: inset 0 0 0 1px var(--accent); }
  .bar { position: relative; width: 60px; height: 6px; border-radius: 3px; background: rgba(255,255,255,.08); }
  .bar span { position: absolute; top: -2px; width: 4px; height: 10px; border-radius: 2px; background: var(--sky); transform: translateX(-2px); }
  .val { width: 34px; text-align: right; font-variant-numeric: tabular-nums; }
</style>
