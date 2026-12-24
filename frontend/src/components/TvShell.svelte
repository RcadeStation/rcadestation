<script>
  import { inApp, canPlayHere } from "../lib/desktop.js";
  // TV mode: a crossbar interface for the couch. Categories run left to right
  // (home, favorites, every system, multiplayer, settings); the selected
  // category's items run top to bottom; the selected game's art fills the
  // right side. Left/right change category, up/down move through it,
  // A plays, X shows details, Y favorites, LB/RB jump a page, LT/RT jump to
  // the previous/next letter. Search has an on-screen keyboard.
  import { onMount } from "svelte";
  import { api, media, fmtTime } from "../lib/api.js";
  import { app, navigate, savePrefs, route } from "../lib/state.svelte.js";
  import { launch, toggleFav } from "../lib/actions.js";
  import { lobby, send, watchUser } from "../lib/lobby.svelte.js";
  import { setPadOverride } from "../lib/gamepad.js";
  import { THEMES } from "../lib/prefs.js";
  import { artId } from "../lib/japanese.js";
  import { STYLES, menuKeys } from "../lib/padstyle.js";
  import Icon from "./Icon.svelte";
  import Avatar from "./Avatar.svelte";
  import Logo from "./Logo.svelte";

  // ---------------------------------------------------------------- categories
  // Systems are grouped by maker: a maker's category lists its systems, A opens
  // one (its games replace the list), B goes back. A maker with a single system
  // (Arcade, Coleco) shows its games directly.
  const MAKER_ORDER = ["Nintendo", "Sega", "Sony", "Arcade", "NEC", "SNK", "Atari", "Bandai", "Coleco", "Commodore"];
  const FLAGSHIP = { Nintendo: "snes", Sega: "md", Sony: "psx", NEC: "tg16", SNK: "ngpc", Atari: "a2600", Bandai: "wsc", Commodore: "c64" };
  let systems = $derived(app.systems.filter((s) => s.games > 0 && !s.experimental && canPlayHere(s)));   // (desktop-only systems: in the app)
  let makerCats = $derived.by(() => {
    const by = new Map();
    for (const s of systems) {
      if (!by.has(s.maker)) by.set(s.maker, []);
      by.get(s.maker).push(s);
    }
    const rank = (m) => { const i = MAKER_ORDER.indexOf(m); return i < 0 ? 99 : i; };
    return [...by.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0])).map(([maker, list]) =>
      list.length === 1
        ? { id: "sys:" + list[0].id, name: list[0].short || list[0].name, sys: list[0].id, count: list[0].games }
        : { id: "mk:" + maker, name: maker, sys: FLAGSHIP[maker] && list.some((x) => x.id === FLAGSHIP[maker]) ? FLAGSHIP[maker] : list[0].id, systems: list });
  });
  let cats = $derived([
    { id: "exit", name: "Exit TV mode", icon: "exit" },   // first, so leaving is easy to find (◀ from Home)
    { id: "home", name: "Home", icon: "home" },
    { id: "fav", name: "Favorites", icon: "star" },
    { id: "search", name: "Search", icon: "search" },
    ...makerCats,
    { id: "mp", name: "Multiplayer", icon: "users" },
    { id: "settings", name: "Settings", icon: "settings" },
  ]);
  let ci = $state(1);                       // selected category (0 = Exit TV mode, 1 = Home)
  let cat = $derived(cats[Math.min(ci, cats.length - 1)]);
  let opened = $state({});                  // maker category id -> system opened in it
  let openSys = $derived(cat?.systems ? cat.systems.find((x) => x.id === opened[cat.id]) : null);
  // the list on screen: a category's own, or the opened system's games
  let listId = $derived(openSys ? "sys:" + openSys.id : cat?.id);
  let sel = $state({});                     // selected item per list
  let lists = $state({});                   // loaded game lists per list id

  const gameItem = (g) => ({ kind: "game", key: "g" + g.id, game: g });

  async function loadList(id) {
    if (!id || lists[id] || id === "exit" || id === "mp" || id === "settings" || id === "search" || id.startsWith("mk:")) return;
    lists[id] = "loading";
    const c = { id };
    try {
      if (c.id === "home") {
        const d = await api.get(inApp() ? "/api/home?desktop=1" : "/api/home");
        const seen = new Set();
        const items = [];
        for (const g of [...(d.recent || []), ...(d.featured ? [d.featured] : []), ...(d.rows || []).flatMap((r) => r.games)]) {
          if (!seen.has(g.id)) { seen.add(g.id); items.push(gameItem(g)); }
        }
        lists[c.id] = items.slice(0, 60);
      } else if (c.id === "fav") {
        lists[c.id] = (await api.get("/api/games?favorites=true")).sort((a, b) => a.sort_title.localeCompare(b.sort_title)).map(gameItem);
      } else {
        lists[c.id] = (await api.get(`/api/games?system=${id.slice(4)}`)).sort((a, b) => a.sort_title.localeCompare(b.sort_title)).map(gameItem);
      }
    } catch {
      lists[c.id] = [];
    }
  }

  // multiplayer and settings are built from live state
  let mpItems = $derived([
    ...lobby.lobbies.filter((l) => l.status === "waiting" && l.players.length < l.max && !l.players.some((p) => p.id === app.user?.id))
      .map((l) => ({ kind: "action", key: "l" + l.id, icon: "users", title: `Join ${l.name}`, sub: `${l.game?.title || ""} · ${l.players.length}/${l.max} players`, cover: l.game?.cover, run: () => send("join", { id: l.id }) })),
    ...lobby.users.filter((u) => u.online && u.playing && u.id !== app.user?.id && u.playing.watchable)
      .map((u) => ({ kind: "action", key: "w" + u.id, icon: "eye", title: `Watch ${u.name}`, sub: u.playing.title || "", cover: u.playing.cover, run: () => watchUser(u.id) })),
    { kind: "action", key: "mp-open", icon: "users", title: "Host or join a game", sub: "Open the multiplayer lobby", run: () => navigate("/multiplayer") },
  ]);
  let themeName = $derived(THEMES.find((t) => t.id === app.prefs.ui.theme)?.name || "Chrome Sunset");
  const leaveTv = () => { app.prefs.ui.tvMode = false; savePrefs(); };
  const exitItems = [
    { kind: "action", key: "x-leave", icon: "exit", title: "Leave TV mode", sub: "Press A to go back to the desktop layout", run: leaveTv },
    { kind: "action", key: "x-how", icon: "monitor", title: "Coming back later?", sub: "The TV mode button sits at the top of the desktop layout", run: leaveTv },
  ];
  let setItems = $derived([
    { kind: "action", key: "s-classic", icon: "exit", title: "Leave TV mode", sub: "Back to the desktop layout", run: leaveTv },
    { kind: "action", key: "s-theme", icon: "palette", title: `Theme: ${themeName}`, sub: "Press A for the next theme", run: nextTheme },
    { kind: "action", key: "s-search", icon: "search", title: "Search", sub: "Find any game", run: () => navigate("/search") },
    { kind: "action", key: "s-open", icon: "settings", title: "All settings", sub: "Controllers, video, sound, account", run: () => navigate("/settings") },
  ]);

  let items = $derived.by(() => {
    if (!cat) return [];
    if (cat.id === "exit") return exitItems;
    if (cat.id === "mp") return mpItems;
    if (cat.id === "settings") return setItems;
    if (cat.id === "search") return [queryItem, ...results];
    if (cat.systems && !openSys) return cat.systems.map((x) => ({ kind: "system", key: "s" + x.id, sys: x }));
    const l = lists[listId];
    return Array.isArray(l) ? l : [];
  });
  let loading = $derived(lists[listId] === "loading");
  let ii = $derived(Math.min(sel[listId] || 0, Math.max(0, items.length - 1)));
  let item = $derived(items[ii]);
  let game = $derived(item?.kind === "game" ? item.game : null);
  let sysItem = $derived(item?.kind === "system" ? item.sys : null);
  // games shown with their system's details, not the system name, inside a system
  let inSystem = $derived(listId?.startsWith("sys:"));
  let countNow = $derived(inSystem ? (openSys?.games ?? cat?.count) : null);

  $effect(() => { loadList(listId); });
  // keep the neighbors warm so moving across is instant
  $effect(() => { const n = cats[ci + 1]; if (n && !n.systems) loadList(n.id); });
  // and the highlighted system's games, so opening it is instant
  $effect(() => { if (sysItem) loadList("sys:" + sysItem.id); });

  // only the items around the selection are drawn (systems can have thousands)
  let before = $derived(items.slice(Math.max(0, ii - 3), ii));
  let after = $derived(items.slice(ii + 1, ii + 8));

  // ---------------------------------------------------------------- search
  let query = $state("");
  let results = $state([]);
  let searching = $state(false);
  let queryItem = $derived({ kind: "action", key: "q", icon: "search", title: query || "Type to search…",
    sub: query ? (searching ? "Searching…" : `${results.length} game${results.length === 1 ? "" : "s"} · A to edit`) : "Press A for the keyboard", run: openKb });
  let searchTimer;
  $effect(() => {
    const q = query.trim();
    clearTimeout(searchTimer);
    if (!q) { results = []; searching = false; return; }
    searching = true;
    searchTimer = setTimeout(async () => {
      try {
        const r = await api.get(`/api/games?q=${encodeURIComponent(q)}&limit=300`);
        if (q === query.trim()) results = r.sort((a, b) => a.sort_title.localeCompare(b.sort_title)).map(gameItem);
      } catch {} finally { if (q === query.trim()) searching = false; }
    }, 250);
  });

  // on-screen keyboard, driven by the D-pad
  const KB = [
    "1234567890".split(""),
    "QWERTYUIOP".split(""),
    "ASDFGHJKL'".split(""),
    "ZXCVBNM-.&".split(""),
    ["Space", "Delete", "Clear", "Done"],
  ];
  let kb = $state(false);
  let kr = $state(1), kc = $state(0);
  function openKb() { kb = true; }
  function closeKb() {
    kb = false;
    if (results.length) sel.search = 1;        // land on the first result
  }
  function kbKey(k) {
    if (k === "Space") query += " ";
    else if (k === "Delete") query = query.slice(0, -1);
    else if (k === "Clear") query = "";
    else if (k === "Done") closeKb();
    else query += k.toLowerCase();
  }
  // the bottom row's wide keys line up with these letter columns
  const WIDE_COL = [1, 5, 7, 9];
  const toWide = (c) => (c <= 3 ? 0 : c <= 5 ? 1 : c <= 7 ? 2 : 3);
  function kbMove(dr, dc) {
    const last = KB.length - 1;
    if (dc) { kc = (kc + dc + KB[kr].length) % KB[kr].length; return; }
    const from = kr;
    kr = (kr + dr + KB.length) % KB.length;
    if (kr === last && from !== last) kc = toWide(kc);
    else if (from === last && kr !== last) kc = WIDE_COL[kc];
  }
  function kbPress(key) {
    switch (key) {
      case "up": kbMove(-1, 0); break;
      case "down": kbMove(1, 0); break;
      case "left": kbMove(0, -1); break;
      case "right": kbMove(0, 1); break;
      case "a": kbKey(KB[kr][kc]); break;
      case "b": if (query) query = query.slice(0, -1); else kb = false; break;
      case "x": query += " "; break;
      case "y": query = ""; break;
      case "start": closeKb(); break;
      default: return false;
    }
    return true;
  }

  // ---------------------------------------------------------------- letters
  // LT/RT: first game of the previous/next letter ("#" for numbers and symbols)
  const letterOf = (it) => {
    if (it?.kind !== "game") return null;
    const c = (it.game.sort_title || it.game.title || "").trim().charAt(0).toUpperCase();
    return c >= "A" && c <= "Z" ? c : "#";
  };
  let flash = $state(null);
  let flashTimer;
  function showLetter(l) {
    flash = l;
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => (flash = null), 700);
  }
  function jumpLetter(d) {
    if (!items.length) return;
    // Home is in recently-played order, not A-Z: the triggers page through it
    if (listId === "home" || listId === "mp" || listId === "settings") return moveItem(d * 8);
    const cur = letterOf(items[ii]);
    if (cur === null) return moveItem(d);   // e.g. the search line: on to the results
    let j = ii;
    if (d > 0) {
      while (j < items.length && letterOf(items[j]) === cur) j++;
      if (j >= items.length) return;
    } else {
      // back to the start of this letter's run, then to the start of the one before
      while (j > 0 && letterOf(items[j - 1]) === cur) j--;
      if (j === 0) return;
      const prev = letterOf(items[j - 1]);
      j--;
      while (j > 0 && letterOf(items[j - 1]) === prev) j--;
    }
    sel[listId] = j;
    showLetter(letterOf(items[j]));
  }

  // ---------------------------------------------------------------- input
  function moveCat(d) { ci = (ci + d + cats.length) % cats.length; }
  function moveItem(d) {
    if (!items.length) return;
    sel[listId] = Math.max(0, Math.min(items.length - 1, ii + d));
  }
  function activate() {
    if (!item) return;
    if (item.kind === "system") { opened[cat.id] = item.sys.id; return; }
    if (item.kind === "game") launch(item.game.id, { slot: 0 });
    else item.run();
  }
  function nextTheme() {
    const i = THEMES.findIndex((t) => t.id === app.prefs.ui.theme);
    app.prefs.ui.theme = THEMES[(i + 1) % THEMES.length].id;
    savePrefs();
  }
  // the crossbar only drives input when it's on screen by itself
  const active = () => app.playing === null && app.sheet === null && route.path === "/";

  // this controller's own names for the menu buttons
  let keyName = $derived.by(() => {
    const s = STYLES[app.padStyle] || STYLES.xbox, m = menuKeys(app.padStyle);
    return { ok: s.face[m.ok[0]], back: s.face[m.back], x: s.face.west, y: s.face.north };
  });
  function press(key) {
    if (!active()) return false;
    if (kb) return kbPress(key);
    switch (key) {
      case "lt": jumpLetter(-1); break;
      case "rt": jumpLetter(1); break;
      case "left": moveCat(-1); break;
      case "right": moveCat(1); break;
      case "up": moveItem(-1); break;
      case "down": moveItem(1); break;
      case "lb": moveItem(-8); break;
      case "rb": moveItem(8); break;
      case "a": activate(); break;
      case "x": if (game) app.sheet = game.id; break;
      case "y": if (game) toggleFav(game); break;
      case "b": if (openSys) { const id = cat.id; const keep = cat.systems.findIndex((x) => x.id === opened[id]); delete opened[id]; sel[id] = keep; } else sel[listId] = 0; break;
      case "start": ci = cats.length - 1; break;
      case "search": ci = cats.findIndex((c) => c.id === "search"); kb = true; break;
      default: return false;
    }
    return true;
  }

  const KEYS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", Enter: "a", PageUp: "lb", PageDown: "rb", Home: "b", f: "y", i: "x", "[": "lt", "]": "rt", "/": "search" };
  let clock = $state("");
  // every time TV mode opens: say how to get out again (the most asked question)
  let intro = $state(true);
  setTimeout(() => (intro = false), 9000);
  onMount(() => {
    setPadOverride(press);
    const onKey = (e) => {
      if (e.target.closest?.("input, textarea, select")) return;
      if (kb && active()) {
        if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) { query += e.key.toLowerCase(); e.preventDefault(); return; }
        if (e.key === "Backspace") { query = query.slice(0, -1); e.preventDefault(); return; }
        if (e.key === "Enter" || e.key === "Escape") { closeKb(); e.preventDefault(); return; }
      }
      const k = KEYS[e.key];
      if (k && press(k)) e.preventDefault();
    };
    const onWheel = (e) => { if (active() && Math.abs(e.deltaY) > 4) moveItem(e.deltaY > 0 ? 1 : -1); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("wheel", onWheel, { passive: true });
    const tick = () => (clock = new Date().toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }));
    tick();
    const t = setInterval(tick, 15000);
    return () => { setPadOverride(null); window.removeEventListener("keydown", onKey); window.removeEventListener("wheel", onWheel); clearInterval(t); };
  });

  const meta = (g) => [g.year, g.genre, g.players && g.players > 1 ? `${g.players} players` : null].filter(Boolean).join(" · ");
  const sysSub = (x) => `${x.games.toLocaleString()} games${x.certified ? " · ★ Certified" : x.lockstep ? " · ☆ Lockstep Certified" : ""}`;
  const sysName = (id) => app.systems.find((s) => s.id === id)?.name || "";
</script>

<div class="xmb" style:--snap={game?.snap ? `url(${media(game.snap)})` : "none"}>
  <div class="bg" aria-hidden="true">
    <div class="snap"></div>
    <svg class="waves" viewBox="0 0 1600 400" preserveAspectRatio="none">
      <path class="w1" d="M0 220 C 200 120, 400 320, 800 210 S 1400 120, 1600 220 L 1600 400 L 0 400 Z" />
      <path class="w2" d="M0 260 C 250 340, 500 170, 800 250 S 1350 330, 1600 240 L 1600 400 L 0 400 Z" />
      <path class="w3" d="M0 300 C 300 240, 600 360, 900 290 S 1400 250, 1600 310" />
    </svg>
  </div>

  <header class="top">
    <Logo height={60} />
    <div class="status">
      <span class="beta">TV mode · Beta</span>
      <button class="exit" onclick={leaveTv} title="Back to the desktop layout"><Icon name="exit" size={20} /> Exit TV mode</button>
      <span class="clock">{clock}</span>
      <Avatar avatar={app.user?.avatar} name={app.user?.username} size={34} />
    </div>
  </header>

  {#if intro}
    <div class="intro" role="status">
      <b>Welcome to TV mode</b> <span class="beta">Beta</span>
      <div>To leave, press <kbd>◀</kbd> from Home and pick <b>Exit TV mode</b>, or click <b>Exit TV mode</b> at the top right.</div>
    </div>
  {/if}

  <!-- the crossbar: the selected category sits at a fixed spot, the rest slide past it -->
  <nav class="bar" aria-label="Categories">
    <div class="track" style:transform={`translateX(calc(var(--barX) - ${ci} * var(--step)))`}>
      {#each cats as c, i (c.id)}
        <button class="cat" class:on={i === ci} onclick={() => (ci = i)} aria-current={i === ci ? "true" : undefined} tabindex="-1">
          {#if c.sys}<span class="sysico" style:--icon={`url(/sys-icons/${artId(c.sys)}.png)`}></span>{:else}<Icon name={c.icon} size={44} />{/if}
          <span class="cat-name">{c.name}{#if i === ci && openSys}<span class="crumb">{" › "}{openSys.short || openSys.name}</span>{/if}</span>
        </button>
      {/each}
    </div>
  </nav>

  <!-- items: earlier ones fade upward above the bar, the selected one sits just below it -->
  <div class="col">
    <div class="above">
      {#each before as it (it.key)}
        <div class="row dim">
          {#if it.kind === "game" && it.game.cover}<img src={media(it.game.cover)} alt="" />{:else if it.kind === "system"}<span class="ph sys"><span class="sysico" style:--icon={`url(/sys-icons/${artId(it.sys.id)}.png)`}></span></span>{:else}<span class="ph"><Icon name={it.icon || "pad"} size={22} /></span>{/if}
          <span class="r-title">{it.kind === "game" ? it.game.title : it.kind === "system" ? it.sys.name : it.title}</span>
        </div>
      {/each}
    </div>
    <div class="below">
      {#if loading}
        <div class="row hint">Loading…</div>
      {:else if !items.length}
        <div class="row hint">{cat?.id === "fav" ? "No favorites yet: press Y on a game" : "Nothing here yet"}</div>
      {:else}
        {#key item.key}
          <button class="row cur" onclick={activate} tabindex="-1">
            {#if item.kind === "game" && item.game.cover}<img src={media(item.game.cover)} alt="" />
            {:else if item.kind === "system"}<span class="ph sys"><span class="sysico" style:--icon={`url(/sys-icons/${artId(item.sys.id)}.png)`}></span></span>
            {:else if item.cover}<img src={media(item.cover)} alt="" />
            {:else}<span class="ph"><Icon name={item.icon || "pad"} size={30} /></span>{/if}
            <span class="r-text">
              <span class="r-title">{item.kind === "game" ? item.game.title : item.kind === "system" ? item.sys.name : item.title}</span>
              <span class="r-sub">{item.kind === "game" ? (inSystem ? meta(item.game) : sysName(item.game.system_id)) : item.kind === "system" ? sysSub(item.sys) : item.sub}</span>
            </span>
          </button>
        {/key}
        {#each after as it, k (it.key)}
          <button class="row" style:--k={k} onclick={() => moveItem(k + 1)} tabindex="-1">
            {#if it.kind === "game" && it.game.cover}<img src={media(it.game.cover)} alt="" />
            {:else if it.kind === "system"}<span class="ph sys"><span class="sysico" style:--icon={`url(/sys-icons/${artId(it.sys.id)}.png)`}></span></span>
            {:else if it.cover}<img src={media(it.cover)} alt="" />
            {:else}<span class="ph"><Icon name={it.icon || "pad"} size={22} /></span>{/if}
            <span class="r-title">{it.kind === "game" ? it.game.title : it.kind === "system" ? it.sys.name : it.title}</span>
          </button>
        {/each}
      {/if}
    </div>
  </div>

  <!-- the selected game, big -->
  {#if sysItem}
    {#key sysItem.id}
      <aside class="detail">
        <img class="d-hw" src={`/systems/${artId(sysItem.id)}.webp`} alt="" onerror={(e) => (e.currentTarget.style.display = "none")} />
        <div class="d-sys">{sysItem.maker} · {sysItem.year}</div>
        <h1>{sysItem.name}</h1>
        <div class="d-meta">{sysItem.games.toLocaleString()} games</div>
        {#if sysItem.certified}<div class="d-cert">★ RcadeStation Certified</div>{:else if sysItem.lockstep}<div class="d-cert">☆ Lockstep Certified · online in the desktop app</div>{/if}
      </aside>
    {/key}
  {/if}
  {#if game}
    {#key game.id}
      <aside class="detail">
        {#if game.cover}<img class="d-cover" src={media(game.cover)} alt="" />{/if}
        <div class="d-sys">{sysName(game.system_id)}</div>
        <h1>{game.title}</h1>
        {#if meta(game)}<div class="d-meta">{meta(game)}</div>{/if}
        <div class="d-stats">
          {#if game.seconds}<span><Icon name="clock" size={18} /> {fmtTime(game.seconds)} played</span>{/if}
          {#if game.fav}<span class="fav">★ Favorite</span>{/if}
        </div>
      </aside>
    {/key}
  {/if}

  {#if flash}<div class="letter" aria-hidden="true">{flash}</div>{/if}

  {#if kb}
    <div class="kb" role="dialog" aria-label="Search keyboard">
      <div class="kb-q"><Icon name="search" size={26} /><span>{query}<i class="caret"></i></span></div>
      {#each KB as row, r}
        <div class="kb-row" class:wide={r === KB.length - 1}>
          {#each row as k, c}
            <button class="key" class:on={r === kr && c === kc} tabindex="-1" onclick={() => { kr = r; kc = c; kbKey(k); }}>{k}</button>
          {/each}
        </div>
      {/each}
      <div class="kb-hints"><span><b>{keyName.ok}</b> Type</span><span><b>{keyName.back}</b> Delete</span><span><b>{keyName.x}</b> Space</span><span><b>{keyName.y}</b> Clear</span><span><b>Start</b> Done</span></div>
    </div>
  {/if}

  <footer class="hints">
    <span><b>{keyName.ok}</b> {game ? "Play" : item?.key === "q" ? "Keyboard" : sysItem ? "Open" : "Select"}</span>
    {#if openSys}<span><b>{keyName.back}</b> {cat.name} systems</span>{/if}
    {#if game}<span><b>{keyName.x}</b> Details</span><span><b>{keyName.y}</b> {game.fav ? "Unfavorite" : "Favorite"}</span>{/if}
    <span><b>◀ ▶</b> Categories</span>
    {#if cat?.id === "home"}<span class="exit-hint"><b>◀</b> Exit TV mode</span>{/if}
    <span><b>LB RB</b> Page</span>
    <span><b>{app.padStyle === "m30" ? "Z" : "LT RT"}</b> Letter</span>
    {#if countNow}<span class="count">{(ii + 1).toLocaleString()} / {countNow.toLocaleString()}</span>{/if}
  </footer>
</div>

<style>
  .xmb { position: fixed; inset: 0; overflow: hidden; color: var(--text); --step: 150px; --barY: 30vh; --barX: 15vw; user-select: none; }

  /* background: the theme, the selected game's screenshot faint behind, slow waves */
  .bg { position: absolute; inset: 0; background: var(--backdrop); }
  .snap { position: absolute; inset: 0; background-image: var(--snap); background-size: cover; background-position: center; opacity: 0.16;
    filter: blur(2px) saturate(1.1); transition: background-image 0.4s; mask-image: linear-gradient(90deg, transparent 20%, #000 70%); }
  .waves { position: absolute; left: -10%; width: 120%; bottom: 0; height: 60vh; opacity: 0.9; }
  .waves path { transform-origin: center; }
  .w1 { fill: color-mix(in srgb, var(--accent) 14%, transparent); animation: drift 26s ease-in-out infinite alternate; }
  .w2 { fill: color-mix(in srgb, var(--accent-2) 11%, transparent); animation: drift 34s ease-in-out infinite alternate-reverse; }
  .w3 { fill: none; stroke: color-mix(in srgb, var(--sky) 35%, transparent); stroke-width: 1.5; animation: drift 20s ease-in-out infinite alternate; }
  @keyframes drift { from { transform: translateX(-4%) scaleY(0.92); } to { transform: translateX(4%) scaleY(1.08); } }

  .beta { font-size: 0.72rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; padding: 0.2rem 0.5rem; border-radius: 6px; background: var(--accent-2); color: #fff; }
  .exit { all: unset; cursor: pointer; display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.45rem 0.9rem; border-radius: 999px; font-weight: 600; font-size: 0.95rem;
    background: var(--surface); border: 1px solid var(--line); color: var(--text); }
  .exit:hover, .exit:focus-visible { background: var(--surface-2); border-color: var(--accent); }
  .intro { position: absolute; top: 12vh; left: 50%; transform: translateX(-50%); z-index: 5; max-width: min(760px, 90vw); padding: 1rem 1.5rem; border-radius: 16px;
    background: color-mix(in srgb, var(--bg) 88%, transparent); border: 1px solid color-mix(in srgb, var(--accent) 55%, transparent); box-shadow: 0 20px 60px -20px var(--accent);
    font-size: 1.1rem; text-align: center; animation: intro 9s ease forwards; pointer-events: none; }
  .intro div { margin-top: 0.4rem; color: var(--muted); }
  .intro b { color: var(--text); }
  .intro kbd { display: inline-grid; place-items: center; min-width: 1.8rem; height: 1.8rem; border-radius: 999px; background: var(--surface-2); color: var(--text); font: inherit; font-size: 0.85rem; }
  @keyframes intro { 0% { opacity: 0; transform: translate(-50%, -8px); } 6%, 85% { opacity: 1; transform: translate(-50%, 0); } 100% { opacity: 0; } }
  .exit-hint { color: var(--text); }
  .top { position: absolute; top: 2.2vh; left: 3vw; right: 3vw; display: flex; justify-content: space-between; align-items: center; z-index: 2; }
  .status { display: flex; gap: 1.2rem; align-items: center; font-size: 1.4rem; font-weight: 600; }

  /* crossbar */
  .bar { position: absolute; top: var(--barY); left: 0; right: 0; height: 120px; z-index: 2;
    mask-image: linear-gradient(90deg, transparent, #000 8%, #000 55%, transparent 92%); -webkit-mask-image: linear-gradient(90deg, transparent, #000 8%, #000 55%, transparent 92%); }
  .track { display: flex; transition: transform 0.28s cubic-bezier(.2,.8,.2,1); }
  .cat { all: unset; box-sizing: border-box; cursor: pointer; flex: none; width: var(--step); height: 120px; display: flex; flex-direction: column; align-items: center; justify-content: flex-start;
    gap: 0.5rem; color: var(--text); opacity: 0.45; transition: opacity 0.25s, transform 0.25s; transform: scale(0.82); transform-origin: center 30%; }
  .cat.on { opacity: 1; transform: scale(1.1); }
  .cat .sysico { width: 56px; height: 52px; background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  .cat-name { font-size: 1rem; font-weight: 700; opacity: 0; transition: opacity 0.25s; white-space: nowrap; text-shadow: 0 2px 10px rgba(0,0,0,.6); }
  .cat.on .cat-name { opacity: 1; }

  /* item column, under the selected category */
  .col { position: absolute; left: calc(var(--barX) - 10px); width: min(44vw, 760px); top: 0; bottom: 0; z-index: 2; pointer-events: none; }
  .col .row { pointer-events: auto; }
  .above { position: absolute; bottom: calc(100vh - var(--barY) + 8px); left: 0; right: 0; display: flex; flex-direction: column; gap: 0.6rem; }
  .below { position: absolute; top: calc(var(--barY) + 138px); bottom: 11vh; left: 0; right: 0; display: flex; flex-direction: column; gap: 0.55rem; overflow: hidden;
    mask-image: linear-gradient(180deg, #000 70%, transparent); -webkit-mask-image: linear-gradient(180deg, #000 70%, transparent); }
  .row { all: unset; box-sizing: border-box; cursor: pointer; display: flex; align-items: center; gap: 1.1rem; padding: 0.25rem 0.6rem; border-radius: 14px;
    opacity: calc(0.85 - var(--k, 0) * 0.1); }
  .row img { width: 46px; height: 60px; object-fit: contain; border-radius: 6px; flex: none; filter: drop-shadow(0 4px 10px rgba(0,0,0,.5)); }
  .row .ph { width: 46px; height: 46px; display: grid; place-items: center; border-radius: 12px; background: var(--surface-2); flex: none; }
  .r-title { font-size: 1.15rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-shadow: 0 2px 8px rgba(0,0,0,.5); }
  .row.dim { opacity: 0.32; }
  .row.hint { opacity: 0.6; font-size: 1.1rem; padding-left: 1rem; }
  .row.cur { opacity: 1; padding: 0.7rem 1.1rem 0.7rem 0.7rem; margin: 0.2rem 0 0.9rem; background: color-mix(in srgb, var(--surface-2) 80%, transparent);
    box-shadow: 0 0 0 2px color-mix(in srgb, var(--sky) 60%, transparent), 0 0 40px -6px var(--accent); backdrop-filter: blur(8px); animation: pop 0.18s ease-out; }
  .row.cur img { width: 92px; height: 120px; }
  .row.cur .ph { width: 72px; height: 72px; }
  .ph.sys .sysico { width: 70%; height: 70%; background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  .crumb { color: var(--sky); }
  .d-hw { width: min(26vw, 420px); max-height: 30vh; object-fit: contain; margin-bottom: 1rem; filter: drop-shadow(0 30px 40px rgba(0,0,0,.6)); }
  .d-cert { color: #ffd34d; font-weight: 700; margin-top: 0.3rem; }
  .r-text { display: grid; gap: 0.3rem; min-width: 0; }
  .row.cur .r-title { font-size: 1.6rem; font-weight: 800; white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; }
  .r-sub { color: var(--muted); font-size: 1rem; }
  @keyframes pop { from { transform: scale(0.96); opacity: 0.6; } to { transform: none; opacity: 1; } }

  /* detail */
  .detail { position: absolute; right: 5vw; top: calc(var(--barY) + 140px); width: min(32vw, 560px); z-index: 2; display: grid; justify-items: start; gap: 0.5rem;
    animation: fade 0.25s ease-out; }
  .d-cover { width: min(18vw, 280px); max-height: min(34vh, calc(100vh - var(--barY) - 140px - 3vh - 13rem));  /* text below stays clear of the hints */ object-fit: contain; border-radius: 12px; box-shadow: 0 30px 60px -16px rgba(0,0,0,.8); margin-bottom: 1rem; }
  .d-sys { color: var(--accent-2); font-weight: 700; font-size: 1rem; letter-spacing: 0.04em; }
  .detail h1 { margin: 0; font-size: clamp(1.8rem, 2.6vw, 2.8rem); line-height: 1.05; }
  .d-meta { color: var(--muted); font-size: 1.1rem; }
  .d-stats { display: flex; gap: 1.2rem; font-size: 1rem; color: var(--muted); margin-top: 0.3rem; }
  .d-stats span { display: inline-flex; gap: 0.4rem; align-items: center; }
  .fav { color: #ffd34d; }
  @keyframes fade { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }

  .letter { position: absolute; left: calc(var(--barX) - 9rem); top: calc(var(--barY) + 150px); z-index: 3; width: 7rem; height: 7rem; display: grid; place-items: center;
    font-size: 4.5rem; font-weight: 800; border-radius: 24px; background: color-mix(in srgb, var(--surface-solid, var(--bg)) 85%, transparent);
    box-shadow: 0 0 0 2px color-mix(in srgb, var(--sky) 50%, transparent), 0 20px 50px -10px rgba(0,0,0,.7); animation: pop 0.15s ease-out; }

  .kb { position: absolute; left: 50%; bottom: 9vh; transform: translateX(-50%); z-index: 4; display: grid; gap: 0.5rem; padding: 1.4rem; border-radius: 26px;
    background: color-mix(in srgb, var(--surface-solid, var(--bg)) 94%, transparent); border: 1px solid var(--line); box-shadow: 0 40px 90px -20px rgba(0,0,0,.85);
    backdrop-filter: blur(14px); animation: fade 0.18s ease-out; }
  .kb-q { display: flex; gap: 0.8rem; align-items: center; font-size: 1.6rem; font-weight: 700; padding: 0.4rem 0.8rem 0.9rem; border-bottom: 1px solid var(--line); margin-bottom: 0.4rem; min-height: 3.2rem; }
  .caret { display: inline-block; width: 3px; height: 1.6rem; margin-left: 2px; vertical-align: -0.25rem; background: var(--sky); animation: blink 1s steps(2) infinite; }
  @keyframes blink { 50% { opacity: 0; } }
  .kb-row { display: grid; grid-template-columns: repeat(10, 4.2rem); gap: 0.5rem; }
  .kb-row.wide { grid-template-columns: 2fr 1fr 1fr 1fr; }
  .key { all: unset; box-sizing: border-box; cursor: pointer; height: 4.2rem; display: grid; place-items: center; border-radius: 14px; font-size: 1.4rem; font-weight: 700;
    background: var(--surface-2); transition: transform 0.08s, background 0.12s; }
  .kb-row.wide .key { font-size: 1.1rem; }
  .key.on { background: var(--grad, var(--accent)); color: #fff; transform: scale(1.08); box-shadow: 0 0 30px -6px var(--accent); }
  .kb-hints { display: flex; gap: 1.4rem; justify-content: center; color: var(--muted); font-size: 0.95rem; margin-top: 0.6rem; }
  .kb-hints b { display: inline-grid; place-items: center; min-width: 1.7rem; height: 1.7rem; padding: 0 0.4rem; margin-right: 0.3rem; border-radius: 999px; background: var(--surface-2); color: var(--text); font-size: 0.8rem; }

  .hints { position: absolute; left: 3vw; right: 3vw; bottom: 3vh; z-index: 2; display: flex; gap: 2rem; align-items: center; font-size: 1.05rem; color: var(--muted); }
  .hints b { display: inline-grid; place-items: center; min-width: 1.9rem; height: 1.9rem; padding: 0 0.4rem; margin-right: 0.35rem; border-radius: 999px;
    background: var(--surface-2); color: var(--text); font-size: 0.85rem; }
  .hints .count { margin-left: auto; }
</style>
