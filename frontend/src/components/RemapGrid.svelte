<script>
  // Press-to-assign button mapping. Used for all-systems remaps in Settings and
  // per-system / per-game remaps in the in-game menu. Each row reads as
  // "the console's button ····· the controller button that presses it".
  // shortcuts: extra rows bound the same way (fast forward, rewind): a press, or
  // Select held with another button, becomes a hotkey id (see hotkeyId in prefs.js).
  import { onDestroy } from "svelte";
  import { setNavPaused } from "../lib/gamepad.js";
  import { padLabel, labelButton, ffKeyName } from "../lib/padstyle.js";
  import PadButton from "./PadButton.svelte";
  import Icon from "./Icon.svelte";
  import { buttonLabel, axisName } from "../lib/padfix.js";
  import { labelsOf, hotkeyId, HOTKEY_INDEX } from "../lib/prefs.js";

  let { buttons, mapping, style = "xbox", onassign, compact = false, marked = null, shortcuts = [], heading = "" } = $props();
  let capturing = $state(null);   // a button's index, or "hk:<shortcut id>"
  let adding = false;   // add the press to the slot's buttons instead of replacing them
  let raf;

  const DIR = new Set([4, 5, 6, 7, 16, 17, 18, 19, 20, 21, 22, 23]);
  let groups = $derived.by(() => {
    const face = buttons.filter((b) => !DIR.has(b.i)), dirs = buttons.filter((b) => DIR.has(b.i));
    return face.length && dirs.length ? [[heading ? "" : "Buttons", face], ["Directions", dirs]] : [["", buttons]];
  });
  const TURN = { up: 0, right: 90, down: 180, left: 270 };
  /** The direction a console button's name ends in ("D-Pad Up", "Stick Left"), if any. */
  const arrowOf = (name) => { const d = name.split(" ").pop().toLowerCase(); return d in TURN ? d : ""; };
  /** A controller direction drawn as an arrow: D-pad, left or right stick. */
  const DIR_LABEL = { DPAD_UP: ["dpad", "up"], DPAD_DOWN: ["dpad", "down"], DPAD_LEFT: ["dpad", "left"], DPAD_RIGHT: ["dpad", "right"] };
  function dirLabel(l) {
    if (DIR_LABEL[l]) return DIR_LABEL[l];
    const m = /^(LEFT|RIGHT)_STICK_([XY]):([+-])1$/.exec(l || "");
    return m ? [m[1] === "LEFT" ? "LS" : "RS", m[2] === "X" ? (m[3] === "+" ? "right" : "left") : (m[3] === "+" ? "down" : "up")] : null;
  }

  // Devices that aren't controllers can show up as gamepads (virtual mice from
  // input tools: a few buttons, no standard layout). Their inputs are ignored.
  const isPad = (p) => p.mapping === "standard" || p.buttons.length >= 6;

  function capture(i, add = false) {
    capturing = i;
    adding = add;
    setNavPaused(true);
    const hotkey = typeof i === "string";
    const start = performance.now();
    const base = new Map();   // pad index -> resting axis values (triggers rest at -1, hats at ~1.29)
    const held = new Set();   // inputs down when capture began (the press that opened it): taken once released
    let first = true;
    let selectDown = false;   // shortcuts: Select pressed on its own so far (it may be the start of a pair)
    const trace = (window.__rcadeCapture = []);   // what was seen, for debugging a stuck capture
    const tick = () => {
      const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean).filter(isPad);
      let label = null;
      for (const p of pads) {
        if (!base.has(p.index)) base.set(p.index, Array.from(p.axes));
        if (hotkey) {
          // the standard buttons by number, as the hotkeys are read while playing (hotkeyHeld)
          const down = [];
          for (let bi = 0; bi < 16; bi++) if (p.buttons[bi]?.pressed) down.push(bi);
          for (const bi of down) {
            const key = `${p.index}/${bi}`;
            if (first) { held.add(key); continue; }
            if (held.has(key)) continue;
            if (bi === 8) { selectDown = true; continue; }
            label ??= hotkeyId(down.includes(8) ? [8, bi] : [bi]);
          }
          if (selectDown && !down.includes(8) && !label) label = "select";
          for (const key of [...held]) if (key.startsWith(`${p.index}/`) && !down.includes(+key.slice(key.indexOf("/") + 1))) held.delete(key);
          continue;
        }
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
    if (label && typeof capturing === "string") {
      shortcuts.find((s) => `hk:${s.id}` === capturing)?.onassign(label);
    } else if (label && capturing !== null) {
      const cur = labelsOf(mapping[capturing]);
      const next = adding ? (cur.includes(label) ? cur : [...cur, label]) : label;
      onassign?.(capturing, next.length === 1 && Array.isArray(next) ? next[0] : next);
    }
    capturing = null;
    setTimeout(() => setNavPaused(false), 250); // let the captured press settle
  }

  onDestroy(() => { cancelAnimationFrame(raf); setNavPaused(false); });

  const NAMES = Object.keys(HOTKEY_INDEX);
</script>

{#snippet arrow(dir, size = 13)}
  <svg class="arw" width={size} height={size} viewBox="0 0 24 24" style:transform={`rotate(${TURN[dir]}deg)`} aria-label={dir}>
    <path d="M12 20V5m-6.5 6.5L12 5l6.5 6.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
  </svg>
{/snippet}
{#snippet dirChip([base, dir])}
  <b class="chip dir" title={`${base === "dpad" ? "D-Pad" : base === "LS" ? "Left stick" : "Right stick"} ${dir}`}>
    {#if base === "dpad"}<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3h6v6h6v6h-6v6H9v-6H3V9h6z" fill="currentColor" opacity="0.55" /></svg>{:else}{base}{/if}
    {@render arrow(dir)}
  </b>
{/snippet}

{#snippet glyphs(labels)}
  {#each labels.length ? labels : [null] as l, k}
    {#if k}<span class="or">or</span>{/if}
    {#if labelButton(l)}<PadButton btn={labelButton(l)} {style} />
    {:else if dirLabel(l)}{@render dirChip(dirLabel(l))}
    {:else if l}<b class="chip">{padLabel(l, style)}</b>
    {:else}<span class="none">not set</span>{/if}
  {/each}
{/snippet}

<div class="map" class:compact>
  {#if heading}
    <div class="head"><span>{heading}</span><span>Your controller</span></div>
  {/if}
  {#each groups as [title, list] (title)}
    {#if title}<div class="grp">{title}</div>{/if}
    {#each list as b (b.i)}
      <div class="row-m">
        <button class="m" class:cap={capturing === b.i} onclick={() => capture(b.i)} title="Press a button to use for {b.name}">
          <span class="rb">{#if arrowOf(b.name)}<span class="arrow">{@render arrow(arrowOf(b.name), 14)}</span>{/if}{b.name}</span>
          {#if marked?.has(b.i)}<span class="mark" title="Set for this game only">this game</span>{/if}
          <span class="lead" aria-hidden="true"></span>
          <span class="pad">
            {#if capturing === b.i}<span class="ask">{adding ? "Press another button…" : "Press a button…"}</span>
            {:else}{@render glyphs(labelsOf(mapping[b.i]))}{/if}
          </span>
        </button>
        <button class="add" onclick={() => capture(b.i, true)} title="Add another button for {b.name}" aria-label="Add another button for {b.name}">+</button>
      </div>
    {/each}
  {/each}
  {#if shortcuts.length}
    <div class="grp">Shortcuts <span class="muted">· every system</span></div>
    {#each shortcuts as s (s.id)}
      {@const on = s.value && s.value !== "none"}
      <div class="row-m">
        <button class="m" class:cap={capturing === `hk:${s.id}`} onclick={() => capture(`hk:${s.id}`)} title="Press a button (or hold Select and press one) for {s.name}">
          <span class="rb"><span class="arrow"><Icon name={s.icon} size={15} /></span>{s.name}{#if s.note}<span class="note">{s.note}</span>{/if}</span>
          <span class="lead" aria-hidden="true"></span>
          <span class="pad">
            {#if capturing === `hk:${s.id}`}<span class="ask">Press a button, or hold Select + a button…</span>
            {:else if !on}<span class="none">not set</span>
            {:else if !s.label && s.value.split("+").every((t) => NAMES.includes(t))}
              {#each s.value.split("+") as t, k}
                {#if k}<span class="or">+</span>{/if}
                {#if t in TURN}{@render dirChip(["dpad", t])}{:else}<PadButton btn={t} {style} />{/if}
              {/each}
            {:else}<b class="chip">{s.label || ffKeyName(s.value, style)}</b>{/if}
          </span>
        </button>
        <button class="add" onclick={() => s.onassign("none")} disabled={!on} title="No button for {s.name}" aria-label="No button for {s.name}">×</button>
      </div>
    {/each}
  {/if}
</div>

<style>
  .map { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 0.5rem; }
  .map.compact { grid-template-columns: 1fr; gap: 3px; }
  .head, .grp { grid-column: 1 / -1; }
  .head { display: flex; justify-content: space-between; padding: 0 3.3rem 0.1rem 1rem; font-size: 0.72rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); font-weight: 700; }
  .grp { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); padding: 0.7rem 0.2rem 0.15rem; }
  .grp:first-child, .head + .grp { padding-top: 0.2rem; }
  .m { all: unset; box-sizing: border-box; cursor: pointer; display: flex; align-items: center; gap: 0.6rem; padding: 0.55rem 0.8rem 0.55rem 1rem; border-radius: 10px;
    border: 1px solid transparent; background: color-mix(in srgb, var(--surface) 55%, transparent); }
  .compact .m { padding: 0.45rem 0.8rem 0.45rem 1rem; min-height: 2.3rem; }
  .m:hover { border-color: var(--line); background: var(--surface); }
  .m:focus-visible, :global(.pad-mode) .m:focus { outline: none; background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
  .m.cap { border-color: var(--sky); background: var(--grad-soft); }
  .row-m { display: flex; gap: 4px; }
  .row-m .m { flex: 1; min-width: 0; }
  /* the console's button: plain text, so only the controller side looks like buttons */
  .rb { font-weight: 500; white-space: nowrap; display: inline-flex; align-items: center; gap: 0.45rem; }
  .arrow { display: inline-grid; place-items: center; width: 1.1rem; color: var(--muted); font-weight: 700; }
  .note { color: var(--muted); font-size: 0.8rem; font-weight: 400; }
  .lead { flex: 1; min-width: 0.8rem; align-self: center; border-bottom: 2px dotted color-mix(in srgb, var(--text) 16%, transparent); transform: translateY(2px); }
  .pad { display: inline-flex; align-items: center; justify-content: flex-end; gap: 0.35rem; flex-wrap: wrap; text-align: right; }
  .chip { display: inline-grid; place-items: center; height: 22px; padding: 0 7px; border-radius: 6px; font-size: 0.72rem; font-weight: 700;
    background: var(--surface-2); border: 1px solid var(--line); white-space: nowrap; }
  .chip.dir { display: inline-flex; gap: 3px; align-items: center; padding: 0 6px; }
  .arw { display: block; flex: none; }
  .or { opacity: 0.5; font-size: 0.75rem; }
  .none { color: var(--muted); font-size: 0.85rem; font-style: italic; }
  .ask { color: var(--sky); font-weight: 600; font-size: 0.88rem; }
  .mark { font-size: 0.66rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; padding: 0.1rem 0.4rem; border-radius: 99px;
    color: var(--accent-2); background: color-mix(in srgb, var(--accent-2) 15%, transparent); white-space: nowrap; }
  .add { all: unset; box-sizing: border-box; cursor: pointer; width: 2.3rem; display: grid; place-items: center; border-radius: 10px;
    border: 1px solid transparent; color: var(--muted, inherit); font-size: 1.1rem; font-weight: 700; opacity: 0.7; }
  .add:hover { border-color: var(--line); color: var(--sky); opacity: 1; }
  .add:disabled { opacity: 0.2; cursor: default; }
  .add:focus-visible, :global(.pad-mode) .add:focus { outline: none; opacity: 1; background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
</style>
