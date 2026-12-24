<script>
  import { inApp } from "../lib/desktop.js";
  // Home, built to be read at a glance: pictures first, very little text.
  // Today's pick, live rooms, your recent games, what everyone's playing (a
  // wall of covers with who played them), one discovery shelf, and a single
  // line for the latest big update.
  import { onMount } from "svelte";
  import { api, media, fmtTime, fmtAgo } from "../lib/api.js";
  import { app, navigate } from "../lib/state.svelte.js";
  import { launch } from "../lib/actions.js";
  import { lobby, send, watchUser } from "../lib/lobby.svelte.js";
  import { CHANGELOG } from "../lib/changelog.js";
  import FeaturesPanel from "../components/FeaturesPanel.svelte";
  import GameRow from "../components/GameRow.svelte";
  import Avatar from "../components/Avatar.svelte";
  import Icon from "../components/Icon.svelte";
  import Logo from "../components/Logo.svelte";

  let data = $state(null);
  let shuffle = $state(0);
  let swapping = $state(false);
  onMount(() => {
    load();
    const reload = () => load();
    window.addEventListener("rcade:played", reload);
    window.addEventListener("rcade:fav", reload);
    return () => { window.removeEventListener("rcade:played", reload); window.removeEventListener("rcade:fav", reload); };
  });
  async function load() { data = await api.get(`/api/home?shuffle=${shuffle}${inApp() ? "&desktop=1" : ""}`); }
  async function another() {
    swapping = true;
    shuffle++;
    try { await load(); } finally { setTimeout(() => (swapping = false), 50); }
  }

  let hero = $derived(data?.featured);
  let recent = $derived(data?.recent || []);
  let total = $derived(app.systems.reduce((n, s) => n + s.games, 0));

  // live activity from the site-wide connection (updates by itself)
  let playing = $derived(lobby.users.filter((u) => u.online && u.playing && u.id !== app.user?.id));
  let openLobbies = $derived(lobby.lobbies.filter((l) => l.status === "waiting" && l.players.length < l.max && !l.players.some((p) => p.id === app.user?.id)));
  let rooms = $derived(playing.length + openLobbies.length);

  // what everyone's been playing: solo games and multiplayer sessions, newest first
  let wall = $derived.by(() => {
    const solo = (data?.activity || []).map((a) => ({ key: `a${a.user.id}:${a.game.id}`, game: a.game, at: a.at, people: [a.user], live: false }));
    const mp = (data?.sessions || []).map((m) => ({ key: `s${m.id}`, game: m.game, at: m.started, people: m.players, live: !!m.live, multi: true }));
    return [...mp, ...solo].sort((x, y) => (y.live - x.live) || (y.at - x.at)).slice(0, 14);
  });

  // one discovery shelf at a time, picked with tabs (favorites is one of them)
  let shelves = $derived([
    ...(data?.rows || []).map((r) => ({ id: r.id, title: r.title, games: r.games, link: r.link })),
    ...(data?.favorites?.length ? [{ id: "fav", title: "Favorites", games: data.favorites }] : []),
  ]);
  let shelfId = $state(null);
  let shelf = $derived(shelves.find((r) => r.id === shelfId) || shelves[0]);

  let news = $derived(CHANGELOG[0]);
  let showNews = $state(false);
  const fmtDate = (d) => new Date(d + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const who = (p) => (p.id && p.id === app.user?.id ? "You" : p.name);
</script>

<div class="page home">
  <!-- today's pick -->
  {#if hero}
    <section class="hero" class:swapping style:--snap={hero.snap ? `url(${media(hero.snap)})` : "none"}>
      {#if hero.cover}<img class="hero-cover" src={media(hero.cover)} alt="" />{/if}
      <div class="hero-text">
        <span class="chip">{hero.system}{hero.year ? ` · ${hero.year}` : ""}</span>
        <h1>{hero.title}</h1>
        {#if hero.genre || hero.developer}<div class="hero-meta">{[hero.genre, hero.developer].filter(Boolean).join(" · ")}</div>{/if}
        {#if hero.reason}<div class="hero-why"><Icon name="star" size={15} /> <span>{hero.reason}</span></div>{/if}
        {#if hero.fact}<div class="hero-why fact"><Icon name="info" size={15} /> <span>{hero.fact}</span></div>{/if}
        {#if hero.description}<p class="hero-desc">{hero.description}</p>{/if}
        <div class="hero-actions">
          <button class="btn primary big" data-autofocus onclick={() => launch(hero.id, { fresh: true })}><Icon name="play" /> Play</button>
          <button class="btn round" onclick={() => (app.sheet = hero.id)} title="Details" aria-label="Details"><Icon name="info" /></button>
          <button class="btn round" onclick={another} title="Show another game" aria-label="Show another game"><Icon name="shuffle" /></button>
        </div>
      </div>
      {#if data?.stats}
        <div class="week" title="Played in the last 7 days">
          <Icon name="trophy" size={16} /> <b>{fmtTime(data.stats.week || 0)}</b> <span>this week</span>
        </div>
      {/if}
    </section>
  {:else if data}
    <section class="welcome">
      <Logo height={96} />
      <p class="muted">{total.toLocaleString()} games · {app.systems.filter((s) => !s.experimental && s.games).length} systems</p>
    </section>
  {/if}

  <!-- live rooms: always here, quiet when empty -->
  <section class="live" class:on={rooms > 0}>
    <span class="live-label">{#if rooms}<span class="live-dot"></span>{:else}<Icon name="users" size={16} />{/if} Live</span>
    {#if rooms}
      <div class="live-items">
        {#each openLobbies as l (l.id)}
          <button class="pill" onclick={() => send("join", { id: l.id })} title={`Join ${l.name}`}>
            {#if l.game?.cover}<img src={media(l.game.cover)} alt="" />{/if}
            <span class="pill-t">{l.game?.title}</span>
            <span class="pill-n">{l.players.length}/{l.max}</span>
            <span class="pill-go">Join</span>
          </button>
        {/each}
        {#each playing as u (u.id)}
          <button class="pill" disabled={!u.playing.watchable || !!app.playing} onclick={() => watchUser(u.id)} title={`${u.name}: ${u.playing.title || ""}`}>
            <Avatar avatar={u.avatar} name={u.name} size={22} />
            <span class="pill-t">{u.playing.mode === "watch" ? `Watching ${u.playing.watching}` : u.playing.title}</span>{#if u.badge}<span class="pill-badge">{u.badge}</span>{/if}
            {#if u.playing.watchable && !app.playing}<span class="pill-go"><Icon name="eye" size={14} /></span>{/if}
          </button>
        {/each}
      </div>
    {:else}
      <span class="muted quiet">No rooms open</span>
      <button class="link" onclick={() => navigate("/multiplayer")}>Host a game</button>
    {/if}
  </section>

  <!-- your games -->
  {#if recent.length}
    <div class="section-title">Jump back in</div>
    <div class="resume-wrap">
      <button class="resume" data-game-id={recent[0].id} onclick={() => launch(recent[0].id, { slot: 0 })} style:--snap={recent[0].snap ? `url(${media(recent[0].snap)})` : "none"} title={recent[0].title}>
        {#if recent[0].cover}<img src={media(recent[0].cover)} alt="" />{/if}
        <span class="resume-t">{recent[0].title}</span>
        <span class="resume-go"><Icon name="play" size={16} /> Resume</span>
      </button>
      {#if recent.length > 1}<div class="resume-rest"><GameRow games={recent.slice(1)} /></div>{/if}
    </div>
  {/if}

  <!-- what everyone's playing: covers, with who played them -->
  {#if wall.length}
    <div class="section-title">Around RcadeStation</div>
    <div class="wall">
      {#each wall as w (w.key)}
        <button class="tile" data-game-id={w.game.id} onclick={() => (app.sheet = w.game.id)}
          title={`${w.game.title} · ${w.people.map(who).join(" & ")} · ${w.live ? "live now" : fmtAgo(w.at)}`}>
          {#if w.game.cover}<img src={media(w.game.cover)} alt="" />{:else}<span class="nocover">{w.game.title}</span>{/if}
          <span class="faces">
            {#each w.people.slice(0, 3) as p}<Avatar avatar={p.avatar} name={p.name} size={22} />{/each}
          </span>
          {#if w.live}<span class="badge live-b"><span class="live-dot"></span>Live</span>
          {:else if w.multi}<span class="badge">{w.people.length}P</span>{/if}
        </button>
      {/each}
    </div>
  {/if}

  <!-- discovery: one shelf at a time -->
  {#if shelf}
    <div class="tabs" role="tablist">
      {#each shelves as r (r.id)}
        <button role="tab" class="tab" class:on={r.id === shelf.id} aria-selected={r.id === shelf.id} onclick={() => (shelfId = r.id)}>{r.title}</button>
      {/each}
      {#if shelf.link}<button class="tab seeall" onclick={() => navigate(shelf.link)}>See all ›</button>{/if}
    </div>
    {#key shelf.id}<GameRow games={shelf.games} />{/key}
  {/if}

  <!-- highlights, just added, coming up -->
  {#if data}<FeaturesPanel />{/if}

  <!-- the latest big update, one line -->
  {#if data && news}
    <section class="news">
      <button class="news-line" onclick={() => (showNews = !showNews)} aria-expanded={showNews}>
        <span class="new">New</span> <b>{news.title}</b>
        <span class="muted">{showNews ? "Hide" : "What's new"}</span>
      </button>
      {#if showNews}
        <div class="news-list">
          {#each CHANGELOG as n}
            <div class="news-item"><span class="nd">{fmtDate(n.date)}</span><div><b>{n.title}</b><p class="muted">{n.text}</p></div></div>
          {/each}
        </div>
      {/if}
    </section>
  {/if}
</div>

<style>
  .pill-badge { font-size: 0.55rem; font-weight: 800; padding: 0.05rem 0.28rem; border-radius: 4px; background: #5865f2; color: #fff; margin-left: 0.3rem; }
  .home { --card-w: 132px; container-type: inline-size; }

  /* hero: the art does the talking */
  .hero {
    position: relative; overflow: hidden; border-radius: 26px; min-height: 300px; display: flex; align-items: flex-end; gap: 1.8rem;
    padding: 2rem; border: 1px solid var(--line); transition: opacity 0.25s;
    background-image: linear-gradient(90deg, var(--bg) 10%, color-mix(in srgb, var(--bg) 35%, transparent) 55%, transparent), var(--snap);
    background-size: cover; background-position: center 30%;
  }
  .hero::after { content: ""; position: absolute; inset: -1px; background: linear-gradient(0deg, var(--bg), transparent 50%); pointer-events: none; }
  .hero > * { position: relative; z-index: 1; }
  .hero.swapping { opacity: 0.4; }
  .hero-cover { width: 136px; border-radius: 12px; box-shadow: 0 24px 50px -12px rgba(0,0,0,.8); }
  .chip { display: inline-block; font-size: 0.75rem; font-weight: 700; color: var(--accent-2); background: color-mix(in srgb, var(--accent-2) 14%, transparent);
    padding: 0.25rem 0.65rem; border-radius: 999px; }
  .hero h1 { margin: 0.55rem 0 0.35rem; font-size: clamp(1.8rem, 3.6vw, 3rem); line-height: 1.02; letter-spacing: -0.01em; }
  .hero-text { max-width: 64ch; }
  .hero-meta { color: var(--muted); font-size: 0.92rem; font-weight: 500; }
  .hero-why { display: flex; gap: 0.45rem; align-items: center; margin-top: 0.7rem; font-size: 0.92rem; font-weight: 600; color: var(--accent-2); }
  .hero-why :global(svg) { flex: none; }
  .hero-why.fact { margin-top: 0.4rem; color: var(--sky); }
  /* the whole description, kept to a few lines on the card (Details has the rest) */
  .hero-desc { margin: 0.6rem 0 1.1rem; line-height: 1.5; color: color-mix(in srgb, var(--text) 86%, transparent);
    display: -webkit-box; -webkit-line-clamp: 4; line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
  .hero-why + .hero-actions, .hero-why.fact + .hero-actions, .hero-meta + .hero-actions, h1 + .hero-actions { margin-top: 1.1rem; }
  .hero-actions { display: flex; gap: 0.6rem; align-items: center; }
  .btn.big { padding: 0.7rem 1.5rem; font-size: 1.05rem; }
  .btn.round { width: 44px; height: 44px; padding: 0; display: grid; place-items: center; border-radius: 50%; }
  .week { position: absolute !important; top: 1.2rem; right: 1.2rem; display: flex; gap: 0.4rem; align-items: center; font-size: 0.85rem;
    padding: 0.4rem 0.8rem; border-radius: 999px; background: color-mix(in srgb, var(--bg) 70%, transparent); border: 1px solid var(--line); backdrop-filter: blur(8px); }
  .week span { color: var(--muted); }
  .welcome { display: grid; justify-items: start; gap: 0.6rem; padding: 2rem 0.5rem 0.5rem; }

  /* live rooms: one slim line */
  .live { display: flex; align-items: center; gap: 0.9rem; margin-top: 1.1rem; padding: 0.55rem 0.6rem 0.55rem 1rem; min-height: 52px;
    border-radius: 16px; border: 1px dashed var(--line); }
  .live.on { border-style: solid; background: var(--surface); }
  .live-label { display: flex; align-items: center; gap: 0.45rem; font-weight: 700; font-size: 0.9rem; flex: none; }
  .live-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 10px var(--ok); animation: pulse 1.8s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: 0.35; } }
  .quiet { font-size: 0.9rem; }
  .link { all: unset; cursor: pointer; font-weight: 600; font-size: 0.9rem; color: var(--sky); }
  .link:hover, .link:focus-visible { text-decoration: underline; }
  .live-items { display: flex; gap: 0.5rem; overflow-x: auto; min-width: 0; }
  .pill { all: unset; box-sizing: border-box; cursor: pointer; flex: none; display: flex; align-items: center; gap: 0.5rem; height: 38px; padding: 0 0.4rem 0 0.35rem;
    border-radius: 999px; background: var(--surface-2, var(--surface)); border: 1px solid var(--line); max-width: 300px; }
  .pill:disabled { cursor: default; }
  .pill:not(:disabled):hover, .pill:focus-visible, :global(.pad-mode) .pill:focus { border-color: var(--accent); outline: none; }
  .pill img { width: 24px; height: 30px; object-fit: contain; border-radius: 3px; }
  .pill-t { font-size: 0.85rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pill-n { font-size: 0.75rem; color: var(--muted); }
  .pill-go { font-size: 0.75rem; font-weight: 700; color: var(--bg); background: var(--ok); border-radius: 999px; padding: 0.2rem 0.55rem; display: flex; align-items: center; }

  .section-title { margin-top: 1.7rem; }

  /* jump back in: the last game, big, then the rest */
  .resume-wrap { display: flex; gap: 1.2rem; align-items: stretch; }
  .resume { all: unset; box-sizing: border-box; cursor: pointer; flex: none; position: relative; width: 280px; border-radius: 18px; overflow: hidden;
    display: flex; flex-direction: column; justify-content: flex-end; padding: 1rem; margin: 0.6rem 0 1rem; border: 1px solid var(--line);
    background-image: linear-gradient(0deg, var(--bg) 8%, transparent 70%), var(--snap); background-size: cover; background-position: center;
    transition: transform 0.15s, border-color 0.2s; }
  .resume:hover, .resume:focus-visible, :global(.pad-mode) .resume:focus { transform: translateY(-3px); border-color: var(--accent); outline: none; }
  .resume img { position: absolute; top: 0.9rem; left: 0.9rem; width: 70px; border-radius: 8px; box-shadow: 0 12px 30px -8px rgba(0,0,0,.8); }
  .resume-t { font-weight: 700; font-size: 1.05rem; line-height: 1.2; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .resume-go { display: inline-flex; gap: 0.35rem; align-items: center; margin-top: 0.45rem; font-weight: 700; color: var(--sky); font-size: 0.9rem; }
  .resume-rest { min-width: 0; flex: 1; }

  /* the wall: covers with faces */
  .wall { display: flex; gap: 0.75rem; overflow-x: auto; padding: 0.6rem 0.2rem 0.8rem; }
  .tile { all: unset; box-sizing: border-box; cursor: pointer; flex: none; position: relative; width: 96px; height: 128px; border-radius: 12px; overflow: hidden;
    background: var(--surface); border: 1px solid var(--line); transition: transform 0.15s, border-color 0.2s; }
  .tile:hover, .tile:focus-visible, :global(.pad-mode) .tile:focus { transform: translateY(-3px); border-color: var(--accent); outline: none; }
  .tile img { width: 100%; height: 100%; object-fit: contain; padding: 4px; box-sizing: border-box; }
  .nocover { display: grid; place-items: center; height: 100%; padding: 0.5rem; font-size: 0.72rem; text-align: center; color: var(--muted); }
  .faces { position: absolute; left: 5px; bottom: 5px; display: flex; }
  .faces :global(> *) { border-radius: 50%; box-shadow: 0 0 0 2px var(--bg); }
  .faces :global(> * + *) { margin-left: -7px; }
  .badge { position: absolute; top: 5px; right: 5px; font-size: 0.66rem; font-weight: 800; padding: 0.12rem 0.4rem; border-radius: 999px;
    background: color-mix(in srgb, var(--bg) 75%, transparent); border: 1px solid var(--line); display: flex; gap: 0.25rem; align-items: center; }
  .live-b { color: var(--ok); }

  /* discovery tabs */
  .tabs { display: flex; gap: 0.35rem; flex-wrap: wrap; margin-top: 1.5rem; }
  .tab { all: unset; cursor: pointer; padding: 0.4rem 0.95rem; border-radius: 999px; font-weight: 700; font-size: 0.95rem; color: var(--muted); border: 1px solid transparent; }
  .tab:hover, .tab:focus-visible, :global(.pad-mode) .tab:focus { color: var(--text); border-color: var(--line); outline: none; }
  .tab.on { color: var(--text); background: var(--surface); border-color: var(--line); }
  .tab.seeall { margin-left: auto; color: var(--accent-2); font-weight: 600; }

  /* news: one line */
  .news { margin-top: 1.2rem; border-top: 1px solid var(--line); padding-top: 0.9rem; }
  .news-line { all: unset; cursor: pointer; display: flex; gap: 0.6rem; align-items: center; font-size: 0.92rem; }
  .news-line:hover b, .news-line:focus-visible b { text-decoration: underline; }
  .new { font-size: 0.68rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; color: #fff; background: var(--grad, var(--accent)); padding: 0.15rem 0.5rem; border-radius: 6px; }
  .news-list { display: grid; gap: 0.8rem; margin-top: 0.9rem; max-width: 760px; }
  .news-item { display: grid; grid-template-columns: 3.6rem 1fr; gap: 0.6rem; }
  .news-item p { margin: 0.15rem 0 0; font-size: 0.9rem; line-height: 1.45; }
  .nd { font-size: 0.78rem; color: var(--accent-2); font-weight: 700; padding-top: 0.1rem; }

  @container (max-width: 820px) {
    .hero-cover { display: none; }
    .resume-wrap { flex-direction: column; }
    .resume { width: 100%; min-height: 160px; }
  }
</style>
