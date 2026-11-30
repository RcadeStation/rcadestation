<script>
  // Press-to-assign button mapping. Used for all-systems remaps in Settings and
  // per-system remaps in the in-game menu.
  import { onDestroy } from "svelte";
  import { setNavPaused } from "../lib/gamepad.js";
  import { padLabel, labelButton } from "../lib/padstyle.js";
  import PadButton from "./PadButton.svelte";
  import { buttonLabel, axisName } from "../lib/padfix.js";

  let { buttons, mapping, style = "xbox", onassign, compact = false } = $props();
  let capturing = $state(null);
  let raf;

  function capture(i) {
    capturing = i;
    setNavPaused(true);
    const start = performance.now();
    let base = null;   // resting axis values (triggers rest at -1, hats at ~1.29)
    let armed = false; // wait until everything is released, then take the next press
    const tick = () => {
      const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
      if (!base) base = pads.map((p) => Array.from(p.axes));
      let label = null, any = false;
      pads.forEach((p, pi) => {
        p.buttons.forEach((b, bi) => {
          if (b.pressed) { any = true; label ??= buttonLabel(bi); }
        });
        p.axes.forEach((v, ai) => {
          const rest = base[pi]?.[ai] ?? 0;
          if (Math.abs(rest) > 1.1) return;              // hat axis: covered by its virtual buttons
          if (Math.abs(v - rest) > 0.6 && Math.abs(v) > 0.5) {
            any = true;
            label ??= `${axisName(ai)}:${v > 0 ? "+1" : "-1"}`;
          }
        });
      });
      if (!armed) { if (!any) armed = true; }
      else if (label) return done(label);
      if (performance.now() - start > 8000) return done(null);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  }

  function done(label) {
    cancelAnimationFrame(raf);
    if (label && capturing !== null) onassign?.(capturing, label);
    capturing = null;
    setTimeout(() => setNavPaused(false), 250); // let the captured press settle
  }

  onDestroy(() => { cancelAnimationFrame(raf); setNavPaused(false); });
</script>

<div class="map" class:compact>
  {#each buttons as b (b.i)}
    <button class="m" class:cap={capturing === b.i} onclick={() => capture(b.i)}>
      <span class="rb">{b.name}</span>
      <span class="pad">
        {#if capturing === b.i}Press a button…
        {:else if labelButton(mapping[b.i])}<PadButton btn={labelButton(mapping[b.i])} {style} />
        {:else}{padLabel(mapping[b.i], style)}{/if}
      </span>
    </button>
  {/each}
</div>

<style>
  .map { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 0.5rem; }
  .map.compact { grid-template-columns: 1fr; gap: 3px; }
  .m { all: unset; box-sizing: border-box; cursor: pointer; display: flex; justify-content: space-between; gap: 1rem; padding: 0.7rem 1rem; border-radius: 10px; background: var(--surface); border: 1px solid var(--line); }
  .compact .m { padding: 0.6rem 1rem; }
  .m:hover { border-color: var(--accent); }
  .m:focus-visible, :global(.pad-mode) .m:focus { outline: none; background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
  .m.cap { border-color: var(--sky); background: var(--grad-soft); }
  .rb { font-weight: 600; }
  .pad { color: var(--sky); text-align: right; }
</style>
