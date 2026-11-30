<script>
  import { media } from "../lib/api.js";
  import { app, navigate } from "../lib/state.svelte.js";
  import { lobby, send, connectLobby } from "../lib/lobby.svelte.js";
  import GamePicker from "../components/GamePicker.svelte";
  import Avatar from "../components/Avatar.svelte";
  import Icon from "../components/Icon.svelte";

  connectLobby();
  let creating = $state(false);
  let picked = $state(null);
  let name = $state("");
  let max = $state(4);

  function create() {
    send("create", { game_id: picked.id, name: name.trim(), max });
    creating = false;
    picked = null;
  }
  function open(l) {
    if (lobby.current?.id === l.id) navigate(`/multiplayer/${l.id}`);
    else send("join", { id: l.id });
  }
</script>

<div class="page">
  <header>
    <div>
      <div class="eyebrow">Play together</div>
      <h1>Multiplayer</h1>
      <p class="muted">Create a lobby, pick a game and invite friends. The lobby creator runs the game as Player 1 and streams it to everyone else, who play as Player 2, 3 and 4.</p>
    </div>
    <div class="row">
      {#if lobby.current}
        <button class="btn" onclick={() => navigate(`/multiplayer/${lobby.current.id}`)}>Back to my lobby</button>
      {/if}
      <button class="btn primary" onclick={() => { creating = true; name = `${app.user?.username}'s lobby`; }}><Icon name="plus" /> Create lobby</button>
    </div>
  </header>

  {#if !lobby.connected}
    <div class="note muted">Connecting to the multiplayer server…</div>
  {/if}

  <div class="section-title">Open lobbies <span class="count">{lobby.lobbies.length}</span></div>
  <div class="lobbies">
    {#each lobby.lobbies as l (l.id)}
      <button class="lb" class:mine={lobby.current?.id === l.id} onclick={() => open(l)}>
        <div class="art">{#if l.game.cover}<img src={media(l.game.cover)} alt="" />{/if}</div>
        <div class="info">
          <div class="nm">{l.name}</div>
          <div class="gm">{l.game.title} <span class="muted">· {l.game.system_short}</span></div>
          <div class="pl">
            {#each l.players as p (p.id)}<Avatar avatar={p.avatar} name={p.name} size={26} />{/each}
            {#each Array(Math.max(0, l.max - l.players.length)) as _}<span class="slot"></span>{/each}
            <span class="muted small">{l.players.length}/{l.max}</span>
          </div>
        </div>
        <span class="st" class:playing={l.status === "playing"}>{l.status === "playing" ? "In game" : "Waiting"}</span>
      </button>
    {:else}
      <div class="empty">No lobbies yet. Create one and invite your friends!</div>
    {/each}
  </div>
</div>

{#if creating}
  <div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (creating = false)}>
    <div class="dialog card" data-nav-scope role="dialog" aria-label="Create lobby">
      <h2>Create a lobby</h2>
      {#if !picked}
        <p class="muted small">Pick the game you want to play. You can change it later from the lobby.</p>
        <GamePicker onpick={(g) => (picked = g)} />
      {:else}
        <div class="chosen">
          {#if picked.cover}<img src={media(picked.cover)} alt="" />{/if}
          <div class="grow"><b>{picked.title}</b><div class="muted small">{app.systems.find((s) => s.id === picked.system_id)?.name}</div></div>
          <button class="btn small" onclick={() => (picked = null)}>Change</button>
        </div>
        <label class="field"><span>Lobby name</span><input class="input" bind:value={name} maxlength="40" /></label>
        <label class="field"><span>Players</span>
          <select class="input" bind:value={max}>
            <option value={2}>2 players</option><option value={3}>3 players</option><option value={4}>4 players</option>
          </select></label>
        <div class="row"><span class="grow"></span>
          <button class="btn" onclick={() => (creating = false)}>Cancel</button>
          <button class="btn primary" data-autofocus onclick={create}>Create lobby</button>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  header { display: flex; justify-content: space-between; align-items: flex-end; gap: 1.5rem; flex-wrap: wrap; }
  .eyebrow { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  h1 { margin: 0.3rem 0; font-size: clamp(1.8rem, 4vw, 2.6rem); }
  header p { max-width: 70ch; margin: 0; line-height: 1.5; }
  .note { margin-top: 1rem; }
  .lobbies { display: grid; grid-template-columns: repeat(auto-fill, minmax(380px, 1fr)); gap: 0.9rem; }
  .lb { all: unset; box-sizing: border-box; cursor: pointer; display: flex; gap: 1rem; align-items: center; padding: 0.9rem; border-radius: 18px;
    background: var(--surface); border: 1px solid var(--line); transition: transform 0.15s, border-color 0.15s; position: relative; }
  .lb:hover, .lb:focus-visible, :global(.pad-mode) .lb:focus { transform: translateY(-2px); border-color: var(--accent); outline: none; }
  .lb.mine { border-color: var(--ok); }
  .art { width: 70px; height: 92px; border-radius: 10px; overflow: hidden; background: var(--surface-2); flex: none; }
  .art img { width: 100%; height: 100%; object-fit: cover; }
  .info { min-width: 0; flex: 1; display: grid; gap: 0.25rem; }
  .nm { font-weight: 700; font-size: 1.05rem; }
  .gm { font-size: 0.9rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pl { display: flex; gap: 0.3rem; align-items: center; margin-top: 0.3rem; }
  .slot { width: 26px; height: 26px; border-radius: 28%; border: 1px dashed var(--line); }
  .small { font-size: 0.8rem; margin-left: 0.3rem; }
  .st { position: absolute; top: 0.8rem; right: 0.9rem; font-size: 0.72rem; padding: 0.15rem 0.55rem; border-radius: 99px; background: var(--surface-2); color: var(--muted); }
  .st.playing { color: var(--ok); background: color-mix(in srgb, var(--ok) 15%, transparent); }
  .empty { padding: 3rem 1rem; text-align: center; color: var(--muted); grid-column: 1 / -1; }
  .overlay { position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 1.5rem; background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(6px); }
  .dialog { width: min(620px, 100%); display: grid; gap: 1rem; background: var(--surface-solid); }
  h2 { margin: 0; }
  .chosen { display: flex; gap: 1rem; align-items: center; padding: 0.7rem; border-radius: 12px; background: var(--surface); }
  .chosen img { width: 54px; border-radius: 6px; }
</style>
