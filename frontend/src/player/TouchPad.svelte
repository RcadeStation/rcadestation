<script>
  // On-screen controls for touchscreens: a d-pad (or analog stick) on the
  // left, the console's own face buttons on the right, shoulders in the top
  // corners and Start/Select between. A thumb can slide from button to button
  // (and rest between two to press both, like the NES B+A roll). Input goes
  // through EmulatorJS's simulateInput, the same path a controller takes, so
  // netplay picks it up.
  import { onDestroy } from "svelte";
  import { touchLayout } from "./touchLayouts.js";

  // portrait: `top` = where the game ends (px); the controls fill the space below it
  let { systemId, variant = false, fighting = false, send, onmenu, onreset = null, portrait = false, top = 0 } = $props();

  let L = $derived(touchLayout(systemId, variant, fighting));
  let usesStick = $derived((L.pad || "dpad").startsWith("stick"));
  let usesDpad = $derived(["dpad", "stick+dpad"].includes(L.pad || "dpad"));
  let usesJoy = $derived(L.pad === "joy8");
  // the arcade lever leans the way it's pushed, diagonals included
  let lever = $derived.by(() => {
    const x = (down[7] ? 1 : 0) - (down[6] ? 1 : 0), y = (down[5] ? 1 : 0) - (down[4] ? 1 : 0);
    const k = x && y ? 0.71 : 1;
    return { x: x * k, y: y * k };
  });

  // ---- press bookkeeping: every pointer holds a set of slots; a slot is down
  // while any pointer holds it.
  const held = new Map();          // pointerId -> Map(slot -> value)
  let down = $state({});           // slot -> true, for drawing
  const ANALOG = (s) => s >= 16;   // stick directions and C buttons take 0..0x7fff

  function total(slot) {
    let v = 0;
    for (const m of held.values()) if (m.has(slot)) v = Math.max(v, m.get(slot));
    return v;
  }
  function setHeld(id, next) {
    const prev = held.get(id) || new Map();
    const touched = new Set([...prev.keys(), ...next.keys()]);
    if (next.size) held.set(id, next); else held.delete(id);
    let pressedNew = false;
    for (const s of touched) {
      const before = prev.get(s) || 0, after = next.get(s) || 0;
      if (before === after) continue;
      const v = total(s);
      send(s, v);
      if (!before && after) pressedNew = true;
      down[s] = v > 0;
    }
    // a short tick per press; 8 ms was below what many phone motors can make felt
    if (pressedNew) try { navigator.vibrate?.(15); } catch {}
  }
  const full = (s) => (ANALOG(s) ? 0x7fff : 1);

  // ---- d-pads: 8-way, with diagonals in 45-degree sectors. The arcade lever
  // (joy8) gives diagonals 55 degrees and a smaller center, so fighting-game
  // motions (down, down-forward, forward) don't skip the diagonal or drop to neutral.
  function dirs(el, x, y, slots, thr = 0.38, dead = 0.12, c = null) {
    const r = el.getBoundingClientRect();
    const dx = x - (c ? c.x : r.left + r.width / 2), dy = y - (c ? c.y : r.top + r.height / 2);
    const len = Math.hypot(dx, dy), m = new Map();
    if (len < r.width * dead) return m;
    const [up, dn, lf, rt] = slots;
    if (dy / len < -thr) m.set(up, full(up));
    if (dy / len > thr) m.set(dn, full(dn));
    if (dx / len < -thr) m.set(lf, full(lf));
    if (dx / len > thr) m.set(rt, full(rt));
    return m;
  }

  // ---- sticks: the center starts in the middle and is dragged along once the
  // thumb goes past the rim. With a fixed center, a thumb that had wandered off
  // to the right kept reading "right" until it came all the way back.
  let center = null;
  function drag(el, x, y, reach) {
    if (!center) {
      const r = el.getBoundingClientRect();
      center = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }
    const dx = x - center.x, dy = y - center.y, len = Math.hypot(dx, dy), max = el.offsetWidth * reach;
    if (len > max) { center.x += dx * (1 - max / len); center.y += dy * (1 - max / len); }
    return center;
  }

  // ---- analog stick: right 16, left 17, down 18, up 19
  let knob = $state({ x: 0, y: 0 });
  function stick(el, x, y) {
    const rad = el.offsetWidth / 2, c = drag(el, x, y, 0.5);
    let dx = (x - c.x) / rad, dy = (y - c.y) / rad;
    const len = Math.hypot(dx, dy);
    if (len > 1) { dx /= len; dy /= len; }
    knob = { x: dx, y: dy };
    const m = new Map(), dead = 0.12, k = (v) => Math.round(Math.min(1, (Math.abs(v) - dead) / (1 - dead)) * 0x7fff);
    if (dx > dead) m.set(16, k(dx));
    if (dx < -dead) m.set(17, k(dx));
    if (dy > dead) m.set(18, k(dy));
    if (dy < -dead) m.set(19, k(dy));
    return m;
  }

  // ---- face buttons: anything within reach of the thumb; between two
  // buttons both are pressed
  function face(el, x, y) {
    const m = new Map();
    const bs = [...el.querySelectorAll("[data-slot]")].map((b) => {
      const r = b.getBoundingClientRect();
      return { s: Number(b.dataset.slot), d: Math.hypot(x - (r.left + r.width / 2), y - (r.top + r.height / 2)), rad: r.width / 2 };
    });
    for (const b of bs) if (b.d <= b.rad * 1.12) m.set(b.s, full(b.s));
    if (!m.size) {
      const near = bs.sort((a, b) => a.d - b.d)[0];
      if (near && near.d <= near.rad * 1.6) m.set(near.s, full(near.s));
    }
    return m;
  }

  // one handler per area: the pointer is captured, so sliding keeps working
  function area(kind, slots) {
    return {
      onpointerdown: (e) => { e.preventDefault(); e.currentTarget.setPointerCapture?.(e.pointerId); move(kind, slots, e); },
      onpointermove: (e) => move(kind, slots, e),
      onpointerup: (e) => end(kind, e),
      onpointercancel: (e) => end(kind, e),
      onlostpointercapture: (e) => end(kind, e),
      oncontextmenu: (e) => e.preventDefault(),
    };
  }
  const active = new Set();   // pointers currently down on an area
  // A stick follows one finger at a time, the newest. Two fingers (or one whose
  // lift never arrived) would otherwise add up and hold a direction.
  let stickBy = null;
  function move(kind, slots, e) {
    if (e.type === "pointerdown") active.add(e.pointerId);
    if (!active.has(e.pointerId)) return;
    const el = e.currentTarget;
    if ((kind === "joy" || kind === "stick") && stickBy !== e.pointerId) {
      if (stickBy !== null && e.type !== "pointerdown") return;
      if (stickBy !== null) setHeld(stickBy, new Map());
      stickBy = e.pointerId;
      center = null;
    }
    let m;
    if (kind === "dpad") m = dirs(el, e.clientX, e.clientY, slots);
    else if (kind === "joy") m = dirs(el, e.clientX, e.clientY, slots, 0.3, 0.08, drag(el, e.clientX, e.clientY, 0.42));
    else if (kind === "stick") m = stick(el, e.clientX, e.clientY);
    else if (kind === "face") m = face(el, e.clientX, e.clientY);
    else m = new Map([[slots, full(slots)]]);
    setHeld(e.pointerId, m);
  }
  function end(kind, e) {
    if (!active.has(e.pointerId)) return;
    active.delete(e.pointerId);
    if (stickBy === e.pointerId) { stickBy = null; center = null; knob = { x: 0, y: 0 }; }
    setHeld(e.pointerId, new Map());
  }

  // let go of everything when the pad goes away (menu opened, pad hidden), and
  // whenever no finger is left on the glass or the page loses the screen: phones
  // don't always report a lift (notification shade, gestures, app switching)
  function releaseAll() {
    for (const id of [...held.keys()]) setHeld(id, new Map());
    active.clear();
    stickBy = null; center = null; knob = { x: 0, y: 0 };
  }
  onDestroy(releaseAll);
  const lifted = (e) => { if (!e.touches.length) releaseAll(); };
</script>

<svelte:window ontouchend={lifted} ontouchcancel={lifted} onblur={releaseAll} onpagehide={releaseAll} />
<svelte:document onvisibilitychange={() => document.hidden && releaseAll()} />

<div class="tp" class:portrait style:--top={`${top}px`} aria-hidden="true">
  <div class="bar">
    <button class="menu" onclick={onmenu} aria-label="Menu" tabindex="-1">
      <svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
    </button>
    {#if onreset}<button class="small-btn" onclick={onreset} tabindex="-1">Reset</button>{/if}
  </div>
  <div class="shl">
    {#each L.left || [] as [s, label]}<div class="sh" class:on={down[s]} {...area("btn", s)}>{label}</div>{/each}
  </div>
  <div class="shr">
    {#each L.right || [] as [s, label]}<div class="sh" class:on={down[s]} {...area("btn", s)}>{label}</div>{/each}
  </div>

  <!-- landscape: the d-pad and face buttons are centered on the screen's middle
       line, with Start/Select (Coin, Mode…) as a pair above the face buttons, so
       the picture can run the full height of the screen -->
  <div class="padl">
    <div class="pads">
    {#if usesDpad && usesStick}
      <div class="dpad small" {...area("dpad", [4, 5, 6, 7])}>
        <span class="arm u" class:on={down[4]}></span><span class="arm d" class:on={down[5]}></span>
        <span class="arm l" class:on={down[6]}></span><span class="arm r" class:on={down[7]}></span><span class="hub"></span>
      </div>
    {/if}
    {#if usesJoy}
      <div class="joy" {...area("joy", [4, 5, 6, 7])}>
        {#each [0, 45, 90, 135, 180, 225, 270, 315] as a}<span class="gw" style:transform={`rotate(${a}deg)`}><span class="gate"></span></span>{/each}
        <div class="shaft" style:transform={`translate(${lever.x * 30}%, ${lever.y * 30}%)`}><div class="ball"></div></div>
      </div>
    {:else if usesStick}
      <div class="stick" class:compact={usesDpad} {...area("stick")}>
        <div class="knob" style:transform={`translate(${knob.x * 34}%, ${knob.y * 34}%)`}></div>
      </div>
    {:else}
      <div class="dpad" {...area("dpad", [4, 5, 6, 7])}>
        <span class="arm u" class:on={down[4]}></span><span class="arm d" class:on={down[5]}></span>
        <span class="arm l" class:on={down[6]}></span><span class="arm r" class:on={down[7]}></span><span class="hub"></span>
      </div>
    {/if}
    </div>
  </div>

  <div class="mid">
    {#each portrait ? L.center || [] : [] as [s, label]}<div class="pill" class:on={down[s]} {...area("btn", s)}>{label}</div>{/each}
  </div>

  <div class="padr">
    {#if !portrait && L.center?.length}<div class="pills">{#each L.center as [s, label]}<div class="pill" class:on={down[s]} {...area("btn", s)}>{label}</div>{/each}</div>{/if}
    {#if L.pad2}
      <div class="dpad small two" {...area("dpad", L.pad2)}>
        <span class="arm u" class:on={down[L.pad2[0]]}></span><span class="arm d" class:on={down[L.pad2[1]]}></span>
        <span class="arm l" class:on={down[L.pad2[2]]}></span><span class="arm r" class:on={down[L.pad2[3]]}></span><span class="hub"></span>
      </div>
    {/if}
    <div class="face {L.shape}" {...area("face")}>
      {#each L.face as [s, label], i}
        <div class="fb p{i}" class:on={down[s]} class:c={L.shape === "n64" && i > 1} data-slot={s}>{label}</div>
      {/each}
    </div>
  </div>
</div>

<style>
  /* sizes follow the short side of the screen: thumbs don't get bigger on a tablet */
  .tp {
    --u: clamp(42px, calc(min(100vw, 100vh) * 0.15), 70px);
    position: fixed; inset: 0; z-index: 14; pointer-events: none; user-select: none; -webkit-user-select: none;
    -webkit-touch-callout: none; color: #fff; font: 700 calc(var(--u) * 0.36)/1 system-ui, sans-serif;
    padding: max(10px, env(safe-area-inset-top)) max(14px, env(safe-area-inset-right)) max(14px, env(safe-area-inset-bottom)) max(14px, env(safe-area-inset-left));
    display: grid; gap: calc(var(--u) * 0.2);
    /* landscape: shoulders up top, the pads in the bottom corners, Start/Select between */
    grid-template-columns: auto minmax(0, 1fr) auto;
    /* the pads sit about halfway down, where thumbs rest, and a little in from the edges */
    grid-template-rows: auto auto;
    grid-template-areas: "shl . shr" "bar . .";
    align-content: start;
  }
  /* landscape: each pad centered on the screen's middle line, a little in from the edge */
  .tp:not(.portrait) .padl, .tp:not(.portrait) .padr { position: absolute; top: 50%; transform: translateY(-50%); }
  .tp:not(.portrait) .padl { left: calc(max(14px, env(safe-area-inset-left)) + var(--u) * 0.45); }
  .tp:not(.portrait) .padr { right: calc(max(14px, env(safe-area-inset-right)) + var(--u) * 0.45); }
  .tp:not(.portrait) .padr > .pills { position: absolute; bottom: 100%; left: 50%; transform: translateX(-50%); margin-bottom: calc(var(--u) * 0.3); }
  .tp:not(.portrait) .mid { display: none; }
  .pills { display: flex; gap: calc(var(--u) * 0.2); justify-content: center; pointer-events: none; }
  .tp > * { pointer-events: none; display: flex; gap: calc(var(--u) * 0.22); }
  /* landscape: the menu sits in the free side strip, not over the picture */
  .bar { grid-area: bar; justify-content: flex-start; align-items: flex-start; }
  .portrait .bar { justify-content: center; }
  .shl { grid-area: shl; align-items: flex-start; }
  .shr { grid-area: shr; align-items: flex-start; flex-direction: row-reverse; }
  .padl { grid-area: padl; flex-direction: column; align-items: center; justify-content: flex-end; }
  .padr { grid-area: padr; flex-direction: column; align-items: flex-end; justify-content: flex-end; }
  .pads { display: flex; gap: calc(var(--u) * 0.22); align-items: flex-end; pointer-events: none; }
  .mid { grid-area: mid; justify-content: center; align-items: flex-end; padding-bottom: calc(var(--u) * 0.1); }

  /* portrait: the game on top, every control in the space below it */
  .tp.portrait {
    --u: clamp(42px, calc(100vw * 0.15), 70px);
    padding-top: calc(var(--top) + 10px);
    grid-template-rows: auto auto minmax(0, 1fr) auto;
    grid-template-areas: "bar bar bar" "shl . shr" "padl . padr" "mid mid mid";
  }
  .portrait .padl, .portrait .padr { align-self: center; }
  .portrait .padl { align-items: center; }
  .portrait .mid { padding-bottom: 0.4rem; }
  .portrait .sh { min-width: calc(var(--u) * 1.12); padding: 0 0.4rem; }

  /* everything you can touch */
  .sh, .pill, .fb, .dpad, .stick, .menu, .small-btn { pointer-events: auto; touch-action: none; }
  .sh, .pill, .fb, .arm, .menu, .small-btn, .stick {
    background: rgba(255, 255, 255, 0.13); border: 1.5px solid rgba(255, 255, 255, 0.32);
    backdrop-filter: blur(2px); transition: background 0.08s, transform 0.08s;
  }
  .on { background: rgba(255, 255, 255, 0.42) !important; transform: scale(0.94); }
  .sh { min-width: calc(var(--u) * 1.5); height: calc(var(--u) * 0.68); padding: 0 0.7rem; border-radius: 12px 12px 18px 18px;
    display: grid; place-items: center; font-size: calc(var(--u) * 0.3); }
  .pill { height: calc(var(--u) * 0.48); padding: 0 calc(var(--u) * 0.32); border-radius: 999px; display: grid; place-items: center;
    font-size: calc(var(--u) * 0.24); letter-spacing: 0.04em; text-transform: uppercase; }
  .menu { all: unset; box-sizing: border-box; pointer-events: auto; flex: none; width: calc(var(--u) * 0.8); height: calc(var(--u) * 0.62); border-radius: 12px;
    display: grid; place-items: center; background: rgba(0, 0, 0, 0.35); border: 1.5px solid rgba(255, 255, 255, 0.32); }
  .menu svg { width: 55%; height: 55%; stroke: #fff; stroke-width: 2.4; stroke-linecap: round; fill: none; }
  .small-btn { all: unset; box-sizing: border-box; pointer-events: auto; flex: none; height: calc(var(--u) * 0.62); padding: 0 0.8rem; border-radius: 12px;
    background: rgba(0, 0, 0, 0.35); border: 1.5px solid rgba(255, 255, 255, 0.32); font-size: calc(var(--u) * 0.26); text-transform: uppercase; letter-spacing: 0.05em; }

  /* d-pad: a cross; the whole square is the touch area */
  .dpad { position: relative; width: calc(var(--u) * 2.4); height: calc(var(--u) * 2.4); }
  .dpad.small { width: calc(var(--u) * 1.6); height: calc(var(--u) * 1.6); }
  .arm { position: absolute; border-radius: 8px; }
  .arm.u, .arm.d { left: 33.5%; width: 33%; height: 36%; }
  .arm.l, .arm.r { top: 33.5%; height: 33%; width: 36%; }
  .arm.u { top: 0; border-bottom: 0; border-radius: 8px 8px 0 0; }
  .arm.d { bottom: 0; border-top: 0; border-radius: 0 0 8px 8px; }
  .arm.l { left: 0; border-right: 0; border-radius: 8px 0 0 8px; }
  .arm.r { right: 0; border-left: 0; border-radius: 0 8px 8px 0; }
  .hub { position: absolute; left: 33.5%; top: 33.5%; width: 33%; height: 33%; background: rgba(255, 255, 255, 0.13); }
  .arm.on { transform: none; }

  /* analog stick */
  .stick { position: relative; width: calc(var(--u) * 2.4); height: calc(var(--u) * 2.4); border-radius: 50%; display: grid; place-items: center; }
  .stick.compact { width: calc(var(--u) * 1.9); height: calc(var(--u) * 1.9); }
  .joy { position: relative; width: calc(var(--u) * 2.4); height: calc(var(--u) * 2.4); border-radius: 50%; display: grid; place-items: center;
         pointer-events: auto; touch-action: none; background: radial-gradient(circle, rgba(0, 0, 0, 0.35) 0 34%, rgba(255, 255, 255, 0.10) 35% 100%);
         border: 1.5px solid rgba(255, 255, 255, 0.35); }
  .gw { position: absolute; inset: 0; pointer-events: none; }
  .gate { position: absolute; top: 7%; left: 46.5%; width: 7%; height: 7%; border-radius: 50%; background: rgba(255, 255, 255, 0.45); }
  .shaft { grid-area: 1 / 1; width: 48%; height: 48%; display: grid; place-items: center; transition: transform 40ms linear; }
  .ball { width: 100%; height: 100%; border-radius: 50%; background: radial-gradient(circle at 35% 30%, #ff8a9a, #e0294b 55%, #8c1028);
          box-shadow: 0 4px 10px rgba(0, 0, 0, 0.45); }
  .knob { width: 46%; height: 46%; border-radius: 50%; background: rgba(255, 255, 255, 0.38); border: 1.5px solid rgba(255, 255, 255, 0.55); }

  /* face buttons; each shape places its buttons in a grid */
  .face { display: grid; gap: calc(var(--u) * 0.18); }
  .fb { width: var(--u); height: var(--u); border-radius: 50%; display: grid; place-items: center; }
  .fb.c { width: calc(var(--u) * 0.74); height: calc(var(--u) * 0.74); font-size: calc(var(--u) * 0.24); }
  .face.one .fb { width: calc(var(--u) * 1.4); height: calc(var(--u) * 1.4); }
  /* two buttons: spread well apart, so one thumb doesn't press both by accident (aim between them to press both) */
  .face.pair { grid-template-columns: repeat(2, var(--u)); grid-template-rows: repeat(2, calc(var(--u) * 0.6)); column-gap: calc(var(--u) * 0.5); }
  .face.pair .p0 { grid-area: 2 / 1 / 3 / 2; margin-top: calc(var(--u) * -0.45); }
  .face.pair .p1 { grid-area: 1 / 2 / 2 / 3; }
  .face.row3 { grid-template-columns: repeat(3, calc(var(--u) * 0.92)); }
  .face.row3 .fb { width: calc(var(--u) * 0.92); height: calc(var(--u) * 0.92); }
  .face.row3 .p0 { margin-top: calc(var(--u) * 0.36); }
  .face.row3 .p1 { margin-top: calc(var(--u) * 0.18); }
  .face.six { grid-template-columns: repeat(3, calc(var(--u) * 0.9)); }
  .face.six .p0 { grid-area: 2 / 1; } .face.six .p1 { grid-area: 2 / 2; } .face.six .p2 { grid-area: 2 / 3; }
  .face.six .p3 { grid-area: 1 / 1; } .face.six .p4 { grid-area: 1 / 2; } .face.six .p5 { grid-area: 1 / 3; }
  .face.six .fb { width: calc(var(--u) * 0.9); height: calc(var(--u) * 0.9); }
  .face.diamond { grid-template-columns: repeat(3, calc(var(--u) * 0.86)); grid-template-rows: repeat(3, calc(var(--u) * 0.86)); gap: 0; }
  .face.diamond .fb { width: calc(var(--u) * 0.86); height: calc(var(--u) * 0.86); }
  .face.diamond .p0 { grid-area: 1 / 2; } .face.diamond .p1 { grid-area: 2 / 1; } .face.diamond .p2 { grid-area: 2 / 3; } .face.diamond .p3 { grid-area: 3 / 2; }
  .face.n64 { grid-template-columns: repeat(3, calc(var(--u) * 0.72)); grid-template-rows: repeat(3, calc(var(--u) * 0.6)) calc(var(--u) * 1.15); gap: 0 calc(var(--u) * 0.12); }
  .face.n64 .p2 { grid-area: 1 / 2; } .face.n64 .p3 { grid-area: 2 / 1; } .face.n64 .p4 { grid-area: 2 / 3; } .face.n64 .p5 { grid-area: 3 / 2; }
  .face.n64 .p1 { grid-area: 4 / 1 / 5 / 2; align-self: end; }
  .face.n64 .p0 { grid-area: 4 / 2 / 5 / 4; justify-self: center; align-self: start; margin-top: calc(var(--u) * 0.15); }

</style>
