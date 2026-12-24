<script>
  // A Pass the controller lobby: who's playing, the queue, the latest
  // screenshot, every turn so far, and its chat (kept with the relay, so a
  // group picking the game back up days later still has it).
  import { tick } from "svelte";
  import { api, media, fmtTime, fmtAgo } from "../lib/api.js";
  import { app, navigate, toast } from "../lib/state.svelte.js";
  import { lobby, watchUser, connectLobby } from "../lib/lobby.svelte.js";
  import { relays, loadRelay, playRelay, fmtLeft, loadChat, sayRelay } from "../lib/relay.svelte.js";
  import Avatar from "../components/Avatar.svelte";
  import Icon from "../components/Icon.svelte";

  let { id } = $props();
  connectLobby();
  let missing = $state(false);
  let fetchedAt = $state(Date.now());
  let now = $state(Date.now());

  async function refresh() {
    try { await loadRelay(id); fetchedAt = Date.now(); missing = false; }
    catch (e) { if (e.status === 404) missing = true; }
  }
  refresh();
  loadChat(id);
  let chat = $derived(relays.chat[id] || []);
  let text = $state("");
  let chatBox = $state();
  $effect(() => { chat.length; tick().then(() => chatBox && (chatBox.scrollTop = chatBox.scrollHeight)); });
  function say(e) {
    e.preventDefault();
    if (!text.trim()) return;
    sayRelay(id, text.trim());
    text = "";
  }
  const time = (t) => {
    const d = new Date(t * 1000), today = new Date().toDateString() === d.toDateString();
    return today ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  };
  let requested = $state(0);
  async function requestTurn() {
    try { await api.post(`/api/relays/${id}/request`); requested = Date.now(); toast("Asked for a turn"); } catch (e) { toast(e.message, "error"); }
  }
  $effect(() => { const t = setInterval(() => (now = Date.now()), 1000); return () => clearInterval(t); });
  // the page refetches on every change the server announces (relays.detail is refreshed by relay.svelte.js)
  $effect(() => { relays.version; fetchedAt = Date.now(); });

  let r = $derived(relays.detail[id]);
  let cur = $derived(r?.current);
  let mine = $derived(cur && cur.status !== "open" && cur.user.id === app.user?.id);
  let canGrab = $derived(cur?.status === "open" && r?.member && cur.from?.id !== app.user?.id);
  let manual = $derived(r?.mode === "manual");
  let manage = $derived(r && (r.can_manage || app.user?.is_admin));
  let since = $derived((now - fetchedAt) / 1000);
  let watchable = $derived(cur?.status === "playing" && lobby.users.find((u) => u.id === cur.user.id)?.playing?.watchable);
  let nextIdx = $derived(r && r.next ? r.members.findIndex((m) => m.id === r.next.id) : -1);

  async function act(path, body, confirmText) {
    if (confirmText && !confirm(confirmText)) return;
    try {
      const out = await api.post(`/api/relays/${id}/${path}`, body);
      relays.detail = { ...relays.detail, [id]: out };
      fetchedAt = Date.now();
    } catch (e) { toast(e.message, "error"); }
  }
  async function del() {
    if (!confirm("Delete this session and all of its saves? This can't be undone.")) return;
    try { await api.del(`/api/relays/${id}`); navigate("/multiplayer"); } catch (e) { toast(e.message, "error"); }
  }
  const REASON = { pass: "handed off", time: "time ran out", left: "left the session", skipped: "skipped", stopped: "session ended" };
</script>

{#if missing}
  <div class="page"><div class="empty">This Couch Mode session doesn't exist any more. <button class="btn small" onclick={() => navigate("/multiplayer")}>Back to Multiplayer</button></div></div>
{:else if !r}
  <div class="page"><div class="empty"><div class="spinner" style="margin:auto"></div></div></div>
{:else}
  <div class="page relay">
    <section class="hero" style:--snap={r.game?.snap ? `url(${media(r.game.snap)})` : "none"}>
      <div class="hero-in">
        {#if r.game?.cover}<img class="cover" src={media(r.game.cover)} alt="" />{/if}
        <div class="grow">
          <div class="eyebrow">Couch Mode</div>
          <h1>{r.title}</h1>
          <div class="muted">{r.game?.title} · {r.game?.system} · {manual ? "hand off when ready" : `${r.turn_min} min turns`} · {r.next_rule === "grab" ? "whoever grabs it goes next" : "turns in queue order"}</div>
          <div class="facts">
            <span><b>{r.turns}</b> turn{r.turns === 1 ? "" : "s"} played</span>
            <span><b>{fmtTime(r.played_s)}</b> played together</span>
            <span><b>{r.members.length}</b> in the queue</span>
            <span>Started by <b>{r.creator.name}</b> {fmtAgo(r.created_at)}</span>
          </div>
        </div>
      </div>
    </section>

    {#if r.status !== "active"}
      <div class="banner" class:won={r.status === "done"}>
        <Icon name={r.status === "done" ? "star" : "info"} /> {r.status === "done" ? `Beaten! ${r.members.length} players finished it together in ${fmtTime(r.played_s)}.` : "This session has ended."}
      </div>
    {/if}
    {#if r.core_changed}
      <div class="banner"><Icon name="info" /> This system's emulator changed after the session started, so its progress can't be loaded. Saves in the game itself may still work.</div>
    {/if}

    <div class="cols">
      <div class="main-col">
        {#if r.status === "active"}
          <div class="card now" class:me={mine}>
            {#if !cur}
              <div class="who"><Icon name="users" /> Waiting for someone to join the queue.</div>
            {:else if cur.status === "open"}
              <div class="who">
                <span class="grabi"><Icon name="pad" size={24} /></span>
                <div class="grow">
                  <div class="eyebrow">Turn {cur.n}</div>
                  <div class="big"><b>The controller is up for grabs!</b></div>
                  <div class="muted">{cur.from ? `${cur.from.name} handed it off. ` : ""}First to take it plays next. In {fmtLeft(cur.expires_in - since)} it goes to {cur.user.name}.</div>
                </div>
                {#if canGrab}
                  <button class="btn primary" onclick={() => playRelay(id)}><Icon name="play" /> Take the controller</button>
                {:else if !r.member}
                  <button class="btn" onclick={() => act("join")}><Icon name="plus" /> Join to grab it</button>
                {/if}
              </div>
            {:else}
              <div class="who">
                <Avatar avatar={cur.user.avatar} name={cur.user.name} size={44} />
                <div class="grow">
                  <div class="eyebrow">Turn {cur.n}</div>
                  {#if cur.status === "playing"}
                    <div class="big"><b>{mine ? "You're" : `${cur.user.name} is`}</b> playing</div>
                    <div class="muted">{#if manual}Playing for {fmtLeft((cur.elapsed || 0) + since)} · hands off when ready{:else}{fmtLeft(cur.remaining - since)} left in the turn{/if}{#if r.next && r.next_rule === "queue"} · then {r.next.name}{/if}</div>
                  {:else}
                    <div class="big">{#if mine}<b>It's your turn!</b>{:else}Waiting for <b>{cur.user.name}</b>{/if}</div>
                    <div class="muted">{fmtLeft(cur.expires_in - since)} to start, or {mine ? "you're" : "they're"} skipped this round</div>
                  {/if}
                </div>
                {#if mine}
                  <button class="btn primary" onclick={() => playRelay(id)}><Icon name="play" /> {cur.status === "playing" ? "Back to my turn" : "Play my turn"}</button>
                {:else}
                  <div class="acts">
                    {#if watchable}<button class="btn" onclick={() => watchUser(cur.user.id)}><Icon name="eye" /> Watch</button>{/if}
                    {#if cur.status === "playing" && r.member}
                      <button class="btn" disabled={Date.now() - requested < 60000} onclick={requestTurn}><Icon name="pad" /> I want a turn</button>
                    {/if}
                  </div>
                {/if}
              </div>
            {/if}
          </div>
        {/if}

        {#if r.progress_at}
          <div class="shot-wrap">
            <img class="shot" src={`/api/relays/${id}/progress.png?v=${r.progress_at}`} alt="Where the game is now" onerror={(e) => (e.currentTarget.parentElement.style.display = "none")} />
            <div class="muted small">Where the game is now · saved {fmtAgo(r.progress_at)}</div>
          </div>
        {/if}

        <section class="chat card">
          <div class="side-h">Chat</div>
          <div class="msgs" bind:this={chatBox}>
            {#each chat as m (m.id)}
              {#if m.user}
                <div class="msg" class:me={m.user.id === app.user?.id}>
                  <Avatar avatar={m.user.avatar} name={m.user.name} size={28} />
                  <div class="bubble"><div class="who-l">{m.user.name} <span>{time(m.at)}</span></div>{m.text}</div>
                </div>
              {:else}
                <div class="sys">{m.text} <span>{time(m.at)}</span></div>
              {/if}
            {:else}
              <div class="sys">No messages yet. Say hi!</div>
            {/each}
          </div>
          <form class="say" onsubmit={say}>
            <input class="input" placeholder="Say something…" bind:value={text} maxlength="500" />
            <button class="btn primary">Send</button>
          </form>
        </section>

        <div class="section-title">Turns so far <span class="count">{r.history.length}</span></div>
        <div class="history">
          {#each r.history as t (t.id)}
            <div class="turn" class:skip={t.status === "skipped"}>
              {#if t.shot}<img src={`/api/relays/${id}/turns/${t.id}/shot.png`} alt="" loading="lazy" />{:else}<span class="noshot"><Icon name="users" /></span>{/if}
              <div class="grow">
                <div><Avatar avatar={t.user.avatar} name={t.user.name} size={20} /> <b>{t.user.name}</b> <span class="muted">· turn {t.n}</span></div>
                <div class="muted small">{t.status === "skipped" ? "Didn't start in time, skipped" : `Played ${fmtTime(t.played_s)} · ${REASON[t.reason] || t.reason}`} · {fmtAgo(t.ended_at)}</div>
              </div>
            </div>
          {:else}
            <div class="muted">No turns finished yet.</div>
          {/each}
        </div>
      </div>

      <aside class="side">
        <div class="card">
          <div class="side-h">Queue</div>
          <ol class="queue">
            {#each r.members as m, i (m.id)}
              <li class:on={cur?.user.id === m.id} class:nx={i === nextIdx}>
                <Avatar avatar={m.avatar} name={m.name} size={26} /> <span class="grow">{m.name}{m.id === app.user?.id ? " (you)" : ""}</span>
                {#if cur?.status === "open"}{#if cur.user.id === m.id}<span class="tag dim">If nobody grabs it</span>{/if}
                {:else if cur?.user.id === m.id}<span class="tag">{cur.status === "playing" ? "Playing" : "Up now"}</span>{:else if i === nextIdx && r.next_rule === "queue"}<span class="tag dim">Next</span>{/if}
              </li>
            {/each}
          </ol>
          {#if r.status === "active"}
            {#if r.member}
              <button class="btn small" onclick={() => act("leave", undefined, mine && cur?.status === "playing" ? "Leave the session? Your turn ends now and your last checkpoint is passed on." : "Leave this session's queue?")}>Leave the queue</button>
            {:else}
              <button class="btn primary small" onclick={() => act("join")}><Icon name="plus" /> Join the queue</button>
            {/if}
          {/if}
        </div>

        {#if manage && r.status === "active"}
          <div class="card">
            <div class="side-h">Manage</div>
            <p class="muted small">{manual ? "Players hand off when they're ready" : "Turns end on their own when time runs out"}, and anyone who doesn't start in time is skipped.</p>
            {#if cur && cur.status === "open"}<button class="btn small" onclick={() => act("skip")}>Give it to {cur.user.name} now</button>
            {:else if cur}<button class="btn small" onclick={() => act("skip", undefined, `Skip ${cur.user.name}'s turn? ${cur.status === "playing" ? "Their last checkpoint is kept." : ""}`)}>Skip {cur.user.name}</button>{/if}
            <button class="btn small" onclick={() => act("end", { beaten: true }, "Mark the game as beaten and end the session?")}><Icon name="star" /> We beat it!</button>
            <button class="btn small" onclick={() => act("end", { beaten: false }, "End this session? Nobody will get another turn.")}>End session</button>
          </div>
        {/if}
        {#if manage}
          <button class="btn small danger" onclick={del}>Delete session</button>
        {/if}

        <div class="card muted small how">
          <b>How it works</b>
          {#if manual}
            <p>Play as long as you like, then open the game menu (Guide, or Select + Start) and choose <b>Hand off the controller</b>. Your game is saved and passed on{r.next_rule === "grab" ? " to whoever grabs it first" : " to the next player in line"}.</p>
            <p>Waiting? Press <b>I want a turn</b> and the player gets a nudge in their game.</p>
          {:else}
            <p>Each player gets {r.turn_min} minutes. Pause doesn't stop the clock. Pass early from the game menu, at the end of a level for example. When time's up your game is saved and goes {r.next_rule === "grab" ? "to whoever grabs it first" : "to the next player"}.</p>
            <p>If you close the game mid-turn, your clock keeps running; come back here to continue until it runs out.</p>
          {/if}
          <p>This lobby and its chat stay open until the game is beaten, so you can pick it back up any time.</p>
        </div>
      </aside>
    </div>
  </div>
{/if}

<style>
  .hero { position: relative; border-radius: 22px; overflow: hidden; background: var(--surface); border: 1px solid var(--line); }
  .hero::before { content: ""; position: absolute; inset: 0; background: var(--snap) center/cover; filter: blur(18px) brightness(.4); transform: scale(1.1); }
  .hero-in { position: relative; display: flex; gap: 1.4rem; align-items: flex-end; padding: 1.4rem; }
  .cover { width: 120px; border-radius: 12px; box-shadow: 0 10px 40px -10px #000; }
  .eyebrow { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  h1 { margin: 0.25rem 0; font-size: clamp(1.6rem, 3.5vw, 2.4rem); }
  .facts { display: flex; flex-wrap: wrap; gap: 0.4rem 1.2rem; margin-top: 0.7rem; font-size: 0.88rem; color: var(--muted); }
  .facts b { color: var(--text); }
  .banner { margin-top: 1rem; padding: 0.8rem 1rem; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); display: flex; gap: 0.6rem; align-items: center; }
  .banner.won { border-color: var(--ok); background: color-mix(in srgb, var(--ok) 12%, transparent); }
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 1.2rem; margin-top: 1.2rem; }
  @container (max-width: 860px) { .cols { grid-template-columns: 1fr; } }
  .main-col, .side { display: grid; gap: 1rem; align-content: start; }
  .now { padding: 1rem 1.1rem; }
  .now.me { border-color: var(--accent); box-shadow: 0 0 30px -12px var(--accent); }
  .who { display: flex; gap: 0.9rem; align-items: center; flex-wrap: wrap; }
  .big { font-size: 1.15rem; }
  .shot-wrap { display: grid; gap: 0.4rem; }
  .shot { max-width: 100%; max-height: 340px; width: auto; justify-self: start; border-radius: 14px; border: 1px solid var(--line); image-rendering: pixelated; background: #000; }
  .history { display: grid; gap: 0.6rem; }
  .turn { display: flex; gap: 0.8rem; align-items: center; padding: 0.55rem; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); }
  .turn.skip { opacity: 0.6; }
  .turn img, .noshot { width: 96px; height: 72px; object-fit: cover; border-radius: 8px; background: #000; flex: none; image-rendering: pixelated; }
  .noshot { display: grid; place-items: center; color: var(--muted); background: var(--surface-2); }
  .turn :global(.avatar) { vertical-align: middle; }
  .side .card { display: grid; gap: 0.6rem; padding: 0.9rem 1rem; }
  .side-h { font-size: 0.78rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); font-weight: 700; }
  .queue { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.35rem; }
  .queue li { display: flex; gap: 0.55rem; align-items: center; padding: 0.3rem 0.4rem; border-radius: 9px; }
  .queue li.on { background: color-mix(in srgb, var(--ok) 14%, transparent); }
  .tag { font-size: 0.68rem; font-weight: 700; padding: 0.1rem 0.45rem; border-radius: 6px; background: color-mix(in srgb, var(--ok) 22%, transparent); color: var(--ok); }
  .tag.dim { background: var(--surface-2); color: var(--muted); }
  .how p { margin: 0.3rem 0 0; line-height: 1.4; }
  .acts { display: flex; gap: 0.5rem; flex-wrap: wrap; }
  .grabi { display: grid; place-items: center; width: 44px; height: 44px; border-radius: 12px; color: var(--accent-2); background: color-mix(in srgb, var(--accent-2) 18%, transparent); animation: bob 1.2s ease-in-out infinite alternate; }
  @keyframes bob { to { transform: translateY(-3px) rotate(-6deg); } }
  .chat { display: flex; flex-direction: column; height: min(460px, 60vh); padding: 0.9rem 1rem; gap: 0.6rem; }
  .msgs { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 0.6rem; padding-right: 4px; }
  .msg { display: flex; gap: 0.6rem; align-items: flex-start; }
  .bubble { background: var(--surface-2); padding: 0.45rem 0.7rem; border-radius: 4px 14px 14px 14px; max-width: 85%; word-wrap: break-word; line-height: 1.4; }
  .msg.me .bubble { background: color-mix(in srgb, var(--accent) 25%, transparent); }
  .who-l { font-size: 0.75rem; font-weight: 700; color: var(--sky); margin-bottom: 2px; }
  .who-l span, .sys span { font-weight: 400; color: var(--muted); margin-left: 0.3rem; opacity: 0.8; }
  .sys { text-align: center; font-size: 0.78rem; color: var(--muted); }
  .say { display: flex; gap: 0.5rem; }
  .small { font-size: 0.8rem; }
  .danger { color: var(--danger, #ff6b7a); }
  .empty { padding: 3rem 1rem; text-align: center; color: var(--muted); }
</style>
