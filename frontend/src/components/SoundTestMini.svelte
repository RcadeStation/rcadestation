<script>
  // Sound Test keeps playing while you browse: this small deck sits in the corner until you stop it.
  import { navigate } from "../lib/state.svelte.js";
  import { snd, current, toggle, next, stop } from "../lib/soundtest.svelte.js";
  import ChannelScopes from "./ChannelScopes.svelte";
  import Icon from "./Icon.svelte";
  let cur = $derived(current());
</script>

{#if cur}
  <div class="mini" role="region" aria-label="Sound Test">
    <button class="scope" onclick={() => navigate("/soundtest")} aria-label="Open Sound Test">
      {#if snd.voices && snd.scopes}<ChannelScopes compact />{:else}<Icon name="music" size={20} />{/if}
    </button>
    <button class="txt" onclick={() => navigate("/soundtest")}>
      <span class="s">{cur.song}</span><span class="g">{cur.game}</span>
    </button>
    <button class="b" onclick={toggle} aria-label={snd.playing ? "Pause" : "Play"}><Icon name={snd.playing ? "pause" : "play"} size={18} /></button>
    <button class="b" onclick={() => next()} aria-label="Next"><Icon name="next" size={18} /></button>
    <button class="b" onclick={stop} aria-label="Stop"><Icon name="close" size={16} /></button>
  </div>
{/if}

<style>
  :global([data-theme="sunset"]) .mini { --neon: #e47fdc; }   /* the same softer pink as Sound Test */
  .mini { position: fixed; right: 1rem; bottom: 1rem; z-index: 40; display: flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.45rem;
    width: min(380px, calc(100vw - 2rem)); box-sizing: border-box; border-radius: 12px; border: 1px solid color-mix(in srgb, var(--neon) 25%, transparent);
    background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(12px); color: color-mix(in srgb, var(--neon) 38%, var(--text));
    font-family: ui-monospace, "JetBrains Mono", Menlo, monospace; box-shadow: 0 10px 30px -12px rgba(0,0,0,0.7); }
  button { all: unset; cursor: pointer; }
  .scope { width: 84px; height: 40px; flex: none; display: grid; place-items: center; border-radius: 6px; background: color-mix(in srgb, var(--bg) 60%, black); }
  .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .s { color: var(--neon); font-weight: 700; font-size: 0.82rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .g { font-size: 0.7rem; opacity: 0.65; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .b { width: 34px; height: 34px; display: grid; place-items: center; border-radius: 8px; flex: none; }
  .b:hover, .b:focus-visible { background: color-mix(in srgb, var(--neon) 15%, transparent); color: var(--neon); }
  @media (max-width: 860px) { .mini { bottom: calc(var(--tab-h, 64px) + 0.6rem + env(safe-area-inset-bottom)); } }
</style>
