<script>
  // Incoming lobby invitations, shown above everything (even a running game).
  import { media } from "../lib/api.js";
  import { lobby, acceptInvite, declineInvite } from "../lib/lobby.svelte.js";
  import { app } from "../lib/state.svelte.js";
  import Avatar from "./Avatar.svelte";
  import RelayCards from "./RelayCards.svelte";
</script>

<div class="invites" data-nav-scope={lobby.invites.length && app.playing === null ? true : undefined}>
  {#each lobby.invites as inv (inv.id)}
    <div class="card inv" role="alertdialog" aria-label="Game invitation">
      {#if inv.lobby.game.cover}<img src={media(inv.lobby.game.cover)} alt="" />{/if}
      <div class="body">
        <div class="from"><Avatar avatar={inv.from.avatar} name={inv.from.name} size={22} /> <b>{inv.from.name}</b> invited you</div>
        <div class="game">{inv.lobby.game.title}</div>
        <div class="muted small">{inv.lobby.mode === "link" ? "Link cable · " : ""}{inv.lobby.game.system_short} · {inv.lobby.players.length}/{inv.lobby.max} players{inv.lobby.status === "playing" ? " · in progress" : ""}</div>
        {#if app.playing}<div class="muted small">Joining will save and close your current game.</div>{/if}
        <div class="row">
          <button class="btn primary small" data-autofocus onclick={() => acceptInvite(inv)}>Join</button>
          <button class="btn small" onclick={() => declineInvite(inv)}>Decline</button>
        </div>
      </div>
    </div>
  {/each}
  <RelayCards />
</div>

<style>
  .invites { position: fixed; top: 1.2rem; right: 1.2rem; z-index: 900; display: grid; gap: 0.7rem; width: min(380px, 92vw); }
  .inv { display: flex; gap: 0.9rem; padding: 0.9rem; background: var(--surface-solid); border-color: color-mix(in srgb, var(--accent-2) 55%, transparent);
    box-shadow: 0 20px 60px -10px rgba(0,0,0,.8), 0 0 30px -8px var(--accent-2); animation: drop 0.3s cubic-bezier(.2,.9,.3,1.2); }
  @keyframes drop { from { transform: translateY(-16px); opacity: 0; } }
  img { width: 62px; height: 82px; object-fit: cover; border-radius: 8px; flex: none; }
  .body { display: grid; gap: 0.25rem; min-width: 0; }
  .from { display: flex; gap: 0.4rem; align-items: center; font-size: 0.85rem; }
  .game { font-weight: 700; font-size: 1.05rem; line-height: 1.2; }
  .small { font-size: 0.78rem; }
  .row { margin-top: 0.4rem; }
</style>
