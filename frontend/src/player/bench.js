// Device benchmark (Admin › Core health › This device). The page there opens
// the player with ?bench=1 for one game after another; the player starts the
// game clean (no save, nothing written to the account or kept on the device),
// lets it settle, then measures for a few seconds and tells the page:
//   ms     main-thread work per emulated frame (emulator plus drawing), the
//          number that says how much room is left: a frame lasts 16.7 ms
//   fps    emulated frames a second, as the device actually ran them
//   sound  seconds of sound the game made per second (1 = no gaps), when the
//          browser let it play
//   worst  the longest the picture stood still, in ms
//   hitches times it stood still for longer than HITCH ms
// The same counting as the nightly boot tests (tools/boottest/runner.py), minus
// their spinning, which keeps a server's CPU from dozing: on a phone, dozing
// and heat are part of what's being measured.

const WARM_FRAMES = 480;    // past the start-up screens, as the boot tests do
const WARM_MAX = 25_000;    // ...but on a slow device not longer than this (ms)
const MEASURE = 10_000;     // ms
const PRESS_EVERY = 240;    // frames between presses of Start (disc systems)
const HITCH = 50;           // ms the picture may stand still before it shows

/** Count time in animation frames and sound played. Call before the emulator loads. */
export function installMeter() {
  const m = { on: false, ticks: [], sound: 0, frame: () => null };
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => raf((t) => {
    const s = performance.now();
    try { cb(t); } finally {
      if (m.on) m.ticks.push([t, performance.now() - s, m.frame()]);
    }
  });
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...a) {
    try { if (m.on && this.buffer) m.sound += this.buffer.duration; } catch {}
    return start.apply(this, a);
  };
  return m;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Let the started game settle, then measure it. `gm` is EmulatorJS's gameManager. */
export async function measure(m, gm, { press = false } = {}) {
  const frame = () => { try { return gm.getFrameNum(); } catch { return null; } };
  m.frame = frame;
  let presser = null;
  if (press) {
    let next = PRESS_EVERY;
    presser = setInterval(() => {
      const f = frame();
      if (f == null || f < next) return;
      next = f + PRESS_EVERY;
      gm.simulateInput(0, 3, 1);
      setTimeout(() => gm.simulateInput(0, 3, 0), 120);
    }, 100);
  }
  try {
    const t0 = performance.now();
    while ((frame() ?? 0) < WARM_FRAMES && performance.now() - t0 < WARM_MAX) await sleep(100);
    m.ticks = []; m.sound = 0; m.on = true;
    const w0 = performance.now(), f0 = frame();
    await sleep(MEASURE);
    m.on = false;
    const secs = (performance.now() - w0) / 1000, frames = (frame() ?? f0) - f0;
    if (!(frames > 0)) return { error: "The game stopped running" };
    let work = 0, worst = 0, hitches = 0, lastT = null, lastF = f0;
    for (const [t, ms, f] of m.ticks) {
      work += ms;
      if (f != null && f > lastF) {
        if (lastT != null) {
          const gap = t - lastT;
          worst = Math.max(worst, gap);
          if (gap > HITCH) hitches++;
        }
        lastT = t; lastF = f;
      }
    }
    return {
      ms: Math.round((work / frames) * 100) / 100,
      fps: Math.round((frames / secs) * 10) / 10,
      sound: m.sound > 0 ? Math.round((m.sound / secs) * 100) / 100 : null,
      worst: Math.round(worst),
      hitches,
      secs: Math.round(secs * 10) / 10,
    };
  } finally {
    if (presser) clearInterval(presser);
  }
}
