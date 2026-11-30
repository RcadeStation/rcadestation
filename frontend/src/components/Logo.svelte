<script>
  // RcadeStation logo: the chrome R with neon "CADE" (from the Canva design).
  // The image includes a wide margin so the neon glow fades out softly; the
  // negative margins below cancel it, so layout is sized by the letters themselves.
  //   height: letter height in px     fill: letters span the container's width
  let { height = 64, fill = false } = $props();

  // geometry of /logo-full.png: letters are 723×1059 inside a 1123×1459 crop
  const LX = 723 / 1123, LY = 1059 / 1459, ASPECT = 1123 / 1459;
  let imgH = $derived(height / LY);
  let imgW = $derived(imgH * ASPECT);
</script>

{#if fill}
  <span class="fillbox"><img class="logo" src="/logo-full.png" alt="RcadeStation" /></span>
{:else}
  <img class="logo" src="/logo-full.png" alt="RcadeStation"
    style:height={`${imgH}px`}
    style:margin={`${-(imgH - height) / 2}px ${-(imgW - imgW * LX) / 2}px`} />
{/if}

<style>
  .logo { display: block; width: auto; pointer-events: none; position: relative; }
  .fillbox { display: block; }
  /* letters fill 100% of the width: the image is 1/0.6438 = 155.3% wide */
  .fillbox .logo { width: 155.33%; height: auto; margin: -27.6% -27.66% -27.6%; }
</style>
