// Safari on iPhone and iPad refuses a shared WebAssembly memory that may grow to 4 GB (what the
// threaded cores ask for: PlayStation Portable), or takes it and runs out of room the moment the
// game starts: the game never comes up (Discord bug #8, God of War on an iPad). There, a
// shared memory may only grow to APPLE_MAX: plenty for a PSP game (32 MB of the console's own
// RAM, the emulator round it). Elsewhere nothing changes.
const APPLE_MAX = 1024 * 1024 * 1024 / 65536;      // 1 GB, in 64 KB pages

export function isAppleMobile() {
  const ua = navigator.userAgent || "";
  // (an iPad says it's a Mac: one with a touch screen is an iPad)
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
}

let done = false;
export function capSharedMemory() {
  if (done || !isAppleMobile() || typeof WebAssembly?.Memory !== "function") return;
  done = true;
  const Memory = WebAssembly.Memory;
  function Capped(d) {
    if (d && d.shared && d.maximum > APPLE_MAX) d = { ...d, maximum: Math.max(d.initial || 0, APPLE_MAX) };
    return new Memory(d);
  }
  Capped.prototype = Memory.prototype;
  Object.setPrototypeOf(Capped, Memory);
  WebAssembly.Memory = Capped;
}
