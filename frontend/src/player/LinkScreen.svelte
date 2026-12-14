<script>
  // Link cable: the other player's Game Boy (or Game Boy Advance) as a small picture.
  // Both machines run in this browser, so it is read straight from the core's memory
  // (_rcade_memory_ptr 0x200 / 0x201, see cores/patches/gambatte.py and mgba.py).
  import { onMount } from "svelte";
  let { module: M, machine, green = false, size = { w: 160, h: 144 }, style = "" } = $props();
  let canvas;
  const W = size.w, H = size.h, PITCH = 256;

  // the first Game Boy's four greens, darkest to lightest (as in gbShader.js)
  const GREENS = [[30, 60, 8], [57, 84, 13], [114, 137, 14], [148, 160, 6]];
  const lut = new Uint32Array(65536);
  function buildLut() {
    for (let c = 0; c < 65536; c++) {
      let r = ((c >> 11) * 255) / 31, g = (((c >> 5) & 63) * 255) / 63, b = ((c & 31) * 255) / 31;
      if (green) {
        const t = ((0.3 * r + 0.59 * g + 0.11 * b) / 255) * 3, i = Math.min(2, Math.floor(t));
        [r, g, b] = GREENS[i].map((v, k) => v + (GREENS[i + 1][k] - v) * (t - i));
      }
      lut[c] = (255 << 24) | (Math.round(b) << 16) | (Math.round(g) << 8) | Math.round(r);
    }
  }

  onMount(() => {
    buildLut();
    const ctx = canvas.getContext("2d"), img = ctx.createImageData(W, H), out = new Uint32Array(img.data.buffer);
    let raf = 0, last = -1;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const f = M._rcade_frame?.();
      if (f === last) return;
      last = f;
      const p = M._rcade_memory_ptr(0x200 + machine);
      if (!p) return;
      const px = new Uint16Array(M.HEAPU8.buffer, p, PITCH * H);   // (the core's memory can move as it grows)
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) out[y * W + x] = lut[px[y * PITCH + x]];
      ctx.putImageData(img, 0, 0);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  });
</script>

<canvas bind:this={canvas} class="other" width={W} height={H} {style} aria-label="The other player's screen"></canvas>

<style>
  .other { position: fixed; z-index: 2; display: block; image-rendering: pixelated; pointer-events: none;
    border-radius: 6px; border: 2px solid rgba(255, 255, 255, 0.35); box-shadow: 0 10px 30px rgba(0, 0, 0, 0.6); background: #000; }
</style>
