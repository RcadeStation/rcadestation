<script>
  // The controller guide: YOUR controller (or keyboard) next to the original
  // console's controller, both as neon outlines. Press a button and it lights
  // up on yours and, at the same time, on the console button it plays as,
  // from your real bindings. Not live (a picture beside the menu, the first-play
  // pop-up): it steps through the buttons on its own instead.
  // Systems without a drawing show the console's buttons as a list.
  import { onMount } from "svelte";
  import { ART, SYSTEM_ART } from "../lib/controllerArt.js";
  import { bySystem } from "../lib/japanese.js";
  import { PADS, KEYS } from "../lib/padArt.js";
  import { buttonsFor, playerMapping, labelsOf, KEYBOARD, BUTTON_INDEX_LABEL } from "../lib/prefs.js";
  import { glyph, labelButton, padLabel, STYLES } from "../lib/padstyle.js";

  /** style: a controller style from padstyle.js, or "keyboard"; fill: take the height of the box it is in */
  // gameNames: { slot: name } the game's own names for its buttons (the core's: Street Fighter II's
  // Weak Punch), over the console's generic ones
  let { systemId, systemName = "", input, sysControls, style = "xbox", live = true, compact = false, fill = false, gameNames = null } = $props();

  let art = $derived(ART[bySystem(SYSTEM_ART, systemId)] || null);
  let list = $derived(buttonsFor(systemId));
  let names = $derived(Object.fromEntries(list.map((b) => [b.i, gameNames?.[b.i] || b.name])));
  let map = $derived(playerMapping(input || {}, sysControls, 0, style, systemId));
  const kb = $derived(style === "keyboard");
  const st = $derived(STYLES[style] || STYLES.xbox);
  let pad = $derived(kb ? null : PADS[style] || PADS.xbox);
  const has = (i) => names[i] !== undefined;
  const slots = (b) => (Array.isArray(b.i) ? b.i : [b.i]);
  /** the console's controls, one "step" each: a drawn button, or a list row */
  let steps = $derived(art
    ? art.buttons.filter((b) => slots(b).some(has) || (b.press !== undefined && has(b.press)))
    : list.map((b) => ({ i: b.i, name: names[b.i] })));
  const stepSlots = (b) => [...slots(b), ...(b.press !== undefined ? [b.press] : [])].filter(has);

  // ---- bindings, both ways
  /** what presses a slot: controller labels, and its keyboard key */
  const inputsOf = (i) => [...labelsOf(map[i]), ...(KEYBOARD[i] ? ["key:" + KEYBOARD[i]] : [])];
  let bound = $derived(new Set(list.flatMap((b) => inputsOf(b.i))));
  const slotsFor = (inputs) => list.map((b) => b.i).filter((i) => inputsOf(i).some((x) => inputs.has(x)));

  // ---- live presses: controller labels / keyboard keys held right now
  let held = $state(new Set());
  let axes = $state({ lx: 0, ly: 0, rx: 0, ry: 0 });
  const keysDown = new Set();
  const KEYEV = { ArrowUp: "up arrow", ArrowDown: "down arrow", ArrowLeft: "left arrow", ArrowRight: "right arrow", Enter: "enter", Tab: "tab", " ": "space", Shift: "shift" };

  // ---- what's highlighted: held buttons, plus a hover or the self-running demo
  let focus = $state(null);   // {inputs:Set} or {slots:Set}
  let activeInputs = $derived.by(() => {
    const s = new Set(held);
    if (focus?.inputs) focus.inputs.forEach((x) => s.add(x));
    if (focus?.slots) focus.slots.forEach((i) => inputsOf(i).forEach((x) => s.add(x)));
    return s;
  });
  let activeSlots = $derived.by(() => {
    const s = new Set(slotsFor(held));
    if (focus?.slots) focus.slots.forEach((i) => s.add(i));
    if (focus?.inputs) slotsFor(focus.inputs).forEach((i) => s.add(i));
    return s;
  });
  const lit = (i) => activeSlots.has(i);
  const stepOn = (b) => stepSlots(b).some(lit);
  const partInputs = (p) => [...p.labels, ...(p.press ? [p.press] : [])];
  const partOn = (p) => partInputs(p).some((l) => activeInputs.has(l));
  const partUsed = (p) => p.labels[0] === "HOME" || partInputs(p).some((l) => bound.has(l));

  onMount(() => {
    if (!live) {
      // a picture: step through the console's buttons, each with yours
      let n = 0;
      const tick = () => {
        const o = steps.filter((b) => stepSlots(b).some((i) => inputsOf(i).length));
        if (!o.length) return;
        focus = { slots: new Set(stepSlots(o[n++ % o.length])) };
      };
      tick();
      const t = setInterval(tick, 1600);
      return () => clearInterval(t);
    }
    let raf;
    const loop = () => {
      const on = new Set();
      const a = { lx: 0, ly: 0, rx: 0, ry: 0 };
      for (const p of navigator.getGamepads?.() || []) {
        if (!p) continue;
        p.buttons.forEach((b, k) => {
          if (!b.pressed) return;
          if (BUTTON_INDEX_LABEL[k]) on.add(BUTTON_INDEX_LABEL[k]);
          if (k === 16) on.add("HOME");
        });
        const ax = p.axes || [];
        const big = (v) => Math.abs(v || 0) > 0.5;
        if (big(ax[0])) on.add(`LEFT_STICK_X:${ax[0] > 0 ? "+" : "-"}1`);
        if (big(ax[1])) on.add(`LEFT_STICK_Y:${ax[1] > 0 ? "+" : "-"}1`);
        if (big(ax[2])) on.add(`RIGHT_STICK_X:${ax[2] > 0 ? "+" : "-"}1`);
        if (big(ax[3])) on.add(`RIGHT_STICK_Y:${ax[3] > 0 ? "+" : "-"}1`);
        if (Math.abs(ax[0] || 0) > Math.abs(a.lx)) a.lx = ax[0];
        if (Math.abs(ax[1] || 0) > Math.abs(a.ly)) a.ly = ax[1];
        if (Math.abs(ax[2] || 0) > Math.abs(a.rx)) a.rx = ax[2];
        if (Math.abs(ax[3] || 0) > Math.abs(a.ry)) a.ry = ax[3];
      }
      for (const k of keysDown) on.add("key:" + k);
      if ([...on].join() !== [...held].join()) held = on;
      if (a.lx !== axes.lx || a.ly !== axes.ly || a.rx !== axes.rx || a.ry !== axes.ry) axes = a;
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    const down = (e) => keysDown.add(KEYEV[e.key] || e.key.toLowerCase());
    const up = (e) => keysDown.delete(KEYEV[e.key] || e.key.toLowerCase());
    const clear = () => keysDown.clear();
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("blur", clear);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("keydown", down, true); window.removeEventListener("keyup", up, true); window.removeEventListener("blur", clear); };
  });
  const hoverInputs = (ids) => live && (focus = { inputs: new Set(ids) });
  const hoverStep = (b) => live && (focus = { slots: new Set(stepSlots(b)) });
  const unhover = () => live && (focus = null);

  // ---- names
  const KEYNAME = { "up arrow": "↑", "down arrow": "↓", "left arrow": "←", "right arrow": "→", enter: "Enter", tab: "Tab", space: "Space", shift: "Shift" };
  const keyText = (k) => (k ? KEYNAME[k] || k.toUpperCase() : "");
  /** your button for a slot, as text */
  function yourText(i) {
    if (kb) return keyText(KEYBOARD[i]) || "—";
    const label = labelsOf(map[i])[0];
    if (!label) return "—";
    const btn = labelButton(label);
    return btn ? glyph(btn, style).text : padLabel(label, style).replace("Left stick", "LS").replace("Right stick", "RS");
  }
  const NATURAL = {
    "D-Pad": ["DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"],
    "Left stick": ["LEFT_STICK_Y:-1", "LEFT_STICK_Y:+1", "LEFT_STICK_X:-1", "LEFT_STICK_X:+1"],
    "Right stick": ["RIGHT_STICK_Y:-1", "RIGHT_STICK_Y:+1", "RIGHT_STICK_X:-1", "RIGHT_STICK_X:+1"],
  };
  /** your controls for a console step (a four-way control reads "D-Pad", "Arrow keys"...) */
  function yourFor(b) {
    if (!Array.isArray(b.i)) return yourText(b.i);
    const ids = b.i;
    if (kb) {
      const keys = ids.map((i) => KEYBOARD[i]);
      return keys.join() === "up arrow,down arrow,left arrow,right arrow" ? "Arrow keys" : keys.map(keyText).join(" ");
    }
    const first = ids.map((i) => labelsOf(map[i])[0]);
    for (const [name, want] of Object.entries(NATURAL)) if (first.join() === want.join()) return name;
    return ids.map((i) => yourText(i)).join(" ");
  }
  function stepName(b) {
    if (b.name) return (!Array.isArray(b.i) && gameNames?.[b.i]) || b.name;     // (the game's name for it first)
    if (b.kind === "dpad") return "D-Pad";
    if (b.kind === "cbuttons") return "C buttons";
    if (b.kind === "stick") return art.buttons.filter((x) => x.kind === "stick").length > 1 ? (b.i[0] === 19 ? "Left stick" : "Right stick") : "Stick";
    return b.lbl || names[b.i];
  }
  /** "your X → their Y" for what's lit, plus buttons of yours that do nothing here */
  let pairs = $derived.by(() => {
    const out = steps.filter(stepOn).map((b) => ({ you: yourFor(b), them: stepName(b) }));
    // buttons the console had elsewhere (the Master System's Pause is on the console itself)
    const drawn = new Set(steps.flatMap(stepSlots));
    for (const b of list) if (activeSlots.has(b.i) && !drawn.has(b.i)) out.push({ you: yourText(b.i), them: names[b.i] });
    for (const x of held) {
      if (x === "HOME" || slotsFor(new Set([x])).length) continue;
      out.push({ you: x.startsWith("key:") ? keyText(x.slice(4)) : padLabel(x, style), them: null });
    }
    return out.slice(0, 4);
  });

  // ---- drawing helpers
  const partText = (p) => (p.plain ? "" : glyph(p.btn, style).text || "");
  const nudge = (x, y, r) => ({ x: x * r * 0.45, y: y * r * 0.45 });
  // sticks only lean for real presses (a hover or the demo lights the whole stick)
  let heldSlots = $derived(new Set(slotsFor(held)));
  const leans = (i) => heldSlots.has(i);
  const consoleStickOffset = (b) => nudge(leans(b.i[3]) ? 0.8 : leans(b.i[2]) ? -0.8 : 0, leans(b.i[1]) ? 0.8 : leans(b.i[0]) ? -0.8 : 0, b.r);
  const yourStickOffset = (p) => {
    const left = p.labels[0].startsWith("LEFT");
    const x = left ? axes.lx : axes.rx, y = left ? axes.ly : axes.ry;
    const on = (n) => held.has(p.labels[n]);
    const dx = Math.abs(x) > 0.15 ? x : on(3) ? 0.8 : on(2) ? -0.8 : 0;
    const dy = Math.abs(y) > 0.15 ? y : on(1) ? 0.8 : on(0) ? -0.8 : 0;
    return nudge(dx, dy, p.r);
  };
  const ARM = (x, y, s, ids) => [
    { id: ids[0], x: x - s / 2, y: y - s * 1.5, a: "▲" },
    { id: ids[1], x: x - s / 2, y: y + s / 2, a: "▼" },
    { id: ids[2], x: x - s * 1.5, y: y - s / 2, a: "◀" },
    { id: ids[3], x: x + s / 2, y: y - s / 2, a: "▶" },
  ];
  const CB = (b, d = b.d ?? b.r * 2.1) => [
    { i: b.i[0], x: b.x, y: b.y - d, a: "▲" },
    { i: b.i[1], x: b.x, y: b.y + d, a: "▼" },
    { i: b.i[2], x: b.x - d, y: b.y, a: "◀" },
    { i: b.i[3], x: b.x + d, y: b.y, a: "▶" },
  ];
  const vb = (v) => v.join(" ");
  let yourName = $derived(kb ? "Keyboard" : `${st.name} controller`);
</script>

<div class="guide" class:compact class:fill>
  <div class="pair">
    <!-- YOUR controller -->
    <figure class="side">
      <figcaption><span class="k">Your controller</span><span class="n">{yourName}</span></figcaption>
      {#if kb}
        <svg viewBox={vb(KEYS.view)} role="img" aria-label="Your keyboard">
          {#each KEYS.keys as key}
            {@const id = "key:" + key.k}
            <g class="part" class:on={activeInputs.has(id)} class:unused={!bound.has(id)} role="presentation"
              onmouseenter={() => hoverInputs([id])} onmouseleave={unhover}>
              <rect x={key.x} y={key.y} width={key.w} height="38" rx="6" />
              <text x={key.x + key.w / 2} y={key.y + 20} font-size={key.t && key.t.length > 1 ? 12 : 15}>{key.t || key.k.toUpperCase()}</text>
            </g>
          {/each}
        </svg>
      {:else}
        <svg viewBox={vb(pad.view)} role="img" aria-label={`Your ${yourName}`}>
          <path d={pad.body} class="shell" />
          {#each pad.deco || [] as d}
            {#if d.d}<path d={d.d} class="deco" />
            {:else if d.circle}<circle cx={d.circle[0]} cy={d.circle[1]} r={d.circle[2]} class="deco" />
            {:else if d.pill}<rect x={d.pill[0] - d.pill[2] / 2} y={d.pill[1] - d.pill[3] / 2} width={d.pill[2]} height={d.pill[3]} rx={d.pill[3] / 2} class="deco" />
            {:else if d.rect}<rect x={d.rect[0]} y={d.rect[1]} width={d.rect[2]} height={d.rect[3]} rx={d.rect[4]} class="deco" />{/if}
          {/each}
          {#each pad.parts as p}
            <g class="part" class:on={partOn(p)} class:unused={!partUsed(p)} role="presentation" onmouseenter={() => hoverInputs(partInputs(p))} onmouseleave={unhover}>
              {#if p.kind === "circle"}
                <circle cx={p.x} cy={p.y} r={p.r} />
                <text x={p.x} y={p.y + 1} font-size={p.r < 16 ? (partText(p).length > 2 ? 8.5 : 10) : 14}>{partText(p)}</text>
              {:else if p.kind === "shape"}
                <path d={p.d} />
                <text x={p.x} y={p.y - 1} font-size="11">{partText(p)}</text>
              {:else if p.kind === "rect" || p.kind === "pill"}
                <rect x={p.x - p.w / 2} y={p.y - p.h / 2} width={p.w} height={p.h} rx={p.kind === "pill" ? Math.min(p.w, p.h) / 2 : 6} />
                {#if p.kind === "rect" || p.w >= 40}<text x={p.x} y={p.y + 1} font-size={p.kind === "pill" || p.h < 16 ? 10 : 12}>{partText(p)}</text>{/if}
              {:else if p.kind === "stick"}
                {@const o = yourStickOffset(p)}
                <circle cx={p.x} cy={p.y} r={p.r + 6} class="well" />
                <circle cx={p.x + o.x} cy={p.y + o.y} r={p.r} class="stk" class:pressed={activeInputs.has(p.press)} />
                <circle cx={p.x + o.x} cy={p.y + o.y} r={p.r * 0.5} class="ring" />
              {:else if p.kind === "dpad"}
                {#each ARM(p.x, p.y, p.s, p.labels) as a}
                  <g class="arm" class:on={activeInputs.has(a.id)}>
                    <rect x={a.x} y={a.y} width={p.s} height={p.s} rx="3" />
                    <text x={a.x + p.s / 2} y={a.y + p.s / 2 + 1} font-size="11">{a.a}</text>
                  </g>
                {/each}
              {/if}
            </g>
          {/each}
        </svg>
      {/if}
    </figure>

    <div class="arrow" aria-hidden="true">→</div>

    <!-- THEIR controller -->
    <figure class="side">
      <figcaption><span class="k">Console controller</span><span class="n">{systemName}</span></figcaption>
      {#if art}
        <svg viewBox={vb(art.view)} role="img" aria-label={`The original ${systemName} controller`}>
          {#each art.body as s}
            {#if s.d}<path d={s.d} class={s.cls} />
            {:else if s.rect}<rect x={s.rect[0]} y={s.rect[1]} width={s.rect[2]} height={s.rect[3]} rx={s.rect[4]} class={s.cls} />
            {:else if s.circle}<circle cx={s.circle[0]} cy={s.circle[1]} r={s.circle[2]} class={s.cls} />{/if}
          {/each}
          {#each steps as b}
            {@const on = stepOn(b)}
            <g class="part" class:on role="presentation" onmouseenter={() => hoverStep(b)} onmouseleave={unhover}>
              {#if b.kind === "circle"}
                <circle cx={b.x} cy={b.y} r={b.r} />
                {#if (b.lbl ?? names[b.i]) && b.r >= 12}<text x={b.x} y={b.y + 1} font-size={b.r > 16 ? 16 : 12}>{b.lbl ?? names[b.i]}</text>{/if}
              {:else if b.kind === "pill" || b.kind === "rect"}
                <rect x={b.x - b.w / 2} y={b.y - b.h / 2} width={b.w} height={b.h} rx={b.rx ?? (b.kind === "pill" ? Math.min(b.w, b.h) / 2 : 6)} class:dashed={b.dashed}
                  transform={b.tilt ? `rotate(${b.tilt} ${b.x} ${b.y})` : null} />
                {#if b.lbl}<text x={b.x} y={b.y + 1} font-size={b.h < 14 ? 9 : 12}>{b.lbl}</text>{/if}
              {:else if b.kind === "shape"}
                <path d={b.d} />
                <text x={b.x} y={b.y - 1} font-size="11">{b.lbl}</text>
              {:else if b.kind === "dpad"}
                {#each ARM(b.x, b.y, b.s, b.i) as a}
                  <g class="arm" class:on={lit(a.id)}>
                    <rect x={a.x} y={a.y} width={b.s} height={b.s} rx="3" />
                    <text x={a.x + b.s / 2} y={a.y + b.s / 2 + 1} font-size="12">{a.a}</text>
                  </g>
                {/each}
              {:else if b.kind === "stick"}
                {@const o = consoleStickOffset(b)}
                <circle cx={b.x} cy={b.y} r={b.r + 6} class="well" />
                <circle cx={b.x + o.x} cy={b.y + o.y} r={b.r} class="stk" class:pressed={b.press !== undefined && lit(b.press)} />
                <circle cx={b.x + o.x} cy={b.y + o.y} r={b.r * 0.5} class="ring" />
              {:else if b.kind === "cbuttons"}
                {#each CB(b) as c}
                  <g class="arm" class:on={lit(c.i)}><circle cx={c.x} cy={c.y} r={b.r} /><text x={c.x} y={c.y + 1} font-size="11">{c.a}</text></g>
                {/each}
              {/if}
            </g>
            {#if (b.kind === "circle" && (b.lbl === "" || b.r < 12)) || (b.kind === "pill" && b.lbl === "")}
              {@const half = b.r || b.h / 2}
              {#if b.cap === "left"}<text x={b.x - (b.r || b.w / 2) - 5} y={b.y + 1} class="cap" class:on style="text-anchor: end">{names[b.i]}</text>
              {:else if b.cap === "right"}<text x={b.x + (b.r || b.w / 2) + 6} y={b.y + 1} class="cap" class:on style="text-anchor: start">{names[b.i]}</text>
              {:else if b.cap === "above"}<text x={b.x} y={b.y - half - 9} class="cap" class:on>{names[b.i]}</text>
              {:else}<text x={b.x} y={b.y + half + 14} class="cap" class:on>{names[b.i]}</text>{/if}
            {/if}
          {/each}
        </svg>
      {:else}
        <div class="list">
          {#each list as b}
            <div class="row" class:on={lit(b.i)} role="presentation" onmouseenter={() => hoverStep(b)} onmouseleave={unhover}>
              <span>{names[b.i]}</span><span class="you">{yourText(b.i)}</span>
            </div>
          {/each}
        </div>
      {/if}
    </figure>
  </div>

  <div class="pairs" aria-live="polite">
    {#if pairs.length}
      {#each pairs as pr}
        <span class="pr"><b>{pr.you}</b>{#if pr.them}<span class="to">→</span><b>{pr.them}</b>{:else}<span class="to">·</span><span class="nu">not used here</span>{/if}</span>
      {/each}
    {:else if live}
      <span class="hint">Press a button on your {kb ? "keyboard" : "controller"} to see what it does</span>
    {/if}
  </div>
</div>

<style>
  .guide { --neon: var(--accent, #9b7bff); display: grid; gap: 0.6rem; }
  .pair { display: grid; grid-template-columns: 1fr auto 1fr; align-items: stretch; gap: 0.8rem; }
  .side { margin: 0; padding: 0.9rem 1rem 1rem; border-radius: 18px; background: #04030a; border: 1px solid color-mix(in srgb, var(--neon) 25%, transparent);
    display: grid; grid-template-rows: auto 1fr; gap: 0.6rem; }
  figcaption { display: flex; justify-content: space-between; align-items: baseline; gap: 0.6rem; }
  .k { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; font-weight: 800; color: var(--neon); text-shadow: 0 0 10px var(--neon); }
  .n { font-size: 0.8rem; color: var(--muted, #aab); }
  .arrow { align-self: center; font-size: 1.6rem; color: var(--neon); text-shadow: 0 0 12px var(--neon); }
  svg { width: 100%; height: auto; max-height: 60vh; overflow: visible; display: block; align-self: center; }
  .compact svg { max-height: 34vh; }

  /* one neon color, outlines only */
  .shell, .face, .inset, .shoulder, .bezel, .screen, .deco { fill: none; stroke: var(--neon); stroke-width: 2.5; filter: drop-shadow(0 0 4px var(--neon)); }
  .face, .inset, .bezel, .deco { stroke-width: 1.5; opacity: 0.55; }
  .screen { stroke-width: 1.5; opacity: 0.4; }
  .shoulder { opacity: 0.75; }
  /* buttons are opaque (the card's black) so the outline behind them doesn't run through */
  .part circle, .part rect, .part path { fill: #04030a; stroke: var(--neon); stroke-width: 2; transition: fill 0.06s, stroke 0.06s, filter 0.06s; }
  .well, .ring { stroke-width: 1.2 !important; opacity: 0.55; }
  .ring { fill: none !important; }
  .dashed { stroke-dasharray: 4 3; }
  text { font-family: inherit; text-anchor: middle; dominant-baseline: middle; user-select: none; pointer-events: none; fill: var(--neon); font-weight: 800; }
  .cap { font-size: 10px; letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.75; }
  .cap.on { opacity: 1; fill: #fff; }
  .unused { opacity: 0.3; }

  /* lit: filled with the neon, white edge, glowing (a four-way control lights one direction) */
  .part.on > circle:not(.well):not(.ring):not(.stk), .part.on > rect, .part.on > path, .arm.on circle, .arm.on rect, .stk.pressed {
    fill: var(--neon); stroke: #fff; filter: drop-shadow(0 0 8px var(--neon)) drop-shadow(0 0 2px #fff); }
  .part.on > .stk { stroke: #fff; filter: drop-shadow(0 0 8px var(--neon)); }
  .part.on > text, .arm.on text { fill: #05040a; }

  .pairs { min-height: 2.1rem; display: flex; flex-wrap: wrap; justify-content: center; gap: 0.5rem; }
  .pr { display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.3rem 0.8rem; border-radius: 999px; background: #04030a;
    border: 1px solid var(--neon); box-shadow: 0 0 12px -2px var(--neon); font-size: 0.92rem; }
  .pr b { color: #fff; }
  .to { color: var(--neon); font-size: 1.15em; font-weight: 800; }
  .nu { color: var(--muted, #aab); font-size: 0.85rem; }
  .hint { color: var(--muted, #aab); font-size: 0.85rem; align-self: center; }

  .list { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 0.35rem; align-content: start; }
  .row { display: flex; justify-content: space-between; gap: 0.5rem; padding: 0.35rem 0.6rem; border-radius: 8px; border: 1px solid color-mix(in srgb, var(--neon) 45%, transparent);
    font-size: 0.85rem; transition: background 0.06s; }
  .row .you { color: var(--neon); font-weight: 800; }
  .row.on { background: var(--neon); color: #05040a; box-shadow: 0 0 12px var(--neon); }
  .row.on .you { color: #05040a; }

  .fill { flex: 1; min-height: 0; grid-template-rows: minmax(0, 1fr) auto; }
  .fill .pair { min-height: 0; gap: 0.5rem; }
  .fill .side { min-height: 0; min-width: 0; grid-template-rows: auto minmax(0, 1fr); }
  .fill svg { height: 100%; max-height: none; }
  .fill .list { overflow: hidden; }

  .compact { gap: 0.4rem; }
  .compact .pair { gap: 0.4rem; }
  .compact .side { padding: 0.6rem 0.65rem 0.7rem; border-radius: 14px; gap: 0.4rem; }
  .compact .k { font-size: 0.6rem; }
  .compact .n { font-size: 0.68rem; }
  .compact .arrow { font-size: 1.1rem; }
  .compact .pr { font-size: 0.8rem; padding: 0.2rem 0.6rem; }
  .compact .list { grid-template-columns: 1fr; }
  @media (max-width: 760px) {
    .pair { grid-template-columns: 1fr; }
    .arrow { transform: rotate(90deg); justify-self: center; }
  }
</style>
