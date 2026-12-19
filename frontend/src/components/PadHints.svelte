<script>
  // Bottom legend shown while a controller is connected; matches the pad's style.
  import { app } from "../lib/state.svelte.js";
  import PadButton from "./PadButton.svelte";
  import { menuKeys } from "../lib/padstyle.js";
  let st = $derived(app.padStyle);
</script>

<div class="hints" aria-hidden="true">
  <span>{#each menuKeys(st).ok as k}<PadButton btn={k} style={st} />{/each} Select</span>
  <span><PadButton btn={menuKeys(st).back} style={st} /> Back</span>
  {#if app.sheet === null}
    <span><PadButton btn="north" style={st} /> Favorite</span>
    <span><PadButton btn="start" style={st} /> Play</span>
    <span><PadButton btn="west" style={st} /> Search</span>
    <span><PadButton btn="lb" style={st} /><PadButton btn="rb" style={st} /> Systems</span>
  {/if}
</div>

<style>
  .hints {
    position: fixed; right: 1.2rem; bottom: 1rem; z-index: 50; display: flex; gap: 1.1rem; align-items: center;
    padding: 0.5rem 1rem; border-radius: 999px; font-size: 0.82rem; color: var(--muted);
    background: color-mix(in srgb, var(--bg) 80%, transparent); border: 1px solid var(--line); backdrop-filter: blur(12px);
  }
  span { display: flex; gap: 0.35rem; align-items: center; }
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) { .hints { display: none; } }
</style>
