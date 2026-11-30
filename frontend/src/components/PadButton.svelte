<script>
  // A controller button badge drawn in the style of the connected pad.
  import { glyph } from "../lib/padstyle.js";
  let { btn, style = "xbox" } = $props();
  let g = $derived(glyph(btn, style));
</script>

<b class="pb" class:round={g.round} class:ps={style === "ps" && g.round} style:--c={g.color}>{g.text}</b>

<style>
  .pb {
    display: inline-grid; place-items: center; min-width: 22px; height: 22px; padding: 0 6px; border-radius: 6px;
    font-size: 0.7rem; font-weight: 700; line-height: 1; background: var(--surface-2); color: var(--text);
    border: 1px solid var(--line); white-space: nowrap;
  }
  .round { width: 22px; padding: 0; border-radius: 50%; background: var(--c, var(--surface-2)); color: #fff; border: 0; }
  /* PlayStation face buttons: coloured symbol on a dark disc */
  .round.ps { background: #1b1d2e; color: var(--c); font-size: 0.85rem; border: 1px solid color-mix(in srgb, var(--c) 45%, transparent); }
</style>
