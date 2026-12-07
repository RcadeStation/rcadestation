// A soft two-note "beep-boop" for incoming chat while a game is being watched.
// Synthesized (no sound file), quiet, and limited to one every 700 ms.
let ctx = null, last = 0;

// browsers only let a page start sound after a click or key press on it:
// open the audio on the first one, so a chime later isn't silently blocked
function unlock() {
  try {
    ctx ??= new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
  } catch { /* no audio */ }
}
if (typeof window !== "undefined") {
  for (const ev of ["pointerdown", "keydown"]) window.addEventListener(ev, unlock, { capture: true, passive: true });
}

export function chime() {
  const now = performance.now();
  if (now - last < 700) return;
  last = now;
  try {
    ctx ??= new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    const t0 = ctx.currentTime + 0.01;
    const out = ctx.createGain();
    out.gain.value = 0.07;
    out.connect(ctx.destination);
    [[880, 0], [660, 0.13]].forEach(([f, dt]) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0, t0 + dt);
      g.gain.linearRampToValueAtTime(1, t0 + dt + 0.015);
      g.gain.exponentialRampToValueAtTime(0.001, t0 + dt + 0.22);
      o.connect(g).connect(out);
      o.start(t0 + dt); o.stop(t0 + dt + 0.25);
    });
  } catch { /* no audio: the notice still shows */ }
}
