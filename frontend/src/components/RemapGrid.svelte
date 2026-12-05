<script>
  // Press-to-assign button mapping. Used for all-systems remaps in Settings and
  // per-system remaps in the in-game menu.
  import { onDestroy } from "svelte";
  import { setNavPaused } from "../lib/gamepad.js";
  import { padLabel, labelButton } from "../lib/padstyle.js";
  import PadButton from "./PadButton.svelte";
  import { buttonLabel, axisName } from "../lib/padfix.js";
  import { labelsOf } from "../lib/prefs.js";

  let { buttons, mapping, style = "xbox", onassign, compact = false } = $props();
  let capturing = $state(null);
  let adding = false;   // add the press to the slot's buttons instead of replacing them
  let raf;

  // Devices that aren't controllers can show up as gamepads (virtual mice from
  // input tools: a few buttons, no standard layout). Their inputs are ignored.
  const isPad = (p) => p.mapping === "standard" || p.buttons.length >= 6;

  function capture(i, add = false) {
    capturing = i;
    adding = add;
    setNavPaused(true);
    const start = performance.now();
    const base = new Map();   // pad index -> resting axis values (triggers rest at -1, hats at ~1.29)
    const held = new Set();   // inputs down when capture began (the press that opened it): taken once released
    let first = true;
    const trace = (window.__rcadeCapture = []);   // what was seen, for debugging a stuck capture
    const tick = () => {
      const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean).filter(isPad);
      let label = null;
      for (const p of pads) {
        if (!base.has(p.index)) base.set(p.index, Array.from(p.axes));
        const down = [];
        p.buttons.forEach((b, bi) => { if (b.pressed) down.push(buttonLabel(bi)); });
        p.axes.forEach((v, ai) => {
          const rest = base.get(p.index)[ai] ?? 0;
          if (Math.abs(rest) > 1.1) return;              // hat axis: covered by its virtual buttons
          if (Math.abs(v - rest) > 0.6 && Math.abs(v) > 0.5) down.push(`${axisName(ai)}:${v > 0 ? "+1" : "-1"}`);
        });
        for (const k of down) {
          const key = `${p.index}/${k}`;
          if (first) { held.add(key); continue; }
          if (held.has(key)) continue;
          trace.push(key);
          label ??= k;
        }
        for (const key of [...held]) if (key.startsWith(`${p.index}/`) && !down.includes(key.slice(key.indexOf("/") + 1))) held.delete(key);
      }
      first = false;
      if (label) return done(label);
      if (performance.now() - start > 8000) return done(null);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  }

  function done(label) {
    cancelAnimationFrame(raf);
    if (label && capturing !== null) {
      const cur = labelsOf(mapping[capturing]);
      const next = adding ? (cur.includes(label) ? cur : [...cur, label]) : label;
      onassign?.(capturing, next.length === 1 && Array.isArray(next) ? next[0] : next);
    }
    capturing = null;
    setTimeout(() => setNavPaused(false), 250); // let the captured press settle
  }

  onDestroy(() => { cancelAnimationFrame(raf); setNavPaused(false); });
</script>

<div class="map" class:compact>
  {#each buttons as b (b.i)}
    <div class="row-m">
      <button class="m" class:cap={capturing === b.i} onclick={() => capture(b.i)} title="Press a button to use for {b.name}">
        <span class="rb">{b.name}</span>
        <span class="pad">
          {#if capturing === b.i}{adding ? "Press another button…" : "Press a button…"}
          {:else}
            {#each labelsOf(mapping[b.i]).length ? labelsOf(mapping[b.i]) : [null] as l, k}
              {#if k}<span class="or">/</span>{/if}
              {#if labelButton(l)}<PadButton btn={labelButton(l)} {style} />{:else}{padLabel(l, style)}{/if}
            {/each}
          {/if}
        </span>
      </button>
      <button class="add" onclick={() => capture(b.i, true)} title="Add another button for {b.name}" aria-label="Add another button for {b.name}">+</button>
    </div>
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
  .row-m { display: flex; gap: 4px; }
  .row-m .m { flex: 1; min-width: 0; }
  .add { all: unset; box-sizing: border-box; cursor: pointer; width: 2.6rem; display: grid; place-items: center; border-radius: 10px;
    background: var(--surface); border: 1px solid var(--line); color: var(--muted, inherit); font-size: 1.2rem; font-weight: 700; }
  .add:hover { border-color: var(--accent); color: var(--sky); }
  .add:focus-visible, :global(.pad-mode) .add:focus { outline: none; background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
  .pad { display: inline-flex; align-items: center; justify-content: flex-end; gap: 0.35rem; flex-wrap: wrap; }
  .or { opacity: 0.5; }
  .rb { font-weight: 600; }
  .pad { color: var(--sky); text-align: right; }
</style>
