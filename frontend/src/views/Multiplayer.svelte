<script>
  // Play together: one Create button for every game mode, and one list of
  // open games (live lobbies and relays that stay open between sessions).
  import { media, api } from "../lib/api.js";
  import { app, navigate, toast } from "../lib/state.svelte.js";
  import { lobby, send, connectLobby, linkSystems, lanSystems, canLan } from "../lib/lobby.svelte.js";
  import GamePicker from "../components/GamePicker.svelte";
  import Avatar from "../components/Avatar.svelte";
  import Icon from "../components/Icon.svelte";
  import { relays, loadRelays, TURN_MINUTES, WINDOWS, GAME_MODES, fmtLeft } from "../lib/relay.svelte.js";

  connectLobby();
  loadRelays();

  // the Create dialog: mode → game → options
  let dlg = $state(null);
  function startCreate() {
    dlg = { mode: null, game: null, name: `${app.user?.username}'s lobby`, max: 4,
            title: "", turns: "timed", next_rule: "queue", turn_min: 15, window_min: 60 };
  }
  function pickGame(g) {
    dlg.game = g;
    dlg.title = `${g.title} couch session`;
  }
  async function create() {
    if (dlg.mode !== "relay") {
      send("create", { mode: dlg.mode, game_id: dlg.game.id, name: dlg.name.trim(), max: dlg.max });
      dlg = null;
      return;
    }
    try {
      const r = await api.post("/api/relays", { game_id: dlg.game.id, title: dlg.title.trim(), mode: dlg.turns, next_rule: dlg.next_rule,
        turn_min: dlg.turn_min, window_min: dlg.window_min });
      dlg = null;
      loadRelays();
      navigate(`/relay/${r.id}`);
    } catch (e) { toast(e.message, "error"); }
  }
  let modeInfo = $derived(dlg?.mode ? GAME_MODES.find((m) => m.id === dlg.mode) : null);

  function open(l) {
    if (lobby.current?.id === l.id) navigate(`/multiplayer/${l.id}`);
    else send("join", { id: l.id });
  }
  let active = $derived(relays.list.filter((r) => r.status === "active"));
  let total = $derived(lobby.lobbies.length + active.length);
</script>

<div class="page">
  <header>
    <div>
      <div class="eyebrow">Play together</div>
      <h1>Multiplayer</h1>
      <p class="muted">Start a game with friends: play at the same time in a lobby, or beat a game together by passing the controller. Pick a game mode when you create one.</p>
    </div>
    <div class="row">
      {#if lobby.current}
        <button class="btn" onclick={() => navigate(`/multiplayer/${lobby.current.id}`)}>Back to my lobby</button>
      {/if}
      <button class="btn primary" onclick={startCreate}><Icon name="plus" /> Create lobby</button>
    </div>
  </header>

  {#if !lobby.connected}
    <div class="note muted">Connecting to the multiplayer server…</div>
  {/if}

  <div class="section-title">Open games <span class="count">{total}</span></div>
  <div class="lobbies">
    {#each lobby.lobbies as l (l.id)}
      <button class="lb" class:mine={lobby.current?.id === l.id} onclick={() => open(l)}>
        <div class="art">{#if l.game.cover}<img src={media(l.game.cover)} alt="" />{/if}</div>
        <div class="info">
          <div class="mode"><Icon name={l.mode === "link" ? "link" : l.mode === "lan" ? "wifi" : "users"} size={12} /> {l.mode === "link" ? "Link cable" : l.mode === "lan" ? "LAN Play" : "Multiplayer"}</div>
          <div class="nm">{l.name}</div>
          <div class="gm">{l.game.title} <span class="muted">· {l.game.system_short}</span>{#if l.mode === "link"}{#each l.players.filter((p) => p.id !== l.host_id && p.game.id !== l.game.id) as p (p.id)} + {p.game.title}{/each}{/if}</div>
          <div class="pl">
            {#each l.players as p (p.id)}<Avatar avatar={p.avatar} name={p.name} size={26} />{/each}
            {#each Array(Math.max(0, l.max - l.players.length)) as _}<span class="slot"></span>{/each}
            <span class="muted small">{l.players.length}/{l.max}</span>
          </div>
        </div>
        <span class="st" class:playing={l.status === "playing"}>{l.status === "playing" ? "In game" : "Waiting"}</span>
      </button>
    {/each}
    {#each active as r (r.id)}
      {@const mine = r.current?.user.id === app.user?.id && r.current.status !== "open"}
      {@const grab = r.current?.status === "open" && r.member && r.current.from?.id !== app.user?.id}
      <button class="lb" class:mine={mine || grab} onclick={() => navigate(`/relay/${r.id}`)}>
        <div class="art">{#if r.game?.cover}<img src={media(r.game.cover)} alt="" />{/if}</div>
        <div class="info">
          <div class="mode relay"><Icon name="pad" size={12} /> Couch Mode</div>
          <div class="nm">{r.title}</div>
          <div class="gm">{r.game?.title} <span class="muted">· {r.game?.system_short} · {r.mode === "manual" ? "hand off when ready" : `${r.turn_min} min turns`}</span></div>
          <div class="pl">
            {#each r.members.slice(0, 8) as m (m.id)}<span class="mem" class:on={r.current?.status === "playing" && r.current.user.id === m.id}><Avatar avatar={m.avatar} name={m.name} size={26} /></span>{/each}
            <span class="muted small">{r.members.length} in the queue · turn {r.current?.n ?? r.turns + 1}</span>
          </div>
          <div class="muted rnow">
            {#if !r.current}Waiting for players to join
            {:else if r.current.status === "open"}The controller is up for grabs!
            {:else if r.current.status === "playing"}<b>{r.current.user.name}</b> is playing{#if r.mode === "timed"} · {fmtLeft(r.current.remaining)} left{/if}
            {:else}Waiting for <b>{mine ? "you" : r.current.user.name}</b> to start · {fmtLeft(r.current.expires_in)} left{/if}
          </div>
        </div>
        {#if grab}<span class="st playing">Up for grabs!</span>
        {:else if mine && r.current.status === "offered"}<span class="st playing">Your turn!</span>
        {:else if r.member}<span class="st">In the queue</span>{/if}
      </button>
    {/each}
    {#if !total}
      <div class="empty">Nothing open yet. Create a lobby and invite your friends!</div>
    {/if}
  </div>
</div>

{#if dlg}
  <div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (dlg = null)}>
    <div class="dialog card" data-nav-scope role="dialog" aria-label="Create lobby">
      <h2>Create a lobby</h2>
      {#if !dlg.mode}
        <p class="muted small">How do you want to play?</p>
        <div class="modes">
          {#each GAME_MODES as m (m.id)}
            {@const off = m.soon || (m.link && !linkSystems().length) || (m.lan && (!canLan() || !lanSystems().length))}
            <button class="modec" disabled={off} data-autofocus={m.id === "multiplayer" ? true : undefined} onclick={() => (dlg.mode = m.id)}>
              <span class="mi"><Icon name={m.icon} size={20} /></span>
              <span class="mt"><span><b>{m.title}</b>{#if m.soon} <span class="soon">Coming soon</span>{:else if off && m.lan} <span class="soon">{canLan() ? "No LAN Play games here" : "In the desktop app"}</span>{:else if off} <span class="soon">Needs the newest Game Boy core</span>{/if}</span><span class="muted">{m.text}</span></span>
            </button>
          {/each}
        </div>
      {:else if !dlg.game}
        <div class="crumb"><button class="btn small" onclick={() => (dlg.mode = null)}><Icon name="back" /> {modeInfo.title}</button></div>
        <p class="muted small">Pick {dlg.mode === "link" ? "your game" : "the game"}{dlg.mode === "link" ? ". The other player picks theirs in the lobby" : dlg.mode === "relay" ? " everyone will beat together" : " you want to play. You can change it later from the lobby"}.</p>
        <GamePicker onpick={pickGame} systems={dlg.mode === "link" ? linkSystems() : dlg.mode === "lan" ? lanSystems() : null} twoPlayer={dlg.mode === "link"} />
      {:else}
        <div class="crumb"><button class="btn small" onclick={() => (dlg.mode = null)}><Icon name="back" /> {modeInfo.title}</button></div>
        <div class="chosen">
          {#if dlg.game.cover}<img src={media(dlg.game.cover)} alt="" />{/if}
          <div class="grow"><b>{dlg.game.title}</b><div class="muted small">{app.systems.find((s) => s.id === dlg.game.system_id)?.name}</div></div>
          <button class="btn small" onclick={() => (dlg.game = null)}>Change</button>
        </div>
        {#if dlg.mode === "link"}
          <label class="field"><span>Lobby name</span><input class="input" bind:value={dlg.name} maxlength="40" /></label>
          <p class="muted small">For two players. Fast forward, rewind and save states are off while the cable is plugged in. Each player brings their own in-game save and gets it back: after a trade, both saves are stored or neither.</p>
        {:else if dlg.mode === "multiplayer" || dlg.mode === "lan"}
          <label class="field"><span>Lobby name</span><input class="input" bind:value={dlg.name} maxlength="40" /></label>
          <label class="field"><span>Players</span>
            <select class="input" bind:value={dlg.max}>
              <option value={2}>2 players</option><option value={3}>3 players</option><option value={4}>4 players</option>
            </select></label>
        {:else}
          <label class="field"><span>Lobby name</span><input class="input" bind:value={dlg.title} maxlength="60" /></label>
          <div class="field"><span>Turns</span>
            <div class="seg">
              <button class:on={dlg.turns === "timed"} onclick={() => (dlg.turns = "timed")}>Timed</button>
              <button class:on={dlg.turns === "manual"} onclick={() => (dlg.turns = "manual")}>Hand off when ready</button>
            </div>
          </div>
          {#if dlg.turns === "timed"}
            <label class="field"><span>Turn length</span>
              <select class="input" bind:value={dlg.turn_min}>
                {#each TURN_MINUTES as m}<option value={m}>{m} minutes</option>{/each}
              </select></label>
          {/if}
          <div class="field"><span>Who's next</span>
            <div class="seg">
              <button class:on={dlg.next_rule === "queue"} onclick={() => (dlg.next_rule = "queue")}>Next in line</button>
              <button class:on={dlg.next_rule === "grab"} onclick={() => (dlg.next_rule = "grab")}>Whoever grabs it</button>
            </div>
          </div>
          <label class="field"><span>Time to start a turn</span>
            <select class="input" bind:value={dlg.window_min}>
              {#each WINDOWS as w}<option value={w.min}>{w.label}</option>{/each}
            </select></label>
          <p class="muted small">
            {dlg.turns === "timed" ? "Each turn runs on the clock; players can pass early from the game menu." : "Players hand off from the game menu (Guide, or Select + Start) whenever they're ready."}
            {dlg.next_rule === "grab" ? " Everyone in the lobby gets a \"Take the controller\" card and the first to take it plays next; if nobody does within a few minutes, it goes to the next in line." : " The next player in line gets a \"Your turn\" card."}
            Players who don't start in time are skipped for that round. The lobby and its chat stay open until you finish the game. You take the first turn.
          </p>
        {/if}
        <div class="row"><span class="grow"></span>
          <button class="btn" onclick={() => (dlg = null)}>Cancel</button>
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
  .lobbies { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(380px, 100%), 1fr)); gap: 0.9rem; }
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
  .mem { border-radius: 30%; display: inline-flex; }
  .mem.on { box-shadow: 0 0 0 2px var(--ok); }
  .rnow { font-size: 0.82rem; margin-top: 0.15rem; }
  .mode { display: inline-flex; gap: 0.3rem; align-items: center; font-size: 0.66rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; color: var(--sky); }
  .mode.relay { color: var(--accent-2); }
  .modes { display: grid; gap: 0.6rem; }
  .modec { all: unset; box-sizing: border-box; cursor: pointer; display: flex; gap: 0.9rem; align-items: center; padding: 0.8rem 0.9rem; border-radius: 14px;
    background: var(--surface); border: 1px solid var(--line); transition: border-color .15s, transform .15s; }
  .modec:hover:not(:disabled), .modec:focus-visible, :global(.pad-mode) .modec:focus { border-color: var(--accent); transform: translateY(-1px); outline: none; }
  .modec:disabled { cursor: default; opacity: 0.5; }
  .mi { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 11px; flex: none; color: var(--accent); background: color-mix(in srgb, var(--accent) 16%, transparent); }
  .mt { display: grid; gap: 0.15rem; }
  .mt .muted { font-size: 0.84rem; }
  .soon { font-size: 0.66rem; font-weight: 800; padding: 0.1rem 0.45rem; border-radius: 6px; background: var(--surface-2); color: var(--muted); margin-left: 0.3rem; vertical-align: middle; }
  .crumb { margin-top: -0.4rem; }
  div.field { display: grid; gap: 0.4em; font-size: 0.9em; color: var(--muted); }
  div.field > span { font-weight: 500; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; width: fit-content; }
  .seg button { all: unset; cursor: pointer; padding: 0.45rem 0.9rem; font-size: 0.88rem; color: var(--muted); }
  .seg button + button { border-left: 1px solid var(--line); }
  .seg button.on { background: color-mix(in srgb, var(--accent) 25%, transparent); color: var(--text); font-weight: 600; }
  .seg button:focus-visible, :global(.pad-mode) .seg button:focus { outline: 2px solid var(--sky); outline-offset: -2px; }

</style>
