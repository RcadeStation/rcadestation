<script>
  // The watch page's TV: Mega Bezel's generated bezel and frame with live
  // screen reflections (lib/megabezel.js, a WebGL2 port of HyperspaceMadness's
  // GPL-3.0 shader), drawn over the parent box (position: relative, aspect
  // BEZEL.box) whose game frame sits in the picture opening. The frame itself
  // is never moved, so going full screen doesn't restart the game.
  //
  // The picture comes from the player frame: the emulator's canvas (already
  // through the watch view's CRT shader) is captured as a video stream, which
  // works with WebGL without preserveDrawingBuffer.
  import { onMount } from "svelte";
  import { createMegaBezel } from "../lib/megabezel.js";

  /** @type {{ frame: HTMLIFrameElement | undefined }} */
  let { frame } = $props();

  let box = $state();
  let canvas = $state();
  let fallback = $state(false);

  onMount(() => {
    let mb = null;
    try { mb = createMegaBezel(canvas); } catch (e) { console.warn(e); }
    if (!mb) { fallback = true; return; }
    let video = null, stream = null, raf = 0, lastFull = -1e9, alive = true, fresh = false, sized = true;

    function size() {
      const r = box.getBoundingClientRect();
      const dpr = Math.min(1.5, window.devicePixelRatio || 1);
      canvas.width = Math.max(2, Math.round(r.width * dpr));
      canvas.height = Math.max(2, Math.round(r.height * dpr));
      sized = true;
    }

    // find the emulator's canvas in the player frame and stream it; every new
    // video frame is shown on the next display frame
    function attach() {
      if (video) return;
      const cv = frame?.contentWindow?.EJS_emulator?.canvas;
      if (!cv || !cv.captureStream || !cv.width) return;
      try {
        stream = cv.captureStream();       // a frame whenever the game draws one
        video = Object.assign(document.createElement("video"), { muted: true, playsInline: true, srcObject: stream });
        if (video.requestVideoFrameCallback) {
          const onFrame = () => { fresh = true; if (alive) video.requestVideoFrameCallback(onFrame); };
          video.requestVideoFrameCallback(onFrame);
        }
        video.play().catch(() => {});
      } catch { video = null; }
    }

    function loop(t) {
      if (!alive) return;
      raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      attach();
      const live = video && video.readyState >= 2 && video.videoWidth > 0;
      if (live && !video.requestVideoFrameCallback) fresh = true;
      // the heavy reflection passes at ~30 fps; the picture on every new frame
      const full = sized || t - lastFull >= 33;
      if (!(live && fresh) && !full) return;
      if (full) lastFull = t;
      mb.render(live && fresh ? video : null, full);
      fresh = false; sized = false;
    }

    size();
    const ro = new ResizeObserver(size); ro.observe(box);
    raf = requestAnimationFrame(loop);
    return () => {
      alive = false; cancelAnimationFrame(raf); ro.disconnect();
      stream?.getTracks().forEach((tr) => tr.stop());
      mb.destroy();
    };
  });
</script>

<div class="tv" class:fallback bind:this={box} aria-hidden="true"><canvas bind:this={canvas}></canvas></div>

<style>
  .tv { position: absolute; inset: 0; pointer-events: none; z-index: 2; }
  .tv canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
  /* no WebGL2: a plain black set */
  .tv.fallback { inset: 2.5%; border-radius: 3%; box-shadow: 0 0 0 999px transparent, inset 0 0 0 4.5vmin #111, 0 20px 50px rgba(0,0,0,.6); }
</style>
