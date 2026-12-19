// What our FCEUmm build hands over about each frame (cores/patches/fceumm.py):
// the 3D view and live translation both read it. It's only filled while
// someone asks for it, so it's shared: on while either one is in use.

export const W = 256, H = 240, COLS = 34;
export const OFF = { frame: 0, sprHash: 4, line: 516, cell: 1476, bg: 66756, sp: 128196, sid: 189636 };

/** Does this core hand the frame over? */
export const hasCapture = (Module) => !!Module?._rcade3d_ptr;

/** Turn the capture on; returns the function that lets it go again. */
export function useCapture(Module) {
  if (!Module.__r3dUsers) {
    Module.__r3dUsers = 0;
  }
  if (Module.__r3dUsers++ === 0) Module._rcade3d_enable(1);
  let done = false;
  return () => {
    if (done) return;
    done = true;
    if (--Module.__r3dUsers === 0) try { Module._rcade3d_enable(0); } catch {}
  };
}
