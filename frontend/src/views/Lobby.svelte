<script>
  import { tick } from "svelte";
  import { media } from "../lib/api.js";
  import { app, navigate } from "../lib/state.svelte.js";
  import { lobby, send, connectLobby, linkSystems } from "../lib/lobby.svelte.js";
  import Avatar from "../components/Avatar.svelte";
  import GamePicker from "../components/GamePicker.svelte";
  import Icon from "../components/Icon.svelte";

  let { id } = $props();
  connectLobby();

  let l = $derived(lobby.current && lobby.current.id === id ? lobby.current : null);
  let me = $derived(l?.players.find((p) => p.id === app.user?.id));
  let link = $derived(l?.mode === "link");      // two Game Boys on a cable: each player has their own game
  let isHost = $derived(l && l.host_id === app.user?.id);
  let hero = $derived((link && me?.game) || l?.game);
  let others = $derived(l ? l.players.filter((p) => p.id !== l.host_id) : []);
  let allReady = $derived(others.length > 0 && others.every((p) => p.ready));
  let slots = $derived(l ? Array.from({ length: l.max }, (_, i) => l.players.find((p) => p.slot === i) || null) : []);

  let text = $state("");
  let chatBox;
  let changing = $state(false);

  // not a member (e.g. opened a link): join it
  $effect(() => {
    if (lobby.connected && !l && lobby.lobbies.some((x) => x.id === id) && lobby.current?.id !== id) send("join", { id });
  });

  $effect(() => {
    lobby.chat.length;
    tick().then(() => chatBox && (chatBox.scrollTop = chatBox.scrollHeight));
  });

  function say(e) {
    e.preventDefault();
    if (!text.trim()) return;
    send("chat", { text });
    text = "";
  }
  const time = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  // LAN Play: where each system's players meet, once their games run
  const LAN_HINT = {
    psp: "In the game, pick its ad hoc (local wireless) multiplayer.",
    nds: "In the game, pick its DS wireless play.",
    dc: "Everyone goes online through DCNet (nothing to set up) and meets in the game's online mode.",
    xbox: "In the game, pick System Link.",
    gc: "In the game, pick its LAN mode.",
    ps2: "In the game, pick its LAN mode (its network settings: automatic, the first time).",
    ps3: "Everyone goes online through RPCN (the app's Settings → Online play) and meets in the game's online mode.",
    wiiu: "Everyone goes online through Pretendo (the app's Settings → Online play) and meets in the game's online mode.",
    switch: "In Eden: Multiplayer → Direct Connect → Connect (already filled in) → OK, then the game's local wireless play.",
  };
</script>

{#if !l}
  <div class="page">
    <div class="empty">
      {#if lobby.connected && !lobby.lobbies.some((x) => x.id === id)}
        This lobby has closed. <button class="btn small" onclick={() => navigate("/multiplayer")}>Back to lobbies</button>
      {:else}
        <div class="spinner" style="margin:auto"></div>
      {/if}
    </div>
  </div>
{:else}
  <div class="page lobby">
    <section class="hero" style:--snap={hero?.snap ? `url(${media(hero.snap)})` : "none"}>
      <div class="hero-in">
        {#if hero?.cover}<img class="cover" src={media(hero.cover)} alt="" />{/if}
        <div class="grow">
          <div class="eyebrow">{l.name}</div>
          <h1>{(link && me?.game?.title) || l.game.title}</h1>
          <div class="muted">{link ? "Link cable · " : l.mode === "lan" ? "LAN Play · " : ""}{(link && me?.game?.system) || l.game.system} · {l.players.length}/{l.max} players · <span class:live={l.status === "playing"}>{l.status === "playing" ? "Game in progress" : "Waiting for players"}</span></div>
          {#if l.mode === "lan" && LAN_HINT[l.game.system_id]}<div class="lan-hint"><Icon name="wifi" /> {LAN_HINT[l.game.system_id]}</div>{/if}
          <div class="row actions">
            {#if isHost}
              <button class="btn primary big" data-autofocus disabled={!allReady && others.length > 0 || others.length === 0} onclick={() => send("start")}>
                <Icon name="play" /> {l.status === "playing" ? "Restart for everyone" : "Start game"}
              </button>
              <button class="btn" disabled={link && l.status === "playing"} onclick={() => (changing = true)}>{link ? "Change my game" : "Change game"}</button>
            {:else}
              <button class="btn big" class:primary={!me?.ready} data-autofocus onclick={() => send("ready", { v: !me?.ready })}>
                <Icon name="check" /> {me?.ready ? "Not ready" : "Ready up"}
              </button>
              {#if link}
                <button class="btn" disabled={l.status === "playing"} onclick={() => (changing = true)}>Change my game</button>
              {:else if l.status === "playing"}
                <button class="btn" onclick={() => app.playing = { id: l.game.id, fresh: true, netplay: { lobby: l.id, role: "guest", slot: me.slot, host: l.host_id } }}>Rejoin game</button>
              {/if}
            {/if}
            <button class="btn danger" onclick={() => { send("leave"); navigate("/multiplayer"); }}><Icon name="exit" /> Leave</button>
          </div>
          {#if isHost && others.length === 0}<div class="hint muted">Waiting for someone to join. Friends can find this lobby under Multiplayer.</div>
          {:else if isHost && !allReady}<div class="hint muted">The game can start when everyone is ready.</div>{/if}
        </div>
      </div>
    </section>

    <div class="cols">
      <section class="players">
        <div class="section-title">Players</div>
        {#each slots as p, i}
          <div class="slot" class:empty-slot={!p} class:ready={p?.ready || (p && p.id === l.host_id)} class:off={p && !p.online}>
            <div class="port">P{i + 1}</div>
            {#if link && p?.game?.cover}<img class="pcover" src={media(p.game.cover)} alt="" />{/if}
            {#if p}
              <Avatar avatar={p.avatar} name={p.name} size={46} ring={p.id === app.user?.id} />
              <div class="grow">
                <div class="pname">{p.name} {#if p.id === l.host_id}<span class="crown" title="Host">♛ Host</span>{/if}</div>
                {#if link && p.game}<div class="pgame">{p.game.title} <span class="muted">· {p.game.system_short}</span></div>{/if}
                <div class="pstat">
                  <span class="dot"></span>
                  {#if !p.online}Reconnecting…{:else if p.id === l.host_id}Ready (host){:else if p.ready}Ready{:else}Not ready{/if}
                </div>
              </div>
              {#if isHost && p.id !== app.user.id}
                <button class="btn small" onclick={() => send("kick", { user_id: p.id })} title="Remove from lobby">Remove</button>
              {/if}
            {:else if !isHost && l.status === "waiting" && !link}
              <button class="take" onclick={() => send("slot", { slot: i })}>Open: take controller {i + 1}</button>
            {:else}
              <div class="ghost">{link ? "Open: second Game Boy" : `Open: controller ${i + 1}`}</div>
            {/if}
          </div>
        {/each}
      </section>

      <section class="chat card">
        <div class="section-title" style="margin-top:0">Chat</div>
        <div class="msgs" bind:this={chatBox}>
          {#each lobby.chat as m (m.id)}
            {#if m.user}
              <div class="msg" class:mine={m.user.id === app.user?.id}>
                <Avatar avatar={m.user.avatar} name={m.user.name} size={28} />
                <div class="bubble"><div class="who">{m.user.name} <span>{time(m.at)}</span></div>{m.text}</div>
              </div>
            {:else}
              <div class="sys">{m.text}</div>
            {/if}
          {/each}
        </div>
        <form class="say" onsubmit={say}>
          <input class="input" placeholder="Say something…" bind:value={text} maxlength="500" />
          <button class="btn primary">Send</button>
        </form>
      </section>
    </div>
  </div>

  {#if changing}
    <div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (changing = false)}>
      <div class="dialog card" data-nav-scope>
        <h2>{link ? "Pick your game" : "Change game"}</h2>
        <GamePicker twoPlayer={link} systems={link ? linkSystems(isHost ? null : l.game.system_id) : null} initialSystem={(link && me?.game?.system_id) || l.game.system_id} onpick={(g) => { send("game", { game_id: g.id }); changing = false; }} />
        <div class="row"><span class="grow"></span><button class="btn" onclick={() => (changing = false)}>Cancel</button></div>
      </div>
    </div>
  {/if}
{/if}

<style>
  .hero { position: relative; border-radius: 24px; overflow: hidden; border: 1px solid var(--line);
    background-image: linear-gradient(90deg, var(--bg) 20%, color-mix(in srgb, var(--bg) 55%, transparent)), var(--snap);
    background-size: cover; background-position: center; background-repeat: no-repeat; background-origin: border-box; }
  .hero-in { display: flex; gap: 2rem; align-items: center; padding: 2rem; }
  .cover { width: 160px; border-radius: 12px; box-shadow: 0 25px 60px -10px rgba(0,0,0,.8); }
  .eyebrow { font-size: 0.75rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  h1 { margin: 0.3rem 0; font-size: clamp(1.6rem, 3.5vw, 2.5rem); line-height: 1.05; }
  .live { color: var(--ok); }
  .actions { margin-top: 1.3rem; }
  .big { font-size: 1.05rem; padding: 0.8em 1.6em; }
  .hint { margin-top: 0.7rem; font-size: 0.88rem; }
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) minmax(320px, 0.85fr); gap: 1.5rem; align-items: start; }
  .slot { display: flex; gap: 0.9rem; align-items: center; padding: 0.8rem 1rem; border-radius: 16px; background: var(--surface); border: 1px solid var(--line); margin-bottom: 0.6rem; }
  .slot.ready { border-color: color-mix(in srgb, var(--ok) 55%, transparent); }
  .slot.off { opacity: 0.6; }
  .port { width: 34px; font-weight: 800; color: var(--muted); font-size: 0.9rem; }
  .pname { font-weight: 700; display: flex; gap: 0.5rem; align-items: center; }
  .crown { font-size: 0.72rem; color: #f5c84c; font-weight: 600; }
  .pgame { font-size: 0.86rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .slot .grow { min-width: 0; }
  .pcover { width: 34px; height: 44px; object-fit: contain; border-radius: 4px; flex: none; }
  .pstat { display: flex; align-items: center; gap: 0.4rem; font-size: 0.85rem; color: var(--muted); }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--warn); box-shadow: 0 0 8px var(--warn); }
  .ready .dot { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
  .off .dot { background: var(--muted); box-shadow: none; }
  .ready .pstat { color: var(--ok); }
  .empty-slot { border-style: dashed; background: transparent; }
  .ghost { color: var(--muted); font-size: 0.9rem; }
  .take { all: unset; cursor: pointer; flex: 1; color: var(--sky); font-size: 0.9rem; font-weight: 600; padding: 0.4rem 0; }
  .take:hover, .take:focus-visible, :global(.pad-mode) .take:focus { text-decoration: underline; outline: none; }
  .chat { display: flex; flex-direction: column; height: min(560px, 70vh); padding: 1.1rem; }
  .msgs { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 0.7rem; padding-right: 4px; }
  .msg { display: flex; gap: 0.6rem; align-items: flex-start; }
  .bubble { background: var(--surface-2); padding: 0.5rem 0.75rem; border-radius: 4px 14px 14px 14px; max-width: 85%; word-wrap: break-word; line-height: 1.4; }
  .msg.mine .bubble { background: color-mix(in srgb, var(--accent) 25%, transparent); }
  .who { font-size: 0.75rem; font-weight: 700; color: var(--sky); margin-bottom: 2px; }
  .who span { font-weight: 400; color: var(--muted); margin-left: 0.3rem; }
  .sys { text-align: center; font-size: 0.78rem; color: var(--muted); }
  .say { display: flex; gap: 0.5rem; margin-top: 0.8rem; }
  .empty { padding: 4rem 1rem; text-align: center; color: var(--muted); }
  .overlay { position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 1.5rem; background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(6px); }
  .dialog { width: min(620px, 100%); display: grid; gap: 1rem; background: var(--surface-solid); }
  h2 { margin: 0; }
  @media (max-width: 1000px) { .cols { grid-template-columns: 1fr; } .cover { width: 110px; } }
  .lan-hint { margin-top: 8px; color: var(--muted); font-size: .9rem; display: flex; gap: 6px; align-items: center; }
</style>
