<script>
  // Quick chat for the in-game menus: one-tap phrases (controller friendly) and a text box.
  let { onsend } = $props();
  const PHRASES = ["GG!", "Nice!", "Wait up!", "Let's go!", "Help me!", "Ready?", "One more!", "brb"];
  let text = $state("");
  function send(t) {
    t = (t || "").trim();
    if (!t) return;
    window.parent.postMessage({ type: "rcade:chat-send", text: t }, location.origin);
    onsend?.(t);
    text = "";
  }
</script>

<div class="qc">
  <div class="lbl">Quick chat</div>
  <div class="ph">
    {#each PHRASES as p}<button class="btn small" onclick={() => send(p)}>{p}</button>{/each}
  </div>
  <form class="row" onsubmit={(e) => { e.preventDefault(); send(text); }}>
    <input class="input" placeholder="Type a message…" bind:value={text} maxlength="300" onkeydown={(e) => e.stopPropagation()} />
    <button class="btn small primary">Send</button>
  </form>
</div>

<style>
  .qc { display: grid; gap: 0.5rem; padding: 0.6rem 0.2rem 0.2rem; border-top: 1px solid var(--line); }
  .lbl { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }
  .ph { display: flex; flex-wrap: wrap; gap: 0.35rem; }
  .row { display: flex; gap: 0.4rem; }
  .input { padding: 0.5em 0.8em; }
</style>
