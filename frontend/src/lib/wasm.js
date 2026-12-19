// What this browser's WebAssembly can do. Some cores need SIMD (systems.py simd=True); a browser
// without it can't load them at all, so the player says so instead of stalling.

// a module with one v128 instruction (the check wasm-feature-detect uses)
const SIMD_TEST = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 5, 1, 96, 0, 1, 123, 3, 2, 1, 0, 10, 10, 1, 8, 0, 65, 0, 253, 15, 253, 98, 11]);

export const wasmSimd = (() => {
  try { return WebAssembly.validate(SIMD_TEST); } catch { return false; }
})();

export const NEEDS_SIMD = "This system needs a newer browser: Safari 16.4 or later, or a recent Chrome, Edge or Firefox.";
