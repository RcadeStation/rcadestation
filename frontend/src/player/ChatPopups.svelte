<script>
  // Lobby chat shown over the game (bottom-left), plus a sender used by the
  // in-game menu's quick chat. Messages arrive from the site page via postMessage.
  import { onMount } from "svelte";
  import Avatar from "../components/Avatar.svelte";

  let { myId = null } = $props();
  let items = $state([]);

  onMount(() => {
    const onMsg = (e) => {
      if (e.origin !== location.origin || e.data?.type !== "rcade:chat") return;
      const m = e.data.msg;
      items = [...items, { ...m, key: m.id }].slice(-4);
      setTimeout(() => (items = items.filter((x) => x.key !== m.id)), 7000);
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  });
</script>

<div class="stack" aria-live="polite">
  {#each items as m (m.key)}
    <div class="chatpop" class:sys={!m.user} class:mine={m.user?.id === myId}>
      {#if m.user}<Avatar avatar={m.user.avatar} name={m.user.name} size={26} />{/if}
      <div class="body">{#if m.user}<b>{m.user.name}</b>{/if} {m.text}</div>
    </div>
  {/each}
</div>

<style>
  .stack { position: fixed; left: 1.2rem; bottom: 1.2rem; z-index: 35; display: grid; gap: 0.45rem; max-width: min(460px, 80vw); pointer-events: none; }
  .chatpop { display: flex; gap: 0.55rem; align-items: center; padding: 0.45rem 0.8rem 0.45rem 0.45rem; border-radius: 14px;
    background: rgba(8, 7, 24, 0.78); border: 1px solid rgba(255,255,255,0.1); backdrop-filter: blur(8px); color: #fff; font-size: 0.92rem;
    animation: in 0.25s ease, out 0.4s ease 6.6s forwards; }
  .chatpop.sys { padding-left: 0.8rem; color: #c9cbe6; font-size: 0.82rem; }
  .chatpop.mine { border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
  b { color: var(--sky); margin-right: 0.25rem; }
  @keyframes in { from { transform: translateY(10px); opacity: 0; } }
  @keyframes out { to { opacity: 0; transform: translateY(-6px); } }
</style>
