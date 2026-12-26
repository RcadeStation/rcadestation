<script>
  // SOUND TEST: the soundtracks of the games in your library, played through the original
  // sound chips. A retro terminal: the directory of soundtracks, a game's track list, your
  // playlists, Discover, and the deck with a live scope for every chip channel.
  import { onMount, tick, untrack } from "svelte";
  import { api, media } from "../lib/api.js";
  import { app, toast, route } from "../lib/state.svelte.js";
  import { snd, current, playList, playAt, enqueue, toggle, next, prev, seek, setScopes, setShuffle, fmt, voiceTag, muteVoice, startRadio, setVolume, toggleMute } from "../lib/soundtest.svelte.js";
  import GamePicker from "../components/GamePicker.svelte";
  import ChannelScopes from "../components/ChannelScopes.svelte";
  import Icon from "../components/Icon.svelte";
  import { screen } from "../lib/phone.svelte.js";

  let tab = $state("library");            // library | lists | discover | upload
  // phones show one pane at a time: the list ("list"), or the soundtrack / playlist picked from it ("open");
  // the deck shrinks to a bar above the tab bar and opens full screen
  let mPane = $state("list");
  let deckOpen = $state(false);
  function setTab(t) { tab = t; mPane = "list"; }
  function toTop() { if (screen.phone) tick().then(() => document.querySelector(".st")?.scrollIntoView({ block: "start" })); }
  function backToList() {
    mPane = "list";
    tick().then(() => document.querySelector(".st .pane.dir .entry.on")?.scrollIntoView({ block: "center" }));
  }
  let games = $state([]);
  let loaded = $state(false);
  let filter = $state("");
  let sel = $state(null);                  // selected game id
  let detail = $state(null);               // its index
  let lists = $state([]);
  let openList = $state(null);
  let disco = $state(null);
  let addFor = $state(null);               // track waiting for "add to playlist"
  let booting = $state(!sessionStorage.getItem("rcade-st-booted"));
  let bootLines = $state([]);

  const indexes = new Map();               // gid -> index (cached for playlists / discover)

  // ---------------------------------------------------------------- search (tracks across every soundtrack)
  let results = $state(null);
  let showResults = $state(false);
  let searchT = 0;
  $effect(() => {
    const q = filter.trim();
    clearTimeout(searchT);
    if (q.length < 2) { results = null; showResults = false; return; }
    showResults = true;
    searchT = setTimeout(async () => {
      try { const r = await api.get(`/api/soundtest/search?q=${encodeURIComponent(q)}`); if (filter.trim() === q) results = r; } catch {}
    }, 220);
  });

  // ---------------------------------------------------------------- radio
  async function radio(gid) {
    try { await startRadio(gid); } catch (e) { toast(e.message, "error"); }
  }

  // ---------------------------------------------------------------- curators and admins add soundtracks
  let canManage = $derived(!!app.user?.is_admin || app.user?.rank === "curator");
  let upGame = $state(null);
  let upFiles = $state(null);
  let upSource = $state("vgmrips");
  let upUrl = $state("");
  let upBusy = $state(false);
  let upHas = $derived(upGame && games.some((g) => g.id === upGame.id));
  let upKind = $state("game");              // game: one in the library | album: a game this server doesn't have
  let upTitle = $state("");
  let upSystem = $state("");

  async function upload() {
    if (upKind === "album" && !upGame) return uploadAlbum();
    if (!upGame || !upFiles?.length) return;
    if (upHas && !confirm(`${upGame.title} already has a soundtrack. Replace it?`)) return;
    const fd = new FormData();
    for (const f of upFiles) fd.append("files", f, f.name);
    fd.append("source", upSource);
    fd.append("url", upUrl.trim());
    upBusy = true;
    try {
      const r = await api.post(`/api/soundtest/games/${upGame.id}/pack`, fd);
      toast(`${r.game}: ${r.tracks} ${r.tracks === 1 ? "track" : "tracks"} added`);
      const gid = upGame.id;
      indexes.delete(gid);
      games = (await api.get("/api/soundtest/library")).games;
      upFiles = null; upUrl = ""; upGame = null;
      filter = "";
      pick(gid);                           // straight to the new soundtrack, ready to play
    } catch (e) { toast(e.message, "error"); }
    finally { upBusy = false; }
  }

  // a soundtrack of its own, for a game not in the library: the name and system come from the files
  async function uploadAlbum() {
    if (!upFiles?.length) return;
    const fd = new FormData();
    for (const f of upFiles) fd.append("files", f, f.name);
    fd.append("title", upTitle.trim());
    fd.append("system_id", upSystem);
    fd.append("source", upSource);
    fd.append("url", upUrl.trim());
    upBusy = true;
    try {
      const r = await api.post("/api/soundtest/albums", fd);
      toast(`${r.game}: ${r.tracks} ${r.tracks === 1 ? "track" : "tracks"} added`);
      games = (await api.get("/api/soundtest/library")).games;
      upFiles = null; upUrl = ""; upTitle = ""; upSystem = "";
      filter = "";
      pick(r.gid);
    } catch (e) { toast(e.message, "error"); }
    finally { upBusy = false; }
  }

  // a date (and time) in the reader's own format
  function when(ts, time = true) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    return time ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : d.toLocaleDateString(undefined, { dateStyle: "medium" });
  }

  async function ripAgain(g) {
    if (!confirm(`Rip ${g.title} again? Its soundtrack is replaced when the new rip is done (track names start over).`)) return;
    try {
      await api.post(`/api/soundtest/rip/${g.id}`, {});
      toast("Ripping again: the new soundtrack replaces this one when it's done");
      pollRips();
    } catch (e) { toast(e.message, "error"); }
  }

  async function removePack(g) {
    if (!confirm(`Remove the soundtrack of ${g.title}? Playlists keep their place for it if it comes back.`)) return;
    try {
      await api.del(`/api/soundtest/games/${g.id}/pack`);
      indexes.delete(g.id);
      games = games.filter((x) => x.id !== g.id);
      if (sel === g.id) { sel = null; detail = null; }
    } catch (e) { toast(e.message, "error"); }
  }

  const SYS = { nes: "NES", fds: "FDS", snes: "SNES", sfc: "SFC", md: "GENESIS", genesis: "GENESIS", megadrive: "MEGADRIVE", sms: "SMS",
    gg: "GAMEGEAR", gb: "GAMEBOY", gbc: "GBC", pce: "PCENGINE", msx: "MSX", arcade: "ARCADE" };
  const sysTag = (id) => SYS[id] || (id || "").toUpperCase();
  const slug = (t) => t.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 34);

  let shown = $derived.by(() => {
    const f = filter.trim().toLowerCase();
    if (!f) return games;
    return games.filter((g) => g.title.toLowerCase().includes(f) || sysTag(g.system_id).toLowerCase().includes(f)
      || g.composers.some((c) => c.toLowerCase().includes(f)));
  });
  let totalTracks = $derived(games.reduce((n, g) => n + g.tracks, 0));

  // ---------------------------------------------------------------- how the list is arranged
  // Folders by system (the default), composer or sound chip, or one flat list A-Z or newest first.
  // Which folders are open is remembered; a search opens them all.
  const VIEWS = [["system", "SYSTEM"], ["composer", "COMPOSER"], ["chip", "CHIP"], ["az", "A–Z"], ["new", "NEW"]];
  let view = $state(localStorage.getItem("rcade-st-view") || "system");
  let openDirs = $state(new Set(JSON.parse(localStorage.getItem("rcade-st-open") || "[]")));
  function setView(v) { view = v; localStorage.setItem("rcade-st-view", v); }
  // one folder open at a time: opening one closes the others
  function toggleDir(k, el) {
    const s = openDirs.has(k) ? new Set() : new Set([k]);
    openDirs = s;
    // the folders above may have just closed: keep the one clicked under the pointer
    if (el) tick().then(() => el.scrollIntoView({ block: "nearest" }));
    localStorage.setItem("rcade-st-open", JSON.stringify([...s]));
  }
  const byTitle = (a, b) => a.title.localeCompare(b.title);
  const dirsOf = (g) => view === "system" ? [sysTag(g.system_id)]
    : view === "composer" ? (g.composers.length ? g.composers : ["UNKNOWN COMPOSER"])
    : [(g.chips || []).length ? g.chips.join(" + ") : "OTHER"];
  let groups = $derived.by(() => {
    if (view === "az") return [{ key: "", games: [...shown].sort(byTitle) }];
    if (view === "new") return [{ key: "", games: [...shown].sort((a, b) => (b.added || 0) - (a.added || 0)) }];
    const m = new Map();
    for (const g of shown) for (const d of dirsOf(g)) { if (!m.has(d)) m.set(d, []); m.get(d).push(g); }
    const last = (k) => k === "UNKNOWN COMPOSER" || k === "OTHER";
    return [...m.entries()].sort(([a], [b]) => last(a) - last(b) || a.localeCompare(b))
      .map(([key, gs]) => ({ key: `${view}:${key}`, name: key, games: gs.sort(byTitle) }));
  });
  // selecting a game (or switching view) opens its folder once; closing it afterwards is up to you
  $effect(() => {
    const id = sel, v = view;
    untrack(() => {
      const g = games.find((x) => x.id === id);
      if (!g || v === "az" || v === "new") return;
      const k = `${v}:${dirsOf(g)[0]}`;
      if (!openDirs.has(k)) toggleDir(k);
    });
  });
  let fav = $derived(lists.find((l) => l.kind === "fav"));
  let favKeys = $derived(new Set((fav?.items || []).map((i) => `${i.gid}|${i.file}|${i.track}`)));
  const key = (t) => `${t.gid}|${t.file}|${Math.max(0, t.track || 0)}`;

  async function gameIndex(gid) {
    if (!indexes.has(gid)) indexes.set(gid, api.get(`/api/soundtest/games/${gid}`).catch((e) => { indexes.delete(gid); throw e; }));
    return indexes.get(gid);
  }

  function tracksOf(idx) {
    const g = idx.game;
    return idx.tracks.map((t) => ({ gid: g.id, file: t.file, track: t.track, song: t.song, game: g.title, system: g.system_id,
      author: t.author || "", length: t.length || 0, cover: g.cover, unplayable: t.unplayable || null }));
  }

  // a disc's voice and sound-effect tracks: set aside (kept, not played), or put back as music
  async function setAside(t, aside) {
    try {
      await api.post(`/api/soundtest/games/${t.gid}/aside`, { file: t.file, aside });
      indexes.delete(t.gid);
      detail = await gameIndex(t.gid);
      toast(aside ? "Set aside: it won't play with the soundtrack" : "Back in the soundtrack");
    } catch (e) { toast(e.message, "error"); }
  }
  const asideOf = (idx) => (idx.aside || []).map((t) => ({ gid: idx.game.id, file: t.file, track: t.track, song: t.song, game: idx.game.title,
    system: idx.game.system_id, author: "", length: t.length || 0, cover: idx.game.cover, why: t.why }));

  async function pick(gid, open = true) {
    tab = "library"; sel = gid; detail = null; showResults = false;
    if (open) { mPane = "open"; deckOpen = false; toTop(); }
    try { detail = await gameIndex(gid); } catch (e) { toast(e.message, "error"); }
  }

  async function loadLists() {
    try { lists = (await api.get("/api/soundtest/lists")).lists; } catch {}
  }

  async function resolve(items) {
    const out = [];
    for (const it of items) {
      try {
        const idx = await gameIndex(it.gid);
        const t = tracksOf(idx).find((x) => x.file === it.file && Math.max(0, x.track || 0) === it.track);
        if (t) out.push(t);
      } catch {}
    }
    return out;
  }

  async function saveList(l) {
    try { await api.put(`/api/soundtest/lists/${l.id}`, { name: l.name, items: l.items }); } catch (e) { toast(e.message, "error"); }
  }

  async function toggleFav(t) {
    if (!fav) await loadLists();
    const k = key(t);
    const items = favKeys.has(k) ? fav.items.filter((i) => `${i.gid}|${i.file}|${i.track}` !== k)
      : [...fav.items, { gid: t.gid, file: t.file, track: Math.max(0, t.track || 0) }];
    fav.items = items;
    await saveList(fav);
  }

  async function addTo(l, t) {
    l.items = [...l.items, { gid: t.gid, file: t.file, track: Math.max(0, t.track || 0) }];
    await saveList(l);
    addFor = null;
    toast(`Added to ${l.name}`);
  }

  async function newList(t) {
    const name = prompt("Name the playlist", "My mix");
    if (name === null) return;
    try {
      const l = await api.post("/api/soundtest/lists", { name, items: t ? [{ gid: t.gid, file: t.file, track: Math.max(0, t.track || 0) }] : [] });
      lists = [...lists, l];
      addFor = null;
      if (t) toast(`Added to ${l.name}`);
    } catch (e) { toast(e.message, "error"); }
  }

  async function delList(l) {
    if (!confirm(`Delete the playlist "${l.name}"?`)) return;
    await api.del(`/api/soundtest/lists/${l.id}`).catch(() => {});
    lists = lists.filter((x) => x.id !== l.id);
    if (openList?.id === l.id) openList = null;
  }

  let openTracks = $state([]);
  async function showList(l) { openList = l; mPane = "open"; toTop(); openTracks = await resolve(l.items); }
  async function removeFromList(l, i) {
    l.items = l.items.filter((_, j) => j !== i);
    openTracks = openTracks.filter((_, j) => j !== i);
    await saveList(l);
  }

  // ---------------------------------------------------------------- discover
  async function loadDiscover() {
    if (!games.length) { disco = { rows: [] }; return; }
    let sig = { mine: [], server: [] };
    try { sig = await api.get("/api/soundtest/discover"); } catch {}
    const byId = new Map(games.map((g) => [g.id, g]));
    const rows = [];
    // more by the composers of what you play most
    const playedGames = [...new Set(sig.mine.map((p) => p.gid))].filter((id) => byId.has(id));
    const comps = [];
    for (const id of playedGames) for (const c of byId.get(id).composers) if (!comps.includes(c)) comps.push(c);
    for (const c of comps.slice(0, 3)) {
      const gs = games.filter((g) => g.composers.includes(c) && !playedGames.includes(g.id));
      if (gs.length) rows.push({ title: `MORE BY ${c.toUpperCase()}`, games: gs });
    }
    // composers with the most soundtracks here
    const count = new Map();
    for (const g of games) for (const c of g.composers) count.set(c, (count.get(c) || 0) + 1);
    const top = [...count.entries()].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]).slice(0, 2);
    for (const [c] of top) if (!rows.some((r) => r.title.endsWith(c.toUpperCase()))) rows.push({ title: `COMPOSER FILE: ${c.toUpperCase()}`, games: games.filter((g) => g.composers.includes(c)) });
    // what the server plays (counts only)
    const srv = [...new Set(sig.server.map((p) => p.gid))].filter((id) => byId.has(id)).map((id) => byId.get(id));
    if (srv.length) rows.push({ title: "MOST PLAYED ON THIS SERVER", games: srv.slice(0, 12) });
    // never heard
    const fresh = games.filter((g) => !playedGames.includes(g.id));
    if (fresh.length) rows.push({ title: "NOT HEARD YET", games: fresh.sort(() => Math.random() - 0.5).slice(0, 12) });
    disco = { rows, mine: sig.mine };
  }

  async function deepCut() {
    if (!games.length) return;
    const g = games[Math.floor(Math.random() * games.length)];
    const ts = tracksOf(await gameIndex(g.id));
    await playList(ts, Math.floor(Math.random() * ts.length));
  }

  async function playGame(gid, shuffle = false) {
    const ts = tracksOf(await gameIndex(gid)).filter((t) => !t.unplayable);
    if (!ts.length) { toast("None of these tracks can play yet: their sound chips are still coming to Sound Test.", "info"); return; }
    setShuffle(shuffle);
    playList(ts, shuffle ? Math.floor(Math.random() * ts.length) : 0);
  }
  function playTrack(list, i) {
    const t = list[i];
    if (t.unplayable) { toast(`Needs the ${t.unplayable.join(" and ")} sound chip${t.unplayable.length > 1 ? "s" : ""}: coming to Sound Test`, "info"); return; }
    if (isCur(t)) { toggle(); return; }
    const ok = list.filter((x) => !x.unplayable);
    playList(ok, ok.indexOf(t));
  }
  function focusSearch() { tab = "library"; tick().then(() => { const q = document.getElementById("st-q"); q?.focus(); q?.select(); }); }

  // ---------------------------------------------------------------- boot sequence
  const BOOT = ["RCADESTATION SOUND TEST", "SND-BIOS v1.0  (C) RCADESTATION", "", "PROBING SOUND CHIPS ...... OK",
    "MOUNTING /SND ............ OK", "DECRYPTING FREQUENCY TABLES ... OK", "", "> ACCESS GRANTED"];
  async function boot() {
    for (const l of BOOT) {
      if (!booting) return;
      bootLines = [...bootLines, l];
      await new Promise((r) => setTimeout(r, l ? 150 : 60));
    }
    await new Promise((r) => setTimeout(r, 450));
    skipBoot();
  }
  function skipBoot() { booting = false; sessionStorage.setItem("rcade-st-booted", "1"); }

  onMount(async () => {
    if (booting) boot();
    try { games = (await api.get("/api/soundtest/library")).games; } catch (e) { toast(e.message, "error"); }
    loaded = true;
    loadLists();
    const asked = +route.query.get("game");   // "Open in Sound Test" from a game's page
    if (asked) pick(asked);
    else if (games.length && !sel) pick(current()?.gid ?? games[0].id, false);
  });

  // ---------------------------------------------------------------- soundtracks being ripped right now
  // They sit in the list, pulsing, with a rough countdown; when one finishes it becomes a normal entry.
  let rips = $state([]);
  let ripTick = $state(0);           // seconds since the last poll, for a smooth countdown
  async function pollRips() {
    let next;
    try { next = (await api.get("/api/soundtest/rips")).rips; } catch { next = rips; }
    const done = rips.filter((r) => !next.find((n) => n.gid === r.gid));
    rips = next; ripTick = 0;
    if (done.length) {
      try { games = (await api.get("/api/soundtest/library")).games; } catch {}
      // a re-rip replaced a soundtrack that was already here: drop the old track list and show the new one
      for (const r of done) indexes.delete(r.gid);
      if (done.some((r) => r.gid === sel)) pick(sel, false);
    }
  }
  onMount(() => {
    pollRips();
    const poll = setInterval(pollRips, 5000);
    const sec = setInterval(() => ripTick++, 1000);
    return () => { clearInterval(poll); clearInterval(sec); };
  });
  // how far along, 0-100: time spent over time spent + the rough time left, so the bar keeps creeping between polls
  function ripDone(r) {
    if (r.state === "queued" || r.eta_s == null) return 0;
    const spent = r.pct, left = Math.max(1, r.eta_s - ripTick);
    const est = r.pct >= 8 ? 100 - (100 - r.pct) * left / Math.max(1, r.eta_s) : r.pct;
    return Math.min(99, Math.max(2, Math.round(Math.max(spent, est))));
  }

  // ---------------------------------------------------------------- naming a ripped soundtrack
  // Rips go live as "Track 1, 2…"; a curator approves (or types) the real names.
  let naming = $state(null);               // { file: title } while the panel is open
  let namingBusy = $state(false);
  let ripNames = $derived(detail?.pack?.rip ? (detail.pack.names || { status: "none" }) : null);
  function openNaming(fresh = false) {
    // (fresh: just looked up again, so the new suggestions replace the names given before; CANCEL keeps those)
    const sug = ripNames?.suggest || {}, given = fresh ? {} : detail.pack?.titles || {};
    naming = Object.fromEntries(detail.tracks.map((t) => [t.file, given[t.file] ?? sug[t.file]?.title ?? ""]));
  }
  async function lookupNames() {
    namingBusy = true;
    try {
      const r = await api.post(`/api/soundtest/games/${detail.game.id}/names/lookup`, {});
      indexes.delete(detail.game.id);
      detail = await gameIndex(detail.game.id);
      if (r.found) openNaming(true); else toast("No soundtrack album for this game on MusicBrainz yet");
    } catch (e) { toast(e.message, "error"); }
    namingBusy = false;
  }
  async function saveNames() {
    namingBusy = true;
    try {
      await api.post(`/api/soundtest/games/${detail.game.id}/names`, { titles: naming });
      naming = null;
      indexes.delete(detail.game.id);
      detail = await gameIndex(detail.game.id);
      games = (await api.get("/api/soundtest/library")).games;
      toast("Track names saved");
    } catch (e) { toast(e.message, "error"); }
    namingBusy = false;
  }

  $effect(() => { if (tab === "discover" && !disco && loaded) loadDiscover(); });

  function onKey(e) {
    if (booting) { skipBoot(); return; }
    if (e.target.closest?.("input, textarea, select")) {
      if (e.key === "Escape" && e.target.id === "st-q") { filter = ""; e.target.blur(); }
      return;
    }
    if (e.key === "Escape" && deckOpen) { deckOpen = false; return; }
    if (e.key === "/") { e.preventDefault(); focusSearch(); return; }
    if (e.key === " ") { e.preventDefault(); toggle(); }
    else if (e.key === "n") next();
    else if (e.key === "m") toggleMute();
    else if (e.key === "+" || e.key === "=") setVolume(snd.volume + 0.05);   // arrows stay for moving around the page
    else if (e.key === "-") setVolume(snd.volume - 0.05);
    else if (e.key === "p") prev();
    else if (/^[1-8]$/.test(e.key) && snd.voices >= +e.key) muteVoice(+e.key - 1);
  }

  let cur = $derived(current());
  let pct = $derived(snd.dur > 0 ? Math.min(100, (snd.pos / snd.dur) * 100) : 0);
  function seekBar(e) {
    if (!(snd.dur > 0)) return;
    const r = e.currentTarget.getBoundingClientRect();
    seek(((e.clientX - r.left) / r.width) * snd.dur);
  }
  const isCur = (t) => cur && cur.gid === t.gid && cur.file === t.file && (cur.track || 0) === (t.track || 0);
  // the open album is the one playing (not a radio station): PLAY ALL turns into its play/pause
  let albumHere = $derived(!!detail && !snd.radio && current()?.gid === detail.game.id);
</script>

<svelte:window onkeydown={onKey} />

<div class="st" class:phone={screen.phone} class:hasbar={screen.phone && !!cur}>

  {#if booting}
    <button class="boot" onclick={skipBoot} aria-label="Skip">
      {#each bootLines as l}<div class="bl">{l || " "}</div>{/each}<span class="cursor">█</span>
    </button>
  {/if}

  <header class="head">
    <h1 class="title"><span class="glyph">▚</span> SOUND TEST</h1>
    <div class="stats">{games.length} SOUNDTRACKS · {totalTracks} TRACKS</div>
    <nav class="tabs" role="tablist" aria-label="Sound Test">
      <button role="tab" aria-selected={tab === "library"} class:on={tab === "library"} onclick={() => setTab("library")}><Icon name="music" size={15} /> LIBRARY</button>
      <button role="tab" aria-selected={tab === "lists"} class:on={tab === "lists"} onclick={() => { setTab("lists"); loadLists(); }}><Icon name="list" size={15} /> PLAYLISTS</button>
      <button role="tab" aria-selected={tab === "discover"} class:on={tab === "discover"} onclick={() => setTab("discover")}><Icon name="star" size={15} /> DISCOVER</button>
      {#if canManage}<button role="tab" aria-selected={tab === "upload"} class:on={tab === "upload"} onclick={() => setTab("upload")}><Icon name="upload" size={15} /> UPLOAD</button>{/if}
    </nav>
  </header>

  <div class="body" data-tab={tab} data-m={mPane} class:searching={showResults}>
    {#if tab === "library"}
      <section class="pane dir">
        <label class="prompt"><span>&gt;</span><input id="st-q" bind:value={filter} placeholder="search tracks, games, composers  ( / )" spellcheck="false" autocomplete="off" aria-label="Search Sound Test" />
          {#if filter}<button class="mini" onclick={() => (filter = "")} aria-label="Clear search"><Icon name="close" size={14} /></button>{/if}</label>
        <div class="path">/SND/ — {shown.length} ENTRIES</div>
        <div class="views" role="group" aria-label="Arrange by">
          {#each VIEWS as [v, label]}<button class:on={view === v} aria-pressed={view === v} onclick={() => setView(v)}>{label}</button>{/each}
        </div>
        {#if loaded && !games.length}
          <div class="empty">NO SOUNDTRACKS YET.<br /><br />Sound Test lists the soundtracks of games in this library once their music has been added.</div>
        {/if}
        <ul class="entries">
          {#each rips.filter((r) => !games.some((g) => g.id === r.gid)) as r (r.gid)}
            <li><div class="entry ripping" title={r.step} aria-live="polite">
              <span class="sys">{sysTag(r.system_id)}/</span><span class="nm">{slug(r.title)}</span>
              <span class="ripbar" role="progressbar" aria-label="Ripping the soundtrack" aria-valuemin="0" aria-valuemax="100" aria-valuenow={ripDone(r)}><span style:width={`${ripDone(r)}%`}></span></span>
            </div></li>
          {/each}
          {#each groups as d (d.key)}
            {@const open = !d.key || !!filter.trim() || openDirs.has(d.key)}
            {#if d.key}
              <li><button class="entry dirh" aria-expanded={open} onclick={(e) => toggleDir(d.key, e.currentTarget)}>
                <span class="sys">{open ? "▾" : "▸"}</span><span class="nm">{slug(d.name)}/</span><span class="n">{d.games.length}</span>
                {#if !open && d.games.some((g) => cur?.gid === g.id) && snd.playing}<span class="eq">♪</span>{/if}
              </button></li>
            {/if}
            {#if open}
              {#each d.games as g (g.id)}
                {@const rr = rips.find((r) => r.gid === g.id)}
                <li><button class="entry" class:in={!!d.key} class:on={sel === g.id} onclick={() => pick(g.id)}>
                  {#if view !== "system"}<span class="sys">{sysTag(g.system_id)}/</span>{/if}<span class="nm">{slug(g.title)}</span>
                  {#if rr}<span class="ripbar" role="progressbar" aria-label="Ripping again" title={rr.step} aria-valuemin="0" aria-valuemax="100" aria-valuenow={ripDone(rr)}><span style:width={`${ripDone(rr)}%`}></span></span>
                  {:else}<span class="n">{g.unplayable ? `${g.tracks - g.unplayable}/` : ""}{g.tracks}</span>{/if}
                  {#if cur?.gid === g.id && snd.playing}<span class="eq">♪</span>{/if}
                </button></li>
              {/each}
            {/if}
          {/each}
        </ul>
      </section>

      <section class="pane game">
        {#if screen.phone && !showResults}<button class="back" onclick={backToList}><Icon name="prev" size={18} /> ALL SOUNDTRACKS</button>{/if}
        {#if showResults}
          <div class="gpath">SEARCH: "{filter.trim()}"</div>
          {#if !results}
            <div class="empty">SEARCHING<span class="cursor">█</span></div>
          {:else if !results.tracks.length && !results.games.length}
            <div class="empty">NO MATCH. Try a game, a track name or a composer.</div>
          {:else}
            {#if results.games.length}
              <h3 class="row-t">SOUNDTRACKS ({results.games.length})</h3>
              <ul class="entries">
                {#each results.games as g (g.id)}
                  <li class="res-g">
                    <button class="entry" onclick={() => pick(g.id)}><span class="sys">{sysTag(g.system_id)}/</span><span class="nm">{slug(g.title)}</span><span class="n">{g.tracks}</span></button>
                    <button class="mini" onclick={() => radio(g.id)} aria-label="Start {g.title} radio" title="Radio"><Icon name="radio" size={16} /></button>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if results.tracks.length}
              <h3 class="row-t">TRACKS ({results.tracks.length}{results.tracks.length >= 200 ? "+" : ""})</h3>
              <ol class="tracks">
                {#each results.tracks as t, i}
                  <li class:playing={isCur(t)}>
                    <button class="tr" onclick={() => playTrack(results.tracks, i)}>
                      <span class="no">{sysTag(t.system).slice(0, 4)}</span>
                      <span class="song">{isCur(t) ? "▶ " : ""}{t.song} <span class="from">— {t.game}</span></span>
                      <span class="dots"></span><span class="len">{fmt(t.length)}</span>
                    </button>
                    <button class="mini" class:fav={favKeys.has(key(t))} onclick={() => toggleFav(t)} aria-label="Favorite">{favKeys.has(key(t)) ? "♥" : "♡"}</button>
                    <button class="mini" onclick={() => (addFor = t)} aria-label="Add to playlist">+</button>
                  </li>
                {/each}
              </ol>
            {/if}
          {/if}
        {:else if detail}
          <div class="ghead">
            {#if detail.game.cover}<img src={media(detail.game.cover)} alt="" />{/if}
            <div>
              <div class="gpath">/SND/{sysTag(detail.game.system_id)}/{slug(detail.game.title)}/</div>
              <h2>{detail.game.title}</h2>
              <div class="meta">
                {sysTag(detail.game.system_id)}{detail.game.year ? ` · ${detail.game.year}` : ""}{detail.game.developer ? ` · ${detail.game.developer}` : ""}
              </div>
              {#if detail.composers?.length}<div class="meta">MUSIC: {detail.composers.join(", ")}</div>{/if}
              {#if tracksOf(detail).some((t) => t.unplayable)}
                <div class="nochip-note">⚠ {tracksOf(detail).filter((t) => t.unplayable).length} of {detail.tracks.length} tracks use sound chips Sound Test can't play yet
                  ({[...new Set(tracksOf(detail).flatMap((t) => t.unplayable || []))].join(", ")}). They're kept and will play once those chips are added.</div>
              {/if}
              <div class="acts">
                <!-- once this album is the one playing, PLAY ALL becomes its play/pause -->
                <button class="btn-t" class:on={albumHere} onclick={() => (albumHere ? toggle() : playGame(detail.game.id))}>
                  {#if albumHere && snd.playing}<Icon name="pause" size={16} /> PAUSE{:else if albumHere}<Icon name="play" size={16} /> RESUME{:else}<Icon name="play" size={16} /> PLAY ALL{/if}
                </button>
                <button class="btn-t" onclick={() => playGame(detail.game.id, true)}><Icon name="shuffle" size={16} /> SHUFFLE</button>
                <button class="btn-t" onclick={() => radio(detail.game.id)}><Icon name="radio" size={16} /> RADIO</button>
                <button class="btn-t" onclick={() => enqueue(tracksOf(detail))}><Icon name="plus" size={16} /> QUEUE</button>
                {#if canManage && detail.pack?.rip}
                  {@const rr = rips.find((r) => r.gid === detail.game.id)}
                  {#if rr}<button class="btn-t" disabled title={rr.step}><Icon name="refresh" size={16} /> {rr.state === "queued" ? "RIP QUEUED" : `RIPPING ${ripDone(rr)}%`}</button>
                  {:else}<button class="btn-t" onclick={() => ripAgain(detail.game)} title="Rip this game again (after a ripper update)"><Icon name="refresh" size={16} /> RIP AGAIN</button>{/if}
                {/if}
                {#if canManage}<button class="btn-t" onclick={() => removePack(detail.game)} title="Remove this soundtrack from Sound Test (a ripped one can be ripped again)"><Icon name="trash" size={16} /> REMOVE</button>{/if}
                <a class="btn-t" href={`/api/soundtest/games/${detail.game.id}/album`} download title="The soundtrack's own chip-music files (VGM, SPC, NSF…), named and in order, with a playlist and its credits"><Icon name="download" size={16} /> DOWNLOAD ALBUM</a>
                {#if canManage && ripNames}
                  <button class="btn-t" class:want={ripNames.status === "suggested"} onclick={() => (naming ? (naming = null) : openNaming())}>
                    <Icon name="check" size={16} /> {ripNames.status === "approved" ? "EDIT NAMES" : ripNames.status === "suggested" ? "APPROVE TRACK NAMES" : "NAME TRACKS"}
                  </button>
                {/if}
              </div>
              {#if detail.pack?.rip}
                <div class="meta ripped">RIPPED FROM THE GAME ({detail.pack.rip.board}){ripNames?.status === "approved" ? "" : ripNames?.status === "suggested" ? " · NAMES WAITING FOR A CURATOR" : ""}</div>
              {/if}
            </div>
          </div>
          {#if naming}
            <div class="naming">
              <div class="nhead">NAME THE TRACKS
                {#if ripNames?.release}<span>· suggested from <a href={ripNames.url} target="_blank" rel="noopener">{ripNames.release}</a> on {ripNames.source}{ripNames.licence ? ` (${ripNames.licence})` : ""}{#if Object.keys(ripNames.suggest || {}).length}, matched by song length. Only clear matches are filled in; pick the rest from the album's list by ear{:else}. It lists no song lengths to match, so pick the names from the album's list by ear{/if}</span>{/if}
                {#if ripNames?.known}<span>· {ripNames.known} {ripNames.known === 1 ? "name" : "names"} from the name list: approved before for this exact cartridge</span>{/if}
              </div>
              {#if ripNames?.album}
                <datalist id="st-album">
                  {#each ripNames.album.filter((n) => !Object.values(naming).includes(n)) as n}<option value={n}></option>{/each}
                </datalist>
              {/if}
              {#each detail.tracks as t, i}
                <label class="nrow">
                  <span class="no">{String(i + 1).padStart(2, "0")}</span>
                  <input bind:value={naming[t.file]} placeholder={ripNames?.album ? "Pick or type a name" : `Track ${i + 1}`} maxlength="120" list={ripNames?.album ? "st-album" : undefined} />
                  {#if ripNames?.suggest?.[t.file]}<span class="sure" title="How closely the song's length fits the album track">{Math.round(ripNames.suggest[t.file].sure * 100)}%</span>{/if}
                  <button type="button" class="mini" onclick={() => playTrack(tracksOf(detail), i)} aria-label="Listen">▶</button>
                </label>
              {/each}
              <div class="nacts">
                <button class="btn-t want" disabled={namingBusy} onclick={saveNames}><Icon name="check" size={16} /> APPROVE NAMES</button>
                <button class="btn-t" onclick={() => (naming = null)}>CANCEL</button>
                <button class="btn-t" disabled={namingBusy} onclick={lookupNames}>{ripNames?.suggest ? "LOOK UP AGAIN" : "LOOK UP NAMES"}</button>
                <span class="hint">Empty names stay "Track N".</span>
              </div>
            </div>
          {/if}
          <ol class="tracks">
            {#each tracksOf(detail) as t, i}
              <li class:playing={isCur(t)} class:nochip={t.unplayable}>
                <button class="tr" onclick={() => playTrack(tracksOf(detail), i)}>
                  <span class="no">{String(i + 1).padStart(2, "0")}</span>
                  <span class="song">{isCur(t) ? "▶ " : ""}{t.song}</span>
                  {#if t.unplayable}<span class="chip">NEEDS {t.unplayable.join(" + ")}</span>{/if}
                  <span class="dots"></span>
                  <span class="len">{fmt(t.length)}</span>
                </button>
                <button class="mini" class:fav={favKeys.has(key(t))} onclick={() => toggleFav(t)} aria-label="Favorite">{favKeys.has(key(t)) ? "♥" : "♡"}</button>
                <button class="mini" onclick={() => (addFor = t)} aria-label="Add to playlist">+</button>
                {#if canManage && detail.pack?.rip?.format === "CD audio"}
                  <button class="mini" onclick={() => setAside(t, true)} aria-label="Not music: set aside" title="Not music (a voice or sound effects): set aside">✕</button>
                {/if}
              </li>
            {/each}
          </ol>
          {#if detail.aside?.length}
            <details class="credits aside">
              <summary>SET ASIDE · {detail.aside.length} voice or sound {detail.aside.length === 1 ? "track" : "tracks"}, not played with the soundtrack</summary>
              <ol class="tracks">
                {#each asideOf(detail) as t, i}
                  <li class:playing={isCur(t)}>
                    <button class="tr" onclick={() => playTrack([t], 0)} title="Listen">
                      <span class="no">{t.file.slice(0, 2)}</span>
                      <span class="song">{isCur(t) ? "▶ " : ""}{t.song} <span class="why">· {t.why}</span></span>
                      <span class="dots"></span>
                      <span class="len">{fmt(t.length)}</span>
                    </button>
                    {#if canManage}<button class="btn-t small" onclick={() => setAside(t, false)}>IT'S MUSIC</button>{/if}
                  </li>
                {/each}
              </ol>
            </details>
          {/if}
          {#if detail.pack?.rip}
            {@const rip = detail.pack.rip}
            {@const rt = (rip.tracks || []).filter((t) => !(detail.pack.aside || {})[t.file])}
            {@const loops = rt.filter((t) => t.loop_s).length}
            {@const chips = games.find((x) => x.id === detail.game.id)?.chips || []}
            <details class="credits ripinfo" open>
              <summary>RIP DETAILS</summary>
              <dl class="rd">
                <dt>RIPPED BY</dt><dd>{detail.pack.by || "—"}</dd>
                <dt>RIPPED ON</dt><dd>{when(rip.ripped || detail.pack.added)}{rip.took_s ? ` · took ${Math.floor(rip.took_s / 60)} min ${rip.took_s % 60} s` : ""}</dd>
                <dt>FROM</dt><dd>{rip.file || rip.set} · {rip.board}</dd>
                {#if chips.length}<dt>SOUND CHIPS</dt><dd>{chips.join(" + ")}</dd>{/if}
                <dt>FORMAT</dt><dd>{rip.format === "CD audio" ? "CD audio: the disc's own audio tracks, as MP3"
                  : (rip.format || (rt[0]?.file?.endsWith(".spc") ? "SPC" : "VGM")) === "SPC"
                  ? "SPC: the sound chip's own memory and program, as the game left it"
                  : "VGM: every write the game made to its sound chips, in time"}</dd>
                <dt>SONGS</dt><dd>{rt.length} · {fmt(rt.reduce((a, t) => a + (t.length_s || 0), 0) * 1000)} in all · {loops} loop{rt.length - loops ? ` · ${rt.length - loops} play once or kept as an excerpt` : ""}</dd>
                {#if rip.tried}<dt>COMMANDS TRIED</dt><dd>{rip.tried} sound commands played one by one, {rt.length} kept as music</dd>{/if}
                {#if rip.rom}<dt>ROM</dt><dd class="sum">CRC32 {rip.rom.crc32} · SHA-1 {rip.rom.sha1}</dd>{/if}
                {#if rip.ripper || rip.mame}<dt>RIPPER</dt><dd>RcadeStation {rip.ripper || ""}{rip.mame ? ` · MAME ${rip.mame}` : ""}</dd>{/if}
                <dt>TRACK NAMES</dt><dd>{#if ripNames?.status === "approved"}approved by {ripNames.by || "a curator"}{ripNames.approved ? ` on ${when(ripNames.approved, false)}` : ""}{ripNames.release ? `, from ${ripNames.release} (${ripNames.source})` : ""}
                  {:else if ripNames?.status === "suggested"}suggested from {ripNames.release} ({ripNames.source}), waiting for a curator
                  {:else}not named yet{/if}</dd>
              </dl>
              <p class="rnote">Ripped from the game itself: it ran in MAME on this server, and every song it asks its sound chip for was recorded as the chip's instructions. Your browser plays them through an emulated chip, so this isn't a recording.</p>
            </details>
          {/if}
          {#if detail.pack?.url || detail.credits}
            <details class="credits" open>
              <summary>RIP CREDITS</summary>
              {#if detail.pack?.url}
                <p class="packlink"><a href={detail.pack.url} target="_blank" rel="noopener">▶ View this pack on {(() => { try { return new URL(detail.pack.url).hostname.replace(/^www\./, ""); } catch { return "its page"; } })()}</a>
                  <span>Thanks to the people who ripped and tagged this soundtrack.</span></p>
              {/if}
              {#if detail.credits}<pre>{detail.credits}</pre>{/if}
            </details>
          {/if}
        {:else if loaded && games.length}
          <div class="empty">SELECT A SOUNDTRACK</div>
        {/if}
      </section>
    {:else if tab === "lists"}
      <section class="pane dir">
        <div class="path">/SND/PLAYLISTS/</div>
        <ul class="entries">
          {#each lists as l (l.id)}
            <li><button class="entry" class:on={openList?.id === l.id} onclick={() => showList(l)}>
              <span class="sys">{l.kind === "fav" ? "♥" : "≡"}</span><span class="nm">{slug(l.name)}</span><span class="n">{l.items.length}</span>
            </button></li>
          {/each}
        </ul>
        <button class="btn-t wide" onclick={() => newList(null)}><Icon name="plus" size={16} /> NEW PLAYLIST</button>
      </section>
      <section class="pane game">
        {#if screen.phone}<button class="back" onclick={backToList}><Icon name="prev" size={18} /> PLAYLISTS</button>{/if}
        {#if openList}
          <div class="ghead plain">
            <div>
              <div class="gpath">/SND/PLAYLISTS/{slug(openList.name)}</div>
              <h2>{openList.name}</h2>
              <div class="acts">
                <button class="btn-t" disabled={!openTracks.length} onclick={() => { setShuffle(false); playList(openTracks, 0); }}><Icon name="play" size={16} /> PLAY</button>
                <button class="btn-t" disabled={!openTracks.length} onclick={() => { setShuffle(true); playList(openTracks, Math.floor(Math.random() * openTracks.length)); }}><Icon name="shuffle" size={16} /> SHUFFLE</button>
                {#if openList.kind !== "fav"}<button class="btn-t" onclick={() => delList(openList)}><Icon name="trash" size={16} /> DELETE</button>{/if}
              </div>
            </div>
          </div>
          {#if !openTracks.length}<div class="empty">EMPTY. Add tracks with ♡ or + in the library.</div>{/if}
          <ol class="tracks">
            {#each openTracks as t, i}
              <li class:playing={isCur(t)}>
                <button class="tr" onclick={() => playTrack(openTracks, i)}>
                  <span class="no">{String(i + 1).padStart(2, "0")}</span>
                  <span class="song">{t.song} <span class="from">— {t.game}</span></span>
                  <span class="dots"></span><span class="len">{fmt(t.length)}</span>
                </button>
                <button class="mini" onclick={() => removeFromList(openList, i)} aria-label="Remove">×</button>
              </li>
            {/each}
          </ol>
        {:else}
          <div class="empty">SELECT A PLAYLIST</div>
        {/if}
      </section>
    {:else if tab === "upload" && canManage}
      <section class="pane dir">
        <div class="path">/SND/ — {games.length} SOUNDTRACKS ON THIS SERVER</div>
        <div class="hint">Select one to open it in the library.</div>
        <ul class="entries">
          {#each games as g (g.id)}
            <li class="res-g">
              <button class="entry" onclick={() => pick(g.id)} title="Open {g.title}"><span class="sys">{sysTag(g.system_id)}/</span><span class="nm">{slug(g.title)}</span><span class="n">{g.tracks}</span></button>
              <button class="mini" onclick={() => playGame(g.id)} aria-label="Play {g.title}" title="Play"><Icon name="play" size={14} /></button>
              <button class="mini" onclick={() => { upKind = g.album ? "album" : "game"; upGame = g; }} aria-label="Replace the soundtrack of {g.title}" title="Replace"><Icon name="upload" size={14} /></button>
              <button class="mini" onclick={() => removePack(g)} aria-label="Remove the soundtrack of {g.title}" title="Remove">×</button>
            </li>
          {/each}
        </ul>
      </section>
      <section class="pane game up">
        <div class="gpath">/SND/UPLOAD/</div>
        <h2>Add a soundtrack</h2>
        <p class="note">Chip-music rips (VGM, VGZ, NSF, NSFe, SPC, GBS, HES, KSS, AY, SAP), as the pack's zip or loose files.
          Track names, composers and lengths are read from the files. Credit the rippers: link the pack's page.</p>
        <div class="kinds" role="radiogroup" aria-label="What the soundtrack is for">
          <button role="radio" aria-checked={upKind === "game"} class="btn-t" class:on={upKind === "game"} onclick={() => { upKind = "game"; }}>A GAME IN THIS LIBRARY</button>
          <button role="radio" aria-checked={upKind === "album"} class="btn-t" class:on={upKind === "album"} onclick={() => { upKind = "album"; upGame = null; }}>A GAME THAT ISN'T HERE</button>
        </div>
        {#if upKind === "album" && !upGame}
          <p class="note">Its own album in Sound Test, with the pack's cover. The name, system and year are read from the files; fill them in only if they're missing.</p>
          <div class="step">1. FILES</div>
          <input id="st-files" class="file" type="file" multiple accept=".zip,.vgm,.vgz,.nsf,.nsfe,.spc,.gbs,.hes,.kss,.ay,.sap,.m3u,.txt,.png,.jpg,.jpeg,.webp" onchange={(e) => (upFiles = e.currentTarget.files)} />
          <div class="step">2. ALBUM</div>
          <div class="row2">
            <input class="url" bind:value={upTitle} placeholder="game name (from the files)" spellcheck="false" />
            <select bind:value={upSystem} aria-label="System">
              <option value="">system (from the files)</option>
              {#each app.systems as s}<option value={s.id}>{s.name}</option>{/each}
            </select>
          </div>
        {/if}
        {#if upKind === "game"}<div class="step">1. GAME {#if upGame}<b>: {upGame.title}</b> <button class="btn-t" onclick={() => (upGame = null)}>CHANGE</button>{/if}</div>{/if}
        {#if upKind === "game" && !upGame}
          <div class="picker"><GamePicker onpick={(g) => (upGame = g)} /></div>
        {:else}
          {#if upGame}
          {#if upHas}<div class="warn">This {upGame.album ? "album" : "game"} already has a soundtrack: uploading replaces it.</div>{/if}
          <div class="step">2. FILES</div>
          <input id="st-files" class="file" type="file" multiple accept=".zip,.vgm,.vgz,.nsf,.nsfe,.spc,.gbs,.hes,.kss,.ay,.sap,.m3u,.txt{upGame.album ? ',.png,.jpg,.jpeg,.webp' : ''}" onchange={(e) => (upFiles = e.currentTarget.files)} />
          {/if}
          <div class="step">3. CREDIT</div>
          <div class="row2">
            <select bind:value={upSource}>
              <option value="vgmrips">vgmrips</option>
              <option value="snesmusic">SNESmusic.org</option>
              <option value="joshw">Project2612 / joshw</option>
              <option value="zophar">Zophar's Domain</option>
              <option value="own">My own rip</option>
              <option value="other">Other</option>
            </select>
            <input class="url" bind:value={upUrl} placeholder="pack page, https://…" spellcheck="false" />
          </div>
          <button class="btn-t go" disabled={!upFiles?.length || upBusy} onclick={upload}><Icon name="upload" size={16} /> {upBusy ? "UPLOADING…" : "UPLOAD"}</button>
        {/if}
      </section>
    {:else}
      <section class="pane full">
        <div class="path">/SND/DISCOVER/ — built from what you and this server listen to, and who composed it</div>
        <button class="btn-t" onclick={deepCut} disabled={!games.length}><Icon name="shuffle" size={16} /> RANDOM DEEP CUT</button>
        {#if !disco}
          <div class="empty">SCANNING<span class="cursor">█</span></div>
        {:else if !disco.rows.length}
          <div class="empty">NOTHING TO SUGGEST YET. Listen to a few soundtracks first.</div>
        {:else}
          {#each disco.rows as r}
            <h3 class="row-t">{r.title}</h3>
            <div class="row">
              {#each r.games as g (g.id)}
                <button class="tile" onclick={() => { tab = "library"; pick(g.id); }} ondblclick={() => playGame(g.id)}>
                  {#if g.cover}<img src={media(g.cover)} alt="" loading="lazy" />{:else}<div class="noart">{sysTag(g.system_id)}</div>{/if}
                  <span>{g.title}</span>
                </button>
              {/each}
            </div>
          {/each}
        {/if}
      </section>
    {/if}
  </div>

  <!-- phones: a slim bar for what's playing; tap it for the whole deck -->
  {#if screen.phone && !deckOpen && cur}
    <div class="mbar" role="region" aria-label="Now playing">
      <span class="mfill" style="width:{pct}%"></span>
      <button class="mtxt" onclick={() => (deckOpen = true)} aria-label="Open the deck">
        <span class="ms">{cur.song}</span><span class="mg">{cur.game}</span>
      </button>
      <button class="mb" onclick={toggle} aria-label={snd.playing ? "Pause" : "Play"}><Icon name={snd.playing ? "pause" : "play"} size={22} /></button>
      <button class="mb" onclick={() => next()} aria-label="Next"><Icon name="next" size={20} /></button>
    </div>
  {/if}

  <!-- the deck -->
  {#if !screen.phone || deckOpen}
  <section class="deck" class:idle={!cur} role={screen.phone ? "dialog" : undefined} aria-label={screen.phone ? "Deck" : undefined}>
    {#if screen.phone}<button class="dclose" onclick={() => (deckOpen = false)} aria-label="Close the deck"><Icon name="close" size={18} /></button>{/if}
    <div class="np">
      <div class="np-l">{#if snd.radio}<Icon name="radio" size={12} /> {snd.radio.name.toUpperCase()}{:else}NOW PLAYING{/if}</div>
      {#if cur}
        <button class="np-song" onclick={() => pick(cur.gid)} title="Open {cur.game}">{cur.song}</button>
        <button class="np-game" onclick={() => pick(cur.gid)}>{cur.game}{cur.author ? ` · ${cur.author}` : ""}</button>
      {:else}
        <div class="np-game">— NO SIGNAL —</div>
      {/if}
      {#if snd.error}<div class="err">ERR: {snd.error}</div>{/if}
      <div class="transport">
        <button onclick={prev} aria-label="Previous" disabled={!cur}><Icon name="prev" size={20} /></button>
        <button class="big" onclick={toggle} aria-label={snd.playing ? "Pause" : "Play"} disabled={!cur}><Icon name={snd.playing ? "pause" : "play"} size={24} /></button>
        <button onclick={() => next()} aria-label="Next" disabled={!cur}><Icon name="next" size={20} /></button>
        <button class:on={snd.shuffle} onclick={() => setShuffle(!snd.shuffle)} aria-label="Shuffle"><Icon name="shuffle" size={18} /></button>
        <button class:on={snd.repeat !== "off"} onclick={() => (snd.repeat = snd.repeat === "all" ? "one" : snd.repeat === "one" ? "off" : "all")} aria-label="Repeat: {snd.repeat}">
          <Icon name="repeat" size={18} />{#if snd.repeat === "one"}<small>1</small>{/if}
        </button>
      </div>
      <div class="vol">
        <button onclick={toggleMute} aria-label={snd.muted ? "Unmute" : "Mute"}><Icon name={snd.muted || snd.volume === 0 ? "mute" : "volume"} size={18} /></button>
        <input type="range" min="0" max="1" step="0.01" value={snd.muted ? 0 : snd.volume} oninput={(e) => setVolume(+e.currentTarget.value)} aria-label="Volume" style="--v:{(snd.muted ? 0 : snd.volume) * 100}%" />
        <span>{snd.muted ? "MUTE" : String(Math.round(snd.volume * 100)).padStart(3, " ")}</span>
      </div>
      <button class="bar" onclick={seekBar} aria-label="Seek" disabled={!(snd.dur > 0)}>
        <span class="fill" style="width:{pct}%"></span>
      </button>
      <div class="times"><span>{fmt(snd.pos)}</span><span>{snd.loading ? "LOADING" : snd.dur > 0 ? fmt(snd.dur) : "LOOP"}</span></div>
      <label class="scopes-t"><input type="checkbox" checked={snd.scopes} onchange={(e) => setScopes(e.currentTarget.checked)} /> CHANNEL SCOPES</label>
      <div class="keys" aria-hidden="true">SPACE play · N/P skip · / search · 1-8 mute</div>
    </div>
    <div class="scope-box">
      {#if snd.voices}
        <ChannelScopes />
      {:else}
        <div class="nosig">{cur ? "TUNING…" : "INSERT SOUNDTRACK"}</div>
      {/if}
    </div>
  </section>
  {/if}

  {#if addFor}
    <div class="pick" role="dialog" aria-label="Add to playlist">
      <div class="pick-box">
        <div class="path">ADD "{addFor.song}" TO …</div>
        {#each lists.filter((l) => l.kind !== "fav") as l}
          <button class="entry" onclick={() => addTo(l, addFor)}><span class="nm">{l.name}</span><span class="n">{l.items.length}</span></button>
        {/each}
        <button class="btn-t" onclick={() => newList(addFor)}><Icon name="plus" size={16} /> NEW PLAYLIST</button>
        <button class="btn-t" onclick={() => (addFor = null)}>CANCEL</button>
      </div>
    </div>
  {/if}
</div>

<style>
  /* Chrome Sunset's neon (#ff3fd8) is the hottest pink of all the themes: Sound Test, which is
     mostly that colour, uses a softer orchid there, about as bright as Vaporwave's. */
  :global([data-theme="sunset"]) .st { --neon: #e47fdc; }
  .st {
    /* The theme's neon is the accent only (title, what's playing, the scopes); text is the neon
       blended into the theme's own text colour so long reading stays easy on the eyes. */
    --hi: var(--neon, var(--accent));
    --ph: color-mix(in srgb, var(--hi) 38%, var(--text));
    --ph-dim: color-mix(in srgb, var(--hi) 28%, var(--muted));
    --ph-faint: color-mix(in srgb, var(--hi) 12%, transparent);
    --ph-soft: color-mix(in srgb, var(--hi) 15%, transparent);
    --mono: ui-monospace, "JetBrains Mono", "Cascadia Mono", Menlo, Consolas, monospace;
    position: relative; font-family: var(--mono); color: var(--ph);
    display: grid; grid-template-rows: auto 1fr auto; gap: 0.9rem;
    /* exactly one screen tall: long track lists scroll inside their panes, the deck stays put */
    height: calc(100dvh - var(--top-h, 78px) - 1.5rem); box-sizing: border-box;
    padding: 1.2rem 1.4rem; border: 1px solid var(--ph-faint); border-radius: 14px;
    background: radial-gradient(120% 90% at 50% 0%, color-mix(in srgb, var(--hi) 4%, var(--bg)), var(--bg) 70%);
    box-shadow: inset 0 0 120px rgba(0,0,0,0.35);
    overflow: hidden;
  }
  button { font-family: inherit; color: inherit; }
  .st :focus-visible { outline: 2px solid color-mix(in srgb, var(--hi) 70%, transparent); outline-offset: 1px; }
  .boot { all: unset; position: absolute; inset: 0; z-index: 10; background: var(--bg); padding: 2.5rem; cursor: pointer;
    font: 600 1.05rem/1.6 var(--mono); color: var(--ph); text-shadow: 0 0 6px color-mix(in srgb, var(--hi) 35%, transparent); white-space: pre; }
  .bl { animation: type 0.12s steps(12) both; overflow: hidden; }
  @keyframes type { from { width: 0; } to { width: 100%; } }
  .cursor { animation: blink 1s steps(1) infinite; }
  @keyframes blink { 50% { opacity: 0; } }

  .head { display: flex; align-items: center; gap: 1.2rem; flex-wrap: wrap; border-bottom: 1px dashed var(--ph-dim); padding-bottom: 0.8rem; }
  .title { margin: 0; font: 800 1.7rem/1 var(--mono); letter-spacing: 0.18em; color: var(--hi); text-shadow: 0 0 10px color-mix(in srgb, var(--hi) 35%, transparent); }
  .glyph { opacity: 0.8; }
  .stats { color: var(--ph-dim); font-size: 0.82rem; letter-spacing: 0.1em; }
  .tabs { margin-left: auto; display: flex; gap: 0.3rem; }
  .tabs button { all: unset; cursor: pointer; display: inline-flex; gap: 0.4rem; align-items: center; padding: 0.45rem 0.7rem; border-radius: 6px; letter-spacing: 0.08em; font-weight: 700; color: var(--ph-dim); font-family: var(--mono); }
  .tabs button.on, .tabs button:hover, .tabs button:focus-visible { color: var(--hi); background: var(--ph-soft); }

  .body { display: grid; grid-template-columns: minmax(260px, 340px) 1fr; gap: 1rem; min-height: 0; }
  .pane { min-height: 0; overflow: auto; border: 1px solid var(--ph-faint); border-radius: 8px; padding: 0.8rem; scrollbar-color: var(--ph-dim) transparent; }
  .pane.full { grid-column: 1 / -1; }
  .prompt { display: flex; gap: 0.5rem; align-items: center; font-weight: 700; margin-bottom: 0.6rem; }
  .prompt input { all: unset; flex: 1; font: inherit; color: var(--ph); caret-color: var(--ph); border-bottom: 1px dashed var(--ph-dim); padding: 0.2rem 0; }
  .prompt input::placeholder { color: var(--ph-dim); opacity: 0.6; }
  .path { color: var(--ph-dim); font-size: 0.78rem; letter-spacing: 0.08em; margin: 0.2rem 0 0.6rem; }
  .entries { list-style: none; margin: 0; padding: 0; }
  .entry.ripping { cursor: default; animation: ripfade 2.4s ease-in-out infinite; }
  .entry.ripping { align-items: center; }
  .ripbar { margin-left: auto; flex: 0 0 4.5rem; height: 3px; border-radius: 2px; background: var(--ph-soft); overflow: hidden; }
  .ripbar span { display: block; height: 100%; background: var(--hi); transition: width 1s linear; }
  @keyframes ripfade { 0%, 100% { opacity: 0.35; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .entry.ripping { animation: none; opacity: 0.7; } }
  .entry { all: unset; box-sizing: border-box; width: 100%; display: flex; gap: 0.3rem; align-items: baseline; padding: 0.28rem 0.45rem; border-radius: 4px; cursor: pointer; font-size: 0.86rem; font-family: var(--mono); }
  .entry .sys { color: var(--ph-dim); }
  .views { display: flex; flex-wrap: wrap; gap: 0.15rem 0.2rem; margin: -0.3rem 0 0.6rem; font-size: 0.72rem; letter-spacing: 0.08em; }
  .views button { all: unset; cursor: pointer; padding: 0.15rem 0.4rem; border-radius: 4px; color: var(--ph-dim); font-family: var(--mono); }
  .views button:hover, .views button:focus-visible { color: var(--ph); background: var(--ph-faint); }
  .views button.on { color: var(--hi); background: var(--ph-soft); }
  .entry.dirh { font-weight: 700; }
  .entry.dirh .sys { width: 1ch; }
  .entry.in { padding-left: 1.5rem; }
  a.btn-t { text-decoration: none; }
  .entry .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .entry .n { color: var(--ph-dim); font-size: 0.75rem; }
  .entry .eq { animation: blink 0.8s steps(1) infinite; }
  .entry:hover, .entry:focus-visible { background: var(--ph-faint); }
  .entry.on { background: var(--ph-soft); color: var(--hi); box-shadow: inset 2px 0 0 var(--hi); }
  .empty { color: var(--ph-dim); padding: 2rem 0.5rem; text-align: center; letter-spacing: 0.08em; line-height: 1.5; }

  .ghead { display: flex; gap: 1.1rem; align-items: flex-start; margin: -0.8rem -0.8rem 0.6rem; padding: 0.8rem 0.8rem 0.7rem;
    position: sticky; top: -0.8rem; z-index: 2; background: color-mix(in srgb, var(--bg) 94%, var(--hi)); border-bottom: 1px solid var(--ph-faint); }
  .ghead img { width: 128px; max-height: 150px; object-fit: contain; border: 1px solid var(--ph-faint); filter: saturate(0.6) contrast(1.05); image-rendering: auto; }
  .gpath { color: var(--ph-dim); font-size: 0.74rem; letter-spacing: 0.06em; }
  h2 { margin: 0.25rem 0 0.35rem; font: 800 1.45rem/1.15 var(--mono); }
  .meta { color: var(--ph-dim); font-size: 0.82rem; margin-bottom: 0.2rem; }
  .acts { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.7rem; }
  .btn-t.on { color: var(--hi); border-color: var(--hi); }
  .btn-t { all: unset; cursor: pointer; display: inline-flex; gap: 0.4rem; align-items: center; padding: 0.4rem 0.75rem; border: 1px solid var(--ph-dim); border-radius: 6px; font: 700 0.82rem var(--mono); letter-spacing: 0.08em; }
  .btn-t:hover, .btn-t:focus-visible { background: var(--ph-soft); color: var(--hi); border-color: var(--hi); }
  .btn-t:disabled { opacity: 0.4; cursor: default; }
  .btn-t.wide { margin-top: 0.8rem; width: 100%; box-sizing: border-box; justify-content: center; }

  .tracks { list-style: none; margin: 0; padding: 0; }
  .tracks li { display: flex; align-items: center; gap: 0.25rem; border-radius: 4px; }
  .tr { all: unset; box-sizing: border-box; cursor: pointer; flex: 1; min-width: 0; display: flex; gap: 0.6rem; align-items: baseline; padding: 0.32rem 0.45rem; border-radius: 4px; font: 0.9rem var(--mono); }
  .tr .no { color: var(--ph-dim); }
  .tr .song { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tr .from { color: var(--ph-dim); }
  .tr .dots { flex: 1; border-bottom: 1px dotted var(--ph-faint); transform: translateY(-3px); min-width: 1rem; }
  .tr .len { color: var(--ph-dim); }
  .tr:hover, .tr:focus-visible, li.playing .tr { background: var(--ph-faint); }
  li.playing .tr { font-weight: 800; color: var(--hi); }
  li.nochip .tr { opacity: 0.5; }
  .tr .chip { flex: none; font-size: 0.68rem; letter-spacing: 0.06em; color: var(--ph-dim); border: 1px solid var(--ph-faint); border-radius: 4px; padding: 0 0.35rem; }
  .nochip-note { margin-top: 0.4rem; font-size: 0.78rem; color: var(--gold, #f5c542); max-width: 70ch; line-height: 1.4; }
  .aside .why { color: var(--ph-dim); font-size: 0.85em; }
  .aside .btn-t.small { padding: 2px 8px; font-size: 0.8em; }
  .mini { all: unset; cursor: pointer; width: 30px; height: 30px; display: grid; place-items: center; border-radius: 4px; color: var(--ph-dim); font-family: var(--mono); }
  .mini:hover, .mini:focus-visible { color: var(--ph); background: var(--ph-faint); }
  .mini.fav { color: var(--hi); }
  .btn-t.want { color: var(--hi); border-color: var(--hi); background: var(--ph-soft); }
  .meta.ripped { margin-top: 0.5rem; font-size: 0.72rem; letter-spacing: 0.08em; }
  .naming { border: 1px solid var(--ph-dim); border-radius: 8px; padding: 0.8rem; margin-bottom: 0.8rem; }
  .nhead { font: 700 0.8rem var(--mono); letter-spacing: 0.1em; margin-bottom: 0.6rem; color: var(--hi); }
  .nhead span { font-weight: 400; letter-spacing: 0; color: var(--ph-dim); }
  .nhead a { color: var(--hi); }
  .nrow { display: flex; gap: 0.6rem; align-items: center; margin: 0.3rem 0; }
  .nrow .no { width: 2ch; color: var(--ph-dim); font-family: var(--mono); }
  .nrow input { flex: 1; background: transparent; border: 1px solid var(--ph-dim); border-radius: 6px; padding: 0.35rem 0.55rem; color: var(--ph); font: inherit; }
  .nrow input:focus { border-color: var(--hi); outline: none; }
  .nrow .sure { font: 0.72rem var(--mono); color: var(--ph-dim); width: 4ch; text-align: right; }
  .nacts { display: flex; gap: 0.6rem; align-items: center; margin-top: 0.7rem; }
  .nacts .hint { color: var(--ph-dim); font-size: 0.75rem; }
  .credits { margin-top: 1rem; color: var(--ph-dim); font-size: 0.8rem; }
  .credits summary { cursor: pointer; letter-spacing: 0.1em; }
  .credits pre { white-space: pre-wrap; font: inherit; color: var(--ph); }
  .rd { display: grid; grid-template-columns: max-content 1fr; gap: 0.35rem 1rem; margin: 0.7rem 0 0.5rem; }
  .rd dt { letter-spacing: 0.1em; color: var(--ph-dim); }
  .rd dd { margin: 0; color: var(--ph); min-width: 0; overflow-wrap: anywhere; }
  .rd .sum { font-size: 0.74rem; }
  .rnote { max-width: 72ch; line-height: 1.5; margin: 0.4rem 0 0; }
  .st.phone .rd { grid-template-columns: 1fr; gap: 0.1rem; }
  .st.phone .rd dd { margin-bottom: 0.45rem; }
  .credits a { color: var(--hi); }
  .packlink { display: flex; flex-wrap: wrap; gap: 0.3rem 0.9rem; align-items: baseline; }
  .packlink a { font-weight: 800; letter-spacing: 0.04em; text-decoration: none; border: 1px solid color-mix(in srgb, var(--hi) 45%, transparent); border-radius: 6px; padding: 0.25rem 0.6rem; }
  .packlink a:hover, .packlink a:focus-visible { background: var(--ph-soft); }

  .row-t { font: 800 0.9rem var(--mono); letter-spacing: 0.12em; margin: 1.3rem 0 0.6rem; }
  .row { display: flex; gap: 0.8rem; overflow-x: auto; padding-bottom: 0.4rem; }
  .tile { all: unset; cursor: pointer; flex: none; width: 128px; display: flex; flex-direction: column; gap: 0.35rem; font: 0.76rem var(--mono); }
  .tile img, .noart { width: 128px; height: 128px; object-fit: contain; border: 1px solid var(--ph-faint); border-radius: 6px; background: var(--ph-faint); }
  .noart { display: grid; place-items: center; color: var(--ph-dim); }
  .tile span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tile:hover img, .tile:focus-visible img { border-color: var(--hi); box-shadow: 0 0 12px -6px var(--hi); }

  .deck { display: grid; grid-template-columns: minmax(260px, 340px) 1fr; gap: 1rem; border-top: 1px dashed var(--ph-dim); padding-top: 0.9rem; }
  .np-l { color: var(--ph-dim); font-size: 0.72rem; letter-spacing: 0.2em; }
  .np-song, .np-game { all: unset; cursor: pointer; display: block; max-width: 100%; box-sizing: border-box; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .np-song { color: var(--hi); font: 800 1.15rem/1.25 var(--mono); margin-top: 0.25rem; }
  .np-game { color: var(--ph-dim); font: 0.82rem var(--mono); }
  .np-song:hover, .np-game:hover { text-decoration: underline; }
  .np-song:focus-visible, .np-game:focus-visible { outline: 2px solid color-mix(in srgb, var(--hi) 70%, transparent); }
  .keys { margin-top: 0.35rem; font-size: 0.68rem; color: var(--ph-dim); opacity: 0.75; letter-spacing: 0.04em; }
  .hint { color: var(--ph-dim); font-size: 0.74rem; margin: -0.3rem 0 0.6rem; }
  .prompt .mini { width: 24px; height: 24px; }
  .err { color: var(--bad, #ff5f5f); font-size: 0.8rem; margin-top: 0.3rem; }
  .transport { display: flex; gap: 0.35rem; align-items: center; margin: 0.6rem 0 0.5rem; }
  .transport button { all: unset; cursor: pointer; width: 38px; height: 38px; display: grid; place-items: center; border-radius: 8px; border: 1px solid var(--ph-faint); position: relative; }
  .transport button.big { width: 48px; height: 48px; border-color: var(--ph-dim); }
  .transport button:hover, .transport button:focus-visible { background: var(--ph-soft); color: var(--hi); }
  .transport button.on { border-color: color-mix(in srgb, var(--hi) 60%, transparent); color: var(--hi); }
  .transport button:disabled { opacity: 0.35; cursor: default; }
  .transport small { position: absolute; right: 4px; bottom: 2px; font-size: 0.6rem; }
  .vol { display: flex; align-items: center; gap: 0.5rem; margin: 0 0 0.6rem; font-size: 0.74rem; color: var(--ph-dim); }
  .vol button { all: unset; cursor: pointer; width: 30px; height: 30px; display: grid; place-items: center; border-radius: 6px; color: var(--ph); }
  .vol button:hover, .vol button:focus-visible { background: var(--ph-soft); color: var(--hi); }
  .vol span { width: 4ch; text-align: right; white-space: pre; }
  .vol input { flex: 1; appearance: none; -webkit-appearance: none; height: 6px; border-radius: 3px; cursor: pointer;
    background: linear-gradient(90deg, color-mix(in srgb, var(--hi) 70%, transparent) var(--v), var(--ph-faint) var(--v)); }
  .vol input::-webkit-slider-thumb { -webkit-appearance: none; width: 14px; height: 14px; border-radius: 3px; background: var(--ph); border: none; }
  .vol input::-moz-range-thumb { width: 14px; height: 14px; border-radius: 3px; background: var(--ph); border: none; }
  .bar { all: unset; display: block; width: 100%; height: 10px; border: 1px solid var(--ph-dim); border-radius: 2px; cursor: pointer; position: relative; overflow: hidden; }
  .bar .fill { position: absolute; inset: 0 auto 0 0; background: repeating-linear-gradient(90deg, color-mix(in srgb, var(--hi) 75%, transparent) 0 6px, transparent 6px 8px); }
  .times { display: flex; justify-content: space-between; font-size: 0.76rem; color: var(--ph-dim); margin-top: 0.3rem; }
  .scopes-t { display: inline-flex; gap: 0.4rem; align-items: center; font-size: 0.74rem; color: var(--ph-dim); margin-top: 0.5rem; letter-spacing: 0.08em; cursor: pointer; }
  .scopes-t input { accent-color: var(--hi); }
  .scope-box { min-height: 190px; height: 220px; border: 1px solid var(--ph-faint); border-radius: 8px; background: color-mix(in srgb, var(--bg) 70%, black); position: relative; }
  .nosig { position: absolute; inset: 0; display: grid; place-items: center; color: var(--ph-dim); letter-spacing: 0.3em; animation: blink 1.6s steps(1) infinite; }

  .res-g { display: flex; align-items: center; gap: 0.2rem; }
  .res-g .entry { flex: 1; min-width: 0; }
  .up .note { color: var(--ph-dim); font-size: 0.84rem; line-height: 1.5; max-width: 70ch; }
  .up .step { margin: 1.1rem 0 0.5rem; font-weight: 800; letter-spacing: 0.1em; display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap; }
  .up .picker { border: 1px solid var(--ph-faint); border-radius: 8px; padding: 0.6rem; max-height: 420px; overflow: auto; font-family: var(--font, inherit); text-shadow: none; color: var(--text); }
  .up .warn { color: var(--gold, #f5c542); font-size: 0.84rem; margin-top: 0.4rem; }
  .up .file { font: inherit; color: var(--ph); }
  .up .file::file-selector-button { font: 700 0.8rem var(--mono); color: var(--ph); background: transparent; border: 1px solid var(--ph-dim); border-radius: 6px; padding: 0.35rem 0.7rem; margin-right: 0.8rem; cursor: pointer; }
  .up .row2 { display: flex; gap: 0.5rem; flex-wrap: wrap; }
  .up select, .up .url { font: 0.86rem var(--mono); color: var(--ph); background: transparent; border: 1px solid var(--ph-dim); border-radius: 6px; padding: 0.4rem 0.6rem; }
  .up select option { background: var(--bg); }
  .up .url { flex: 1; min-width: 240px; }
  .up .go { margin-top: 1.2rem; }
  .up .kinds { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.9rem; }
  .up .kinds .on { border-color: var(--ph); color: var(--ph); box-shadow: 0 0 10px color-mix(in srgb, var(--ph) 35%, transparent); }
  .np-l :global(svg) { vertical-align: -2px; }
  .pick { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; background: rgba(0,0,0,0.6); }
  .pick-box { width: min(420px, 92vw); max-height: 70vh; overflow: auto; display: flex; flex-direction: column; gap: 0.4rem; padding: 1rem; border: 1px solid var(--ph-dim); border-radius: 10px; background: var(--bg); font-family: var(--mono); color: var(--ph); }

  /* short windows: smaller scopes and cover, more room for the track list */
  @media (max-height: 820px) and (min-width: 861px) {
    .scope-box { height: 160px; min-height: 150px; }
    .ghead img { width: 92px; max-height: 110px; }
    .ghead { position: static; }   /* not enough height to keep it pinned */
    .head { padding-bottom: 0.5rem; }
    .st { gap: 0.6rem; }
  }
  /* ---------------------------------------------------------------- phones (and touch screens on their side)
     One pane at a time, the page scrolls, big touch targets; the deck is a slim bar above the tab bar
     that opens full screen. */
  .back, .mbar, .dclose { display: none; }
  .st.phone { padding: 0.7rem 0.6rem; height: auto; overflow: visible; gap: 0.6rem; border-radius: 10px; }
  .st.phone.hasbar { margin-bottom: 4.2rem; }
  .st.phone .head { gap: 0.3rem 0.8rem; padding-bottom: 0.5rem; }
  .st.phone .title { font-size: 1.15rem; letter-spacing: 0.14em; }
  .st.phone .stats { font-size: 0.7rem; }
  .st.phone .tabs { margin: 0; width: 100%; overflow-x: auto; scrollbar-width: none; }
  .st.phone .tabs button { flex: 1 0 auto; justify-content: center; padding: 0.6rem 0.55rem; font-size: 0.74rem; }
  .st.phone { grid-template-columns: minmax(0, 1fr); }   /* or a long row of buttons widens the page */
  .st.phone .body { display: block; min-width: 0; }
  .st.phone .body > .pane + .pane { margin-top: 0.6rem; }
  .st.phone .pane { overflow: visible; padding: 0.6rem; }
  .st.phone .body[data-tab="library"][data-m="list"]:not(.searching) .pane.game,
  .st.phone .body[data-tab="lists"][data-m="list"] .pane.game,
  .st.phone .body[data-tab="library"][data-m="open"]:not(.searching) .pane.dir,
  .st.phone .body[data-tab="lists"][data-m="open"] .pane.dir { display: none; }
  /* searching: the prompt stays, the results take the list's place */
  .st.phone .body.searching .pane.dir > :not(.prompt) { display: none; }
  .st.phone .body.searching .pane.dir { border: 0; padding: 0; }
  .st.phone .prompt { font-size: 1rem; }
  .st.phone .prompt input { padding: 0.45rem 0; font-size: 16px; }   /* 16 px: iOS doesn't zoom in */
  .st.phone .views { font-size: 0.78rem; gap: 0.3rem; }
  .st.phone .views button { padding: 0.4rem 0.6rem; }
  .st.phone .entry { padding: 0.6rem 0.5rem; font-size: 0.9rem; align-items: center; }
  .st.phone .entry.in { padding-left: 1.4rem; }
  /* back to the list: a clear button that stays at the top of the screen while the tracks scroll */
  .st.phone .back { all: unset; box-sizing: border-box; display: flex; align-items: center; gap: 0.5rem; cursor: pointer; width: 100%;
    position: sticky; top: calc(var(--top-h, 60px) + 0.4rem); z-index: 4; margin: 0 0 0.8rem; padding: 0.75rem 0.9rem;
    font: 800 0.9rem var(--mono); letter-spacing: 0.1em; color: var(--hi); border: 1px solid color-mix(in srgb, var(--hi) 55%, transparent);
    border-radius: 8px; background: color-mix(in srgb, var(--bg) 88%, var(--hi)); box-shadow: 0 8px 18px -10px rgba(0,0,0,0.8); }
  .st.phone .back:hover, .st.phone .back:focus-visible, .st.phone .back:active { background: var(--ph-soft); }
  .st.phone .ghead { position: static; margin: 0 0 0.5rem; padding: 0 0 0.6rem; gap: 0.75rem; background: none; }
  .st.phone .ghead img { width: 72px; max-height: 90px; }
  .st.phone .ghead > div { min-width: 0; flex: 1; }
  .st.phone h2 { font-size: 1.12rem; }
  .st.phone .gpath { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  /* the album's buttons wrap onto more lines: a sideways-scrolling row hid Radio, Queue and Download album off-screen */
  .st.phone .acts { flex-wrap: wrap; gap: 0.4rem; }
  .st.phone .btn-t { flex: none; padding: 0.6rem 0.8rem; }
  .st.phone .tr { padding: 0.7rem 0.4rem; gap: 0.5rem; font-size: 0.9rem; }
  .st.phone .mini { width: 40px; height: 40px; flex: none; }
  /* search and playlist rows: the song on one line, its game under it */
  .st.phone .tr .song { white-space: normal; overflow-wrap: anywhere; }
  .st.phone .tr .from { display: block; font-size: 0.78rem; margin-top: 0.1rem; }
  .st.phone .nrow { flex-wrap: wrap; }
  .st.phone .nrow input { font-size: 16px; min-width: 0; }
  .st.phone .nacts { flex-wrap: wrap; }
  .st.phone .tile { width: 108px; }
  .st.phone .tile img, .st.phone .noart { width: 108px; height: 108px; }
  .st.phone .up .url { min-width: 0; }

  .st.phone .mbar { position: fixed; z-index: 45; left: 0.5rem; right: 0.5rem; bottom: calc(72px + env(safe-area-inset-bottom));
    display: flex; align-items: center; gap: 0.2rem; padding: 0.3rem 0.3rem 0.3rem 0.8rem; overflow: hidden;
    border: 1px solid var(--ph-dim); border-radius: 10px; background: color-mix(in srgb, var(--bg) 94%, var(--hi)); box-shadow: 0 10px 30px -10px rgba(0,0,0,0.8); }
  .mfill { position: absolute; left: 0; top: 0; height: 2px; background: var(--hi); transition: width 0.25s linear; }
  .mtxt { all: unset; cursor: pointer; flex: 1; min-width: 0; display: flex; flex-direction: column; padding: 0.25rem 0; }
  .ms { color: var(--hi); font: 800 0.86rem var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mg { color: var(--ph-dim); font: 0.72rem var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mb { all: unset; cursor: pointer; flex: none; width: 46px; height: 46px; display: grid; place-items: center; border-radius: 8px; }
  .mb:hover, .mb:focus-visible { background: var(--ph-soft); color: var(--hi); }

  /* the whole deck, full screen */
  .st.phone .deck { position: fixed; inset: 0; z-index: 70; border: 0; margin: 0; overflow: auto; background: var(--bg);
    grid-template-columns: 1fr; grid-template-rows: auto 1fr; align-content: start;
    padding: calc(env(safe-area-inset-top) + 2.6rem) 1rem calc(env(safe-area-inset-bottom) + 1rem); }
  .st.phone .dclose { all: unset; position: absolute; top: calc(env(safe-area-inset-top) + 0.5rem); right: 0.6rem; cursor: pointer;
    width: 44px; height: 44px; display: grid; place-items: center; border-radius: 8px; color: var(--ph); border: 1px solid var(--ph-faint); z-index: 3; background: var(--bg); }
  .st.phone .np-song { font-size: 1.3rem; white-space: normal; }
  .st.phone .np-game { white-space: normal; }
  .st.phone .transport { justify-content: center; gap: 0.6rem; margin: 1rem 0 0.8rem; }
  .st.phone .transport button { width: 48px; height: 48px; }
  .st.phone .transport button.big { width: 64px; height: 64px; }
  .st.phone .bar { height: 16px; }
  .st.phone .keys { display: none; }
  .st.phone .scope-box { height: auto; min-height: 220px; }
  @media (orientation: landscape) {
    .st.phone .deck { grid-template-columns: minmax(240px, 340px) 1fr; grid-template-rows: 1fr; padding-top: calc(env(safe-area-inset-top) + 1rem); }
    .st.phone .transport { justify-content: flex-start; margin: 0.6rem 0; }
    .st.phone .scope-box { margin-top: 2.8rem; }   /* the close button sits above it */
  }
  /* phones on their side: the tab bar is one slim row */
  @media (max-height: 500px) {
    .st.phone .mbar { bottom: calc(44px + env(safe-area-inset-bottom)); }
    /* little height: the title and the tabs share one row */
    .st.phone .head { flex-wrap: nowrap; }
    .st.phone .stats { display: none; }
    .st.phone .tabs { width: auto; margin-left: auto; }
    .st.phone .tabs button { flex: none; padding: 0.45rem 0.6rem; }
  }
</style>
