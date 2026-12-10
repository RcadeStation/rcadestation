<script>
  // "Your turn!" cards for Pass the controller relays, shown with the lobby
  // invites (InviteCards puts them in its corner). Hidden while you're already playing your turn.
  import { media } from "../lib/api.js";
  import { app, navigate, route } from "../lib/state.svelte.js";
  import { relays, playRelay, dismissOffer, fmtLeft } from "../lib/relay.svelte.js";

  let now = $state(Date.now());
  $effect(() => { const t = setInterval(() => (now = Date.now()), 1000); return () => clearInterval(t); });
  // (not on that relay's own page, which has its own Play button)
  let shown = $derived(relays.offers.filter((o) => !o.hidden && !(app.playing && app.playing.relay === o.relay.id) && !(!app.playing && route.path === `/relay/${o.relay.id}`)));
  const left = (o) => o.expires_in - (now - o.at) / 1000;
</script>

<div class="relay-cards" data-nav-scope={shown.length && app.playing === null ? true : undefined}>
  {#each shown as o (o.turn)}
    <div class="card rc" class:grab={o.grab} role="alertdialog" aria-label={o.grab ? "Take the controller" : "Your turn in a relay"}>
      {#if o.relay.game?.cover}<img src={media(o.relay.game.cover)} alt="" />{/if}
      <div class="body">
        <div class="eyebrow">{o.grab ? "Pass the controller · up for grabs!" : "Pass the controller · your turn!"}</div>
        <div class="game">{o.relay.game?.title || o.relay.title}</div>
        <div class="muted small">{o.relay.title} · {o.relay.mode === "manual" ? "hand off when you're ready" : `${o.relay.turn_min} min turn`}</div>
        <div class="muted small">{o.grab ? `First to take it plays next. After ${fmtLeft(left(o))} it goes to the next in line.` : `Start within ${fmtLeft(left(o))} or you'll be skipped this round.`}</div>
        {#if app.playing}<div class="muted small">Playing will save and close your current game.</div>{/if}
        <div class="row">
          <button class="btn primary small" data-autofocus onclick={() => playRelay(o.relay.id)}>{o.grab ? "Take the controller" : "Play my turn"}</button>
          <button class="btn small" onclick={() => { dismissOffer(o.turn); if (!app.playing) navigate(`/relay/${o.relay.id}`); }}>Later</button>
        </div>
      </div>
    </div>
  {/each}
</div>

<style>
  .relay-cards { display: grid; gap: 0.7rem; }
  .relay-cards:empty { display: none; }
  .rc { display: flex; gap: 0.9rem; padding: 0.9rem; background: var(--surface-solid); border-color: color-mix(in srgb, var(--accent) 60%, transparent);
    box-shadow: 0 20px 60px -10px rgba(0,0,0,.8), 0 0 30px -8px var(--accent); animation: drop 0.3s cubic-bezier(.2,.9,.3,1.2); }
  @keyframes drop { from { transform: translateY(-16px); opacity: 0; } }
  img { width: 62px; height: 82px; object-fit: cover; border-radius: 8px; flex: none; }
  .body { display: grid; gap: 0.25rem; min-width: 0; }
  .eyebrow { font-size: 0.7rem; }
  .game { font-weight: 700; font-size: 1.05rem; line-height: 1.2; }
  .small { font-size: 0.78rem; }
  .row { margin-top: 0.4rem; }
</style>
