<script>
  import { parseAvatar, critterCells } from "../lib/avatars.js";
  let { avatar = null, name = "", size = 32, ring = false } = $props();
  let a = $derived(parseAvatar(avatar));
  let cells = $derived(a?.kind === "inv" ? critterCells(a.id) : []);
</script>

<span class="av" class:ring style:width={`${size}px`} style:height={`${size}px`} style:--c={a?.color || "var(--accent)"} title={name}>
  {#if a?.kind === "inv"}
    <svg viewBox="-2 -2 12 12" width="100%" height="100%" aria-hidden="true" shape-rendering="crispEdges">
      {#each cells as [x, y]}<rect {x} {y} width="1.02" height="1.02" fill="var(--c)" />{/each}
    </svg>
  {:else if a?.kind === "img"}
    <img class="photo" src={a.url} alt="" loading="lazy" />
  {:else if a?.kind === "pad"}
    <span class="pad" style:--icon={`url(/sys-icons/${a.id}.png)`}></span>
  {:else}
    <span class="letter" style:font-size={`${size * 0.45}px`}>{(name || "?")[0]?.toUpperCase()}</span>
  {/if}
</span>

<style>
  .av {
    display: inline-grid; place-items: center; flex: none; border-radius: 28%; overflow: hidden;
    background: radial-gradient(circle at 30% 25%, color-mix(in srgb, var(--c) 30%, #15132e), #0d0b20 75%);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 40%, transparent);
  }
  .ring { box-shadow: 0 0 0 2px var(--c), 0 0 16px -2px var(--c); }
  .pad { width: 70%; height: 70%; background: var(--c); -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  .photo { width: 100%; height: 100%; object-fit: cover; }
  .letter { font-weight: 800; color: #fff; }
  svg { filter: drop-shadow(0 0 3px color-mix(in srgb, var(--c) 60%, transparent)); }
</style>
