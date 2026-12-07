<script>
  // Lobby chat shown over the game (bottom-left), plus a sender used by the
  // in-game menu's quick chat. Messages arrive from the site page via postMessage.
  import { onMount } from "svelte";
  import Avatar from "../components/Avatar.svelte";

  // big: spectators' messages to the player being watched, as a stream-style
  // chat overlay in the lower right (large outlined text, no box, short-lived;
  // the site page also plays a soft chime)
  let { myId = null, big = false } = $props();
  let items = $state([]);
  // a steady bright colour per person, like stream chat names
  const NAME_COLORS = ["#ff6b6b", "#ffb347", "#ffe066", "#7ee081", "#4dd4ff", "#7aa2ff", "#c792ff", "#ff7ad9", "#5ff0c4", "#ff9f80"];
  const nameColor = (id) => NAME_COLORS[Math.abs(Number(id) || 0) % NAME_COLORS.length];

  onMount(() => {
    const onMsg = (e) => {
      if (e.origin !== location.origin || e.data?.type !== "rcade:chat") return;
      const m = e.data.msg;
      items = [...items, { ...m, key: m.id }].slice(-4);
      items = items.slice(big ? -5 : -4);
      setTimeout(() => (items = items.filter((x) => x.key !== m.id)), big ? 4500 : 7000);
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  });
</script>

<div class="stack" class:big aria-live="polite">
  {#each items as m (m.key)}
    {#if big}
      <div class="line" class:sys={!m.user}>{#if m.user}<b style:color={nameColor(m.user.id)}>{m.user.name}</b>{": "}{/if}{m.text}</div>
    {:else}
    <div class="chatpop" class:sys={!m.user} class:mine={m.user?.id === myId}>
      {#if m.user}<Avatar avatar={m.user.avatar} name={m.user.name} size={big ? 40 : 26} />{/if}
      <div class="body">{#if m.user}<b>{m.user.name}</b>{/if} {m.text}</div>
    </div>
    {/if}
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
  /* spectators' messages to the player: stream-style overlay, lower right */
  .stack.big { left: auto; right: 1.6rem; bottom: 1.4rem; max-width: min(720px, 60vw); justify-items: end; gap: 0.3rem; }
  .line { font-size: 1.85rem; font-weight: 600; line-height: 1.25; color: #fff; text-align: right; overflow-wrap: anywhere;
    text-shadow: 0 0 3px #000, 0 0 3px #000, 0 2px 6px rgba(0,0,0,0.9), 1px 1px 0 #000, -1px -1px 0 #000, 1px -1px 0 #000, -1px 1px 0 #000;
    animation: in 0.2s ease, out 0.4s ease 4.1s forwards; }
  .line b { font-weight: 800; }
  .line.sys { font-size: 1.3rem; color: #d8dbf5; }
  @keyframes in { from { transform: translateY(10px); opacity: 0; } }
  @keyframes out { to { opacity: 0; transform: translateY(-6px); } }
</style>
