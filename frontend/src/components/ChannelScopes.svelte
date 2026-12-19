<script>
  // Sound Test's channel scopes: one phosphor oscilloscope per sound-chip voice, drawn from the
  // waveforms the audio thread sends (~30 a second). Click a channel to mute it, double-click
  // (or long-press) to hear it alone. Colours follow the theme's neon.
  import { snd, scope, muteVoice, soloVoice, voiceTag } from "../lib/soundtest.svelte.js";

  let { compact = false } = $props();
  let canvas = $state();
  let wrap = $state();
  let raf = 0;
  let neon = "#39ff7a", dim = "rgba(57,255,122,0.25)", labelCol = "#9dffb9";
  let press = 0;

  // Canvas colours must be plain rgb(): let the browser resolve color-mix() for us.
  function resolve(css) {
    const el = document.createElement("span");
    el.style.color = css; el.style.display = "none";
    document.body.appendChild(el);
    const c = getComputedStyle(el).color;
    el.remove();
    return c || css;
  }

  function readColours() {
    const cs = getComputedStyle(wrap || document.documentElement);
    neon = cs.getPropertyValue("--neon").trim() || neon;
    dim = resolve(`color-mix(in srgb, ${neon} 22%, transparent)`);
    labelCol = resolve(`color-mix(in srgb, ${neon} 45%, ${cs.getPropertyValue("--text").trim() || "#fff"})`);
  }

  // up to 8 across: arcade chips have many channels (Out Run: 8 FM + 16 PCM = 3 rows of 8)
  function cols(v) { return compact ? Math.min(v, 12) : v <= 4 ? v : v <= 6 ? 3 : v <= 8 ? 4 : 8; }

  function draw() {
    raf = requestAnimationFrame(draw);
    if (!canvas) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); readColours();
    }
    const g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const V = snd.voices;
    if (!V) return;
    const C = cols(V), R = Math.ceil(V / C);
    const cw = w / C, ch = h / R;
    const fresh = scope.data && scope.voices === V && performance.now() - scope.t < 500;
    for (let v = 0; v < V; v++) {
      const x0 = (v % C) * cw, y0 = Math.floor(v / C) * ch;
      const muted = snd.mask & (1 << v);
      // frame + centre line
      g.strokeStyle = dim; g.lineWidth = 1;
      g.strokeRect(x0 + 3.5, y0 + 3.5, cw - 7, ch - 7);
      g.setLineDash([2, 4]);
      g.beginPath(); g.moveTo(x0 + 6, y0 + ch / 2); g.lineTo(x0 + cw - 6, y0 + ch / 2); g.stroke();
      g.setLineDash([]);
      // label
      if (!compact) {
        g.font = `600 ${V > 8 ? 9 : 11}px ui-monospace, 'JetBrains Mono', Menlo, monospace`;
        g.fillStyle = muted ? dim : labelCol;
        const lx = x0 + (V > 8 ? 7 : 10), ly = y0 + (V > 8 ? 14 : 18);
        const tag = voiceTag(snd.names[v], v) + (muted ? (V > 8 ? " ×" : " [MUTE]") : "");
        g.fillText(tag, lx, ly);
      }
      if (!fresh || muted) continue;
      // trigger on a rising zero crossing so the wave stands still
      const n = scope.n, d = scope.data, off = v * n;
      let start = 0;
      for (let i = 1; i < n / 2; i++) if (d[off + i - 1] <= 0 && d[off + i] > 0) { start = i; break; }
      const span = n / 2;
      let peak = 0.02;
      for (let i = 0; i < span; i++) { const a = Math.abs(d[off + start + i]); if (a > peak) peak = a; }
      const k = ((ch - 16) / 2) / Math.max(peak, 0.12);
      g.strokeStyle = neon; g.lineWidth = compact ? 1.25 : 1.6;
      g.shadowColor = neon; g.shadowBlur = compact ? 2 : 4;
      g.globalAlpha = 0.85;
      g.beginPath();
      for (let i = 0; i < span; i++) {
        const x = x0 + 6 + (i / (span - 1)) * (cw - 12);
        const y = y0 + ch / 2 - d[off + start + i] * k;
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke();
      g.shadowBlur = 0; g.globalAlpha = 1;
    }
  }

  function voiceAt(e) {
    const r = canvas.getBoundingClientRect();
    const V = snd.voices, C = cols(V), R = Math.ceil(V / C);
    const c = Math.floor(((e.clientX - r.left) / r.width) * C), row = Math.floor(((e.clientY - r.top) / r.height) * R);
    const v = row * C + c;
    return v < V ? v : -1;
  }

  function down(e) {
    if (compact) return;
    const v = voiceAt(e);
    if (v < 0) return;
    press = setTimeout(() => { press = -1; soloVoice(v); }, 450);
  }
  function up(e) {
    if (compact) return;
    if (press === -1) { press = 0; return; }
    clearTimeout(press); press = 0;
    const v = voiceAt(e);
    if (v >= 0) muteVoice(v);
  }
  function dbl(e) {
    if (compact) return;
    const v = voiceAt(e);
    if (v >= 0) soloVoice(v);   // the two clicks already muted and unmuted it
  }

  $effect(() => {
    readColours();
    raf = requestAnimationFrame(draw);
    const mo = new MutationObserver(readColours);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
    return () => { cancelAnimationFrame(raf); mo.disconnect(); };
  });
</script>

<div class="scopes" class:compact bind:this={wrap}>
  <canvas bind:this={canvas} onpointerdown={down} onpointerup={up} ondblclick={dbl}
    aria-label="Sound chip channels: select one to mute it, hold to hear it alone"></canvas>
  {#if !compact && snd.voices && !snd.scopes}
    <div class="off">CHANNEL SCOPES OFF</div>
  {/if}
</div>

<style>
  .scopes { position: relative; width: 100%; height: 100%; }
  canvas { width: 100%; height: 100%; display: block; cursor: pointer; touch-action: manipulation; }
  .compact canvas { cursor: default; }
  .off { position: absolute; inset: 0; display: grid; place-items: center; color: var(--muted); font: 600 0.8rem ui-monospace, monospace; letter-spacing: 0.2em; pointer-events: none; }
</style>
