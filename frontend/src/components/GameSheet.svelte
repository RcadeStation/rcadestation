<script>
  import { onMount } from "svelte";
  import { api, media, fmtTime, fmtAgo, fmtBytes } from "../lib/api.js";
  import { wasmSimd, NEEDS_SIMD } from "../lib/wasm.js";
  import { app, toast, navigate } from "../lib/state.svelte.js";
  import { launch, toggleFav } from "../lib/actions.js";
  import { bridge, canPlayHere, desktopPitch, DOWNLOAD_URL, DESKTOP_AVAILABLE } from "../lib/desktop.js";
  import { keepPlace, autoFocus } from "../lib/gamepad.js";
  import Icon from "./Icon.svelte";
  import ArtPicker from "./ArtPicker.svelte";
  import Avatar from "./Avatar.svelte";
  import { deviceHeaders } from "../lib/device.js";
  let fixing = $state(false);

  let { id } = $props();
  let g = $state(null);
  let err = $state("");

  onMount(() => {
    load();
    const y = () => g && toggleFav(g);
    const start = () => g && play();
    window.addEventListener("rcade:y", y);
    window.addEventListener("rcade:start", start);
    return () => {
      if (app.playing === null) keepPlace(null, 400);   // closed: back to the card it was opened from
      window.removeEventListener("rcade:y", y);
      window.removeEventListener("rcade:start", start);
    };
  });

  let beat = $state(null);
  async function loadBeat() {
    try { beat = await api.get(`/api/games/${id}/beat`); } catch { beat = null; }
  }
  // hours, to the nearest half: 3.5 h -> "3½ h"
  function hours(sec) {
    if (!sec) return "—";
    const h = Math.max(0.5, Math.round(sec / 1800) / 2);
    if (h >= 20) return `${Math.round(h)} h`;
    return `${Math.floor(h) || ""}${h % 1 ? "½" : ""} h`;
  }

  // the story around the game: other platforms, origin, Wikipedia, memories, my mark
  let story = $state(null);
  async function loadStory() {
    try { story = await api.get(`/api/games/${id}/info`); } catch { story = null; }
  }
  async function setMark(kind) {
    const next = story?.mark === kind ? null : kind;
    try {
      const r = await api.put(`/api/games/${id}/mark`, { kind: next });
      story.mark = r.mark;
      if (r.mark) toast("Marked as played before");
    } catch (e) { toast(e.message); }
  }
  let memText = $state("");
  let memBusy = $state(false);
  async function addMemory() {
    if (memText.trim().length < 3 || memBusy) return;
    memBusy = true;
    try { story.memories = await api.post(`/api/games/${id}/memories`, { text: memText }); memText = ""; }
    catch (e) { toast(e.message); }
    memBusy = false;
  }
  async function delMemory(m) {
    try { await api.del(`/api/memories/${m.id}`); story.memories = story.memories.filter((x) => x.id !== m.id); }
    catch (e) { toast(e.message); }
  }

  let ach = $state(null);
  async function loadAch() {
    try { ach = await api.get(`/api/games/${id}/achievements`); } catch { ach = null; }
  }

  // in-game save history: every copy the server got, thinned out over time
  let saveHist = $state(null);
  let showHist = $state(false);
  let histBusy = $state(false);
  async function loadSaves() {
    try { saveHist = await api.get(`/api/games/${id}/save/history`); } catch { saveHist = null; }
  }
  const byId = (vid) => saveHist?.versions.find((v) => v.id === vid);
  const whereFrom = (v) => v.device || "an earlier version of RcadeStation";
  function when(t) {
    const d = new Date(t * 1000);
    const day = d.toDateString() === new Date().toDateString() ? "Today" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
    return `${day}, ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
  }
  async function restoreSave(v) {
    histBusy = true;
    try {
      saveHist = await api.post(`/api/games/${id}/save/history/${v.id}/restore`, undefined, { headers: deviceHeaders() });
      toast(`Save from ${when(v.created_at)} restored. The one it replaced is kept in the history.`);
    } catch (e) { toast(e.message); }
    histBusy = false;
  }
  async function keepCurrent() {
    try { saveHist = await api.post(`/api/games/${id}/save/resolve`); toast("Keeping the current save"); }
    catch (e) { toast(e.message); }
  }

  // Sound Test: open this game's soundtrack, or (curators) rip it from the game
  let rip = $state(null);
  let ripTimer = null;
  async function loadRip() {
    clearTimeout(ripTimer);
    try { rip = await api.get(`/api/soundtest/rip/${id}`); } catch { rip = null; return; }
    if (["queued", "running"].includes(rip.job?.state)) ripTimer = setTimeout(loadRip, 3000);
  }
  async function sendToSoundTest() {
    try { rip.job = await api.post(`/api/soundtest/rip/${id}`, {}); toast("Ripping the soundtrack: it'll appear in Sound Test as Track 1, 2, 3… when it's done"); loadRip(); }
    catch (e) { toast(e.message); }
  }
  function openSoundTest() { app.sheet = null; navigate(`/soundtest?game=${id}`); }
  onMount(() => () => clearTimeout(ripTimer));

  async function load() {
    try {
      g = await api.get(`/api/games/${id}`);
      loadRip();
      if (g.has_save) loadSaves();
      loadAch();
      loadBeat();
      loadStory();
      setTimeout(() => autoFocus(document.querySelector(".sheet")), 30);
    } catch (e) {
      err = e.message;
    }
  }

  let auto = $derived(g?.states?.find((s) => s.slot === 0));
  let manual = $derived(g?.states?.filter((s) => s.slot > 0) || []);

  // desktop-only systems play in the app; in the app, browser systems play natively too (RetroArch),
  // unless the player turned that off; a browser save state (Resume) still opens the browser player
  let desktopOnly = $derived(!!g?.system.desktop);
  // (an app with its own engine plays browser systems in the normal player, which runs them natively)
  // (an app with its own engine opens desktop-only games in the player too: the player runs them
  // in the engine and hands only the systems it has no core for to the app's emulator programs)
  let engineApp = $derived(!!bridge()?.engine);
  let native = $derived(!!g && !engineApp && (desktopOnly || (!!bridge()?.native && app.prefs.play.native !== false)));
  let resumeHere = $derived((!desktopOnly || engineApp) && auto && app.prefs.play.autoResume);

  function play() {
    if (native) launch(g.id, { native: true });
    else if (resumeHere) launch(g.id, { slot: 0 });
    else launch(g.id, { fresh: true });
  }

  async function delState(slot) {
    g.states = await api.del(`/api/games/${g.id}/states/${slot}`);
    toast("Save state deleted");
  }

  function onKey(e) {
    if (e.key === "Escape") app.sheet = null;
  }
</script>

<svelte:window onkeydown={(e) => !fixing && onKey(e)} />

{#if fixing && g}
  <ArtPicker game={{ id: g.id, title: g.title, system_id: g.system_id }} onclose={() => (fixing = false)}
    ondone={(target, path) => { g[target] = path; window.dispatchEvent(new CustomEvent("rcade:art", { detail: { id: g.id, target, path } })); }} />
{/if}

<div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && (app.sheet = null)}>
  <div class="sheet" data-nav-scope role="dialog" aria-modal="true" aria-label={g?.title || "Game"}>
    {#if g}
      <div class="hero" style:--snap={g.snap ? `url(${media(g.snap)})` : "none"}>
        <button class="btn icon close" onclick={() => (app.sheet = null)} aria-label="Close"><Icon name="close" /></button>
      </div>
      <div class="body">
        <div class="cover">
          {#if g.cover}<img src={media(g.cover)} alt="" />{:else}<div class="ph display">{g.system.short}</div>{/if}
          {#if app.user?.is_admin}
            <button class="btn icon edit-art" onclick={() => (fixing = true)}
              title={g.cover ? "Change this game's box art, screenshot or title screen" : "Find box art for this game"}
              aria-label={g.cover ? "Change art" : "Fix box art"}><Icon name="pencil" size={18} /></button>
          {/if}
        </div>
        <div class="info">
          <div class="sys display">{g.system.name}</div>
          <h1>{g.title}</h1>
          {#if g.aka?.length}<div class="aka muted small">Also known as {g.aka.slice(0, 4).join(" · ")}</div>{/if}
          <div class="chips">
            {#if g.year}<span class="chip">{g.year}</span>{/if}
            {#if g.genre}<span class="chip">{g.genre}</span>{/if}
            {#if g.players}<span class="chip">{g.players} player{g.players === "1" ? "" : "s"}</span>{/if}
            {#if g.developer}<span class="chip">{g.developer}</span>{/if}
            {#if g.publisher && g.publisher !== g.developer}<span class="chip">{g.publisher}</span>{/if}
            {#if g.discs > 1}<span class="chip"><Icon name="disc" size={14} /> {g.discs} discs</span>{/if}
            {#if g.region}<span class="chip">{g.region}</span>{/if}
          </div>

          {#if story?.origin}<div class="origin"><Icon name="info" size={15} /> {story.origin}, and came to {g.system.name} later.</div>{/if}
          {#if g.description}<p class="desc">{g.description}</p>{/if}
          {#if g.bios_missing?.length}
            <div class="warn">Missing BIOS: {g.bios_missing.join(", ")}. Ask your admin to add it under Settings → BIOS.</div>
          {/if}
          {#if desktopOnly && !canPlayHere(g.system)}
            <div class="warn desktop">{desktopPitch(g.system)}
              {#if DESKTOP_AVAILABLE}Installed it already? Play opens it. <a href={DOWNLOAD_URL} onclick={(e) => { e.preventDefault(); app.sheet = null; navigate(DOWNLOAD_URL); }}>Get the desktop app</a>{/if}</div>
          {/if}
          {#if g.system.threads && !window.crossOriginIsolated && !native}
            <div class="warn">This system needs HTTPS (secure connection) to run. Open the site through its https:// address.</div>
          {/if}
          {#if g.system.simd && !wasmSimd && !native}<div class="warn">{NEEDS_SIMD}</div>{/if}

          <div class="actions">
            <button class="btn primary big" data-autofocus onclick={play} disabled={desktopOnly && !DESKTOP_AVAILABLE && !bridge()} title={native ? "Runs natively on this PC, in the RcadeStation desktop app" : undefined}>
              <Icon name="play" /> {native ? (bridge() ? "Play on this PC" : desktopOnly && !DESKTOP_AVAILABLE ? "Desktop app coming soon" : "Play in the desktop app") : resumeHere ? "Resume" : "Play"}
            </button>
            {#if native && !desktopOnly && auto}
              <button class="btn" onclick={() => launch(g.id, { slot: 0 })} title="Your browser save state: it opens in the browser player">Resume in browser</button>
            {:else if resumeHere}
              <button class="btn" onclick={() => launch(g.id, { fresh: true })}><Icon name="restart" /> Start fresh</button>
            {/if}
            <button class="btn" onclick={() => toggleFav(g)}>
              <span style:color={g.fav ? "#ffd34d" : ""}>★</span> {g.fav ? "Favorited" : "Favorite"}
            </button>
            {#if story}
              <button class="btn" class:on={story.mark === "played"} onclick={() => setMark("played")} title="You played it before, here or anywhere else: recommendations take it into account">
                <Icon name="check" size={16} /> {story.mark === "played" ? "Played before" : "I've played this"}
              </button>
            {/if}
            {#if rip}
              {@const busy = ["queued", "running"].includes(rip.job?.state)}
              {#if rip.has_soundtrack && !busy}
                <button class="btn" onclick={openSoundTest}><Icon name="music" size={16} /> Open in Sound Test</button>
              {/if}
              {#if rip.can && (busy || !rip.has_soundtrack)}
                {#if busy}
                  <button class="btn ripping" disabled title={rip.job.step}><Icon name="music" size={16} /> {rip.has_soundtrack ? "Ripping again" : "Rip to Sound Test"}
                    <span class="ripbar" role="progressbar" aria-label="Ripping the soundtrack" aria-valuemin="0" aria-valuemax="100" aria-valuenow={rip.job.pct || 0}><span style:width={`${Math.max(2, rip.job.pct || 0)}%`}></span></span></button>
                {:else if rip.support.ok}
                  <button class="btn" onclick={sendToSoundTest} title={rip.support.board === "CD audio" ? "Rip the disc's CD audio tracks" : `Rip the music from the game itself (${rip.support.board}) as chip instructions`}><Icon name="music" size={16} /> Rip to Sound Test</button>
                {:else}
                  <button class="btn" disabled title={rip.support.why}><Icon name="music" size={16} /> Rip to Sound Test</button>
                {/if}
              {/if}
            {/if}
          </div>
          {#if rip?.job && rip.can}
            {#if ["queued", "running"].includes(rip.job.state)}
              <!-- progress shows on the button -->
            {:else if rip.job.state === "error"}
              <div class="ripnote bad">Couldn't rip the soundtrack: {rip.job.step}</div>
            {:else if rip.job.state === "done"}
              <div class="ripnote">{rip.job.step}.</div>
            {/if}
          {/if}

          {#if beat}
            <div class="beat">
              {#if beat.status === "ok"}
                {#each [["main", "Main story"], ["extra", "Main + extra"], ["complete", "Completionist"]] as [k, name]}
                  {@const t = beat.tiles[k]}
                  {#if t}
                    <div class="bt" title={`${t.src === "ra" ? "RetroAchievements" : "IGDB"}: median of ${t.players?.toLocaleString() || "a few"} players${t.note ? ` (${t.note})` : ""}`}>
                      <span>{name}</span><b>{hours(t.sec)}</b>
                    </div>
                  {/if}
                {/each}
              {/if}
              <div class="bsrc">
                {#if beat.status === "ok"}
                  {@const srcs = ["ra", "igdb"].map((src) => Object.values(beat.tiles).filter((t) => t.src === src)).filter((l) => l.length)}
                  <span class="muted">From {#each srcs as l, i}{#if i}{" · "}{/if}<a href={l[0].url} target="_blank" rel="noopener">{l[0].src === "ra" ? "RetroAchievements" : "IGDB"}</a>{#if l[0].src === "ra"}{" "}({Math.max(...l.map((t) => t.players || 0)).toLocaleString()} players){/if}{/each}</span>
                {/if}
                <a class="btn small" href={beat.hltb_url} target="_blank" rel="noopener"><Icon name="clock" size={14} /> {beat.status === "ok" ? "View on HowLongToBeat" : "How long to beat?"} ↗</a>
              </div>
            </div>
          {/if}

          <div class="stats">
            <div><Icon name="clock" size={16} /> <b>{fmtTime(g.stats.seconds)}</b> played</div>
            <div>Last played <b>{fmtAgo(g.stats.last_played)}</b></div>
            <div class="muted">{fmtBytes(g.size)} · {g.file_name}</div>
          </div>
        </div>
      </div>

      {#if story && (story.platforms.length || story.versions.length || story.wiki?.facts?.length || story.wiki?.ports?.length)}
        <div class="story">
          {#if story.platforms.length > 1 || story.versions.length}
            <div class="section-title"><Icon name="disc" /> Also released on</div>
            <div class="plats">
              {#each story.platforms.filter((p) => !p.this) as p}
                {#if p.game_id}
                  <button class="plat here" onclick={() => (app.sheet = p.game_id)} title="In your library: open this version">{p.name}{p.year ? ` · ${p.year}` : ""} <span class="go">Open ›</span></button>
                {:else}
                  <span class="plat">{p.name}{p.year ? ` · ${p.year}` : ""}</span>
                {/if}
              {/each}
              {#each story.versions.filter((v) => !story.platforms.some((p) => p.game_id === v.id)) as v}
                <button class="plat here" onclick={() => (app.sheet = v.id)} title="In your library: open this version">{v.system} <span class="go">Open ›</span></button>
              {/each}
            </div>
          {/if}

          {#if story.wiki?.facts?.length}
            <div class="section-title"><Icon name="star" /> Did you know?</div>
            <ul class="facts">{#each story.wiki.facts as f}<li>{f}</li>{/each}</ul>
          {/if}

          {#if story.wiki?.ports?.length}
            <div class="section-title"><Icon name="info" /> Versions and ports</div>
            {#each story.wiki.ports as p, i}
              <details class="port" open={i === 0}>
                <summary>{p.heading}</summary>
                <p>{p.text}</p>
              </details>
            {/each}
          {/if}

          {#if story.wiki}
            <div class="credit muted">Facts and port notes from <a href={story.wiki.url} target="_blank" rel="noopener">Wikipedia: {story.wiki.title} ↗</a>,
              text under <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener">CC BY-SA 4.0</a>.
              {#if story.igdb_url}Platforms from <a href={story.igdb_url} target="_blank" rel="noopener">IGDB ↗</a>.{/if}</div>
          {:else if story.igdb_url}
            <div class="credit muted">Platforms from <a href={story.igdb_url} target="_blank" rel="noopener">IGDB ↗</a>.</div>
          {/if}
        </div>
      {/if}

      {#if story}
        <div class="story">
          <div class="section-title"><Icon name="heart" /> Memories {#if story.memories.length}<span class="count">{story.memories.length}</span>{/if}</div>
          <div class="mem-add">
            <textarea rows="2" maxlength="500" placeholder={`Got a memory of ${g.title}? Rented it every weekend, beat it with your brother, never got past level 3…`}
              bind:value={memText} onkeydown={(e) => { e.stopPropagation(); if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) addMemory(); }}></textarea>
            <button class="btn" disabled={memText.trim().length < 3 || memBusy} onclick={addMemory}>Share</button>
          </div>
          {#each story.memories as m (m.id)}
            <div class="mem">
              <Avatar avatar={m.avatar} name={m.username} size={30} />
              <div class="mem-body">
                <div class="mem-head"><b>{m.username}</b> <span class="muted">{fmtAgo(m.created_at)}{m.other_version ? " · about another version" : ""}</span>
                  {#if m.can_delete}<button class="btn small icon" onclick={() => delMemory(m)} aria-label="Delete memory"><Icon name="trash" size={14} /></button>{/if}</div>
                <p>{m.text}</p>
              </div>
            </div>
          {:else}
            <div class="muted small">No memories yet. Be the first to share one.</div>
          {/each}
        </div>
      {/if}

      {#if ach && ach.status !== "not_linked" && ach.status !== "no_console"}
        <div class="ach">
          <div class="section-title"><Icon name="trophy" /> RetroAchievements
            {#if ach.status === "ok"}<span class="count">{ach.earned} of {ach.total} unlocked · {ach.points_earned}/{ach.points_total} points</span>{/if}
          </div>
          {#if ach.status === "ok"}
            <div class="bar"><span style:width={`${ach.total ? (ach.earned / ach.total) * 100 : 0}%`}></span></div>
            <div class="badges">
              {#each ach.achievements as a (a.id)}
                <div class="badge" class:got={a.earned || a.earned_hardcore} tabindex="0" title={`${a.title} (${a.points} pts)
${a.description}`}>
                  <img src={a.earned || a.earned_hardcore ? a.badge : a.badge_locked} alt="" loading="lazy" />
                  <div class="tip"><b>{a.title}</b><span>{a.description}</span><em>{a.points} points{a.earned_hardcore ? " · hardcore" : ""}</em></div>
                </div>
              {/each}
            </div>
          {:else if ach.status === "no_achievements"}
            <div class="muted">RetroAchievements knows this game, but it has no achievements yet.</div>
          {:else if ach.status === "no_match"}
            <div class="muted">This exact ROM isn't one RetroAchievements supports (it checks the file's hash). A different dump of the game may be.</div>
          {:else if ach.status === "unsupported"}
            <div class="muted">Achievement lookup for {g.system.name} disc images isn't available yet.</div>
          {:else if ach.status === "error"}
            <div class="muted">{ach.error}</div>
          {/if}
        </div>
      {/if}

      {#if saveHist?.versions.length}
        {@const cur = saveHist.versions.find((v) => v.current)}
        <div class="states saves">
          <div class="section-title"><Icon name="save" /> In-game save
            {#if cur}<span class="count">saved {fmtAgo(cur.created_at)}{cur.device ? ` on ${cur.device}` : ""}</span>{/if}
          </div>
          {#if saveHist.conflict}
            {@const now = byId(saveHist.conflict.current)}
            {@const other = byId(saveHist.conflict.other)}
            {#if now && other}
              <div class="warn conflict">
                <div>This game was saved on two devices at once. The save from <b>{whereFrom(now)}</b> ({when(now.created_at)}) is the one you'll play.
                  The save from <b>{whereFrom(other)}</b> ({when(other.created_at)}) is kept too.</div>
                <div class="row">
                  <button class="btn small" disabled={histBusy} onclick={() => restoreSave(other)}>Use the one from {whereFrom(other)}</button>
                  <button class="btn small" disabled={histBusy} onclick={keepCurrent}>Keep the current one</button>
                </div>
              </div>
            {/if}
          {/if}
          <button class="btn small" onclick={() => (showHist = !showHist)} aria-expanded={showHist}>
            <Icon name="clock" size={15} /> {showHist ? "Hide save history" : `Save history (${saveHist.versions.length})`}
          </button>
          {#if showHist}
            <p class="muted small">Every save is backed up when it reaches the server. Recent ones are all kept; older ones are thinned to one an hour, then one a day, then one a week (for six months).
              Restoring never deletes anything: the save it replaces stays here.</p>
            <div class="hist">
              {#each saveHist.versions as v (v.id)}
                <div class="hv" class:cur={v.current}>
                  <div class="hw"><b>{when(v.created_at)}</b>
                    <span class="muted">{whereFrom(v)} · {fmtBytes(v.size)}{v.reason === "restored" ? " · restored" : v.reason === "link" ? " · link cable" : ""}{v.pinned ? " · kept after a clash" : ""}</span></div>
                  {#if v.current}<span class="chip">Current</span>
                  {:else}<button class="btn small" disabled={histBusy} onclick={() => restoreSave(v)}><Icon name="restart" size={14} /> Restore</button>{/if}
                  <a class="btn small icon" href={`/api/games/${id}/save/history/${v.id}`} download aria-label="Download this save" title="Download this save"><Icon name="folder" size={14} /></a>
                </div>
              {/each}
            </div>
          {/if}
        </div>
      {/if}

      {#if manual.length || auto}
        <div class="states">
          <div class="section-title">Save states</div>
          <div class="state-row">
            {#each [...(auto ? [auto] : []), ...manual] as s (s.slot)}
              {@const stale = !!s.core && !!g.system?.core && s.core !== g.system.core}
              <div class="state">
                <button class="shot" class:stale disabled={stale} onclick={() => launch(g.id, { slot: s.slot })} aria-label={`Load ${s.slot ? "slot " + s.slot : "auto save"}`}
                  title={stale ? "Made with an earlier emulator for this system: it can't be loaded. In-game saves carry over." : undefined}>
                  <img src={`/api/games/${g.id}/states/${s.slot}/shot?t=${s.created_at}`} alt="" onerror={(e) => (e.currentTarget.style.opacity = 0)} />
                  <span class="lbl">{s.slot ? `Slot ${s.slot}` : "Auto save"}</span>
                </button>
                <div class="srow">
                  <span class="muted">{stale ? "Earlier emulator" : fmtAgo(s.created_at)}</span>
                  <button class="btn small icon" onclick={() => delState(s.slot)} aria-label="Delete state"><Icon name="trash" size={15} /></button>
                </div>
              </div>
            {/each}
          </div>
        </div>
      {/if}
    {:else if err}
      <div class="empty">{err}</div>
    {:else}
      <div class="empty"><div class="spinner" style="margin:auto"></div></div>
    {/if}
  </div>
</div>

<style>
  .overlay {
    position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 2rem;
    background: rgba(3, 2, 12, 0.6); backdrop-filter: blur(8px); animation: fade 0.2s ease;
  }
  @keyframes fade { from { opacity: 0; } }
  .sheet {
    width: min(980px, 100%); max-height: calc(100vh - 4rem); overflow-y: auto; border-radius: 24px;
    background: var(--surface-solid); border: 1px solid var(--line); box-shadow: 0 40px 120px -20px rgba(0,0,0,.8);
    animation: rise 0.28s cubic-bezier(.2,.8,.3,1);
  }
  @keyframes rise { from { transform: translateY(24px) scale(0.98); opacity: 0; } }
  .hero {
    height: 220px; position: relative; background: var(--grad-soft);
    background-image: linear-gradient(180deg, transparent 30%, var(--surface-solid)), var(--snap);
    background-size: cover; background-position: center;
  }
  .close { position: absolute; top: 1rem; right: 1rem; background: rgba(0,0,0,.4); }
  .body { display: grid; grid-template-columns: 220px 1fr; gap: 2rem; padding: 0 2rem 1.5rem; margin-top: -120px; position: relative; }
  .cover img, .cover .ph {
    width: 100%; border-radius: 14px; box-shadow: 0 25px 60px -15px rgba(0,0,0,.85); background: var(--bg-2);
  }
  .cover .ph { aspect-ratio: 3/4; display: grid; place-items: center; color: var(--accent-2); }
  /* admins: change the art from a pencil on the cover's corner */
  .cover { position: relative; }
  .edit-art {
    position: absolute; top: 0.5rem; right: 0.5rem; width: 2.1rem; height: 2.1rem; padding: 0;
    background: rgba(0,0,0,.55); color: #fff; border-radius: 50%; backdrop-filter: blur(4px);
    opacity: 0.75; transition: opacity .15s, transform .15s;
  }
  .cover:hover .edit-art, .edit-art:focus-visible { opacity: 1; }
  .edit-art:hover { transform: scale(1.08); }
  .info { padding-top: 120px; min-width: 0; }
  .sys { color: var(--accent-2); font-size: 0.75rem; font-weight: 700; }
  h1 { margin: 0.3rem 0 0.8rem; font-size: clamp(1.5rem, 3vw, 2.2rem); line-height: 1.1; }
  .aka { margin: -0.2rem 0 0.5rem; }
  .chips { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .desc { margin: 1rem 0 0; line-height: 1.55; color: color-mix(in srgb, var(--text) 82%, transparent); font-size: 0.93rem; max-height: 7.8em; overflow-y: auto; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.7rem; margin: 1.5rem 0; }
  .big { font-size: 1.1rem; padding: 0.85em 2em; }
  .stats { display: flex; flex-wrap: wrap; gap: 1.5rem; color: var(--muted); font-size: 0.9rem; align-items: center; }
  .stats div { display: flex; gap: 0.4rem; align-items: center; }
  .stats b { color: var(--text); }
  .beat { display: flex; flex-wrap: wrap; align-items: stretch; gap: 0.6rem; margin: -0.4rem 0 1.3rem; }
  .bt { display: flex; flex-direction: column; gap: 0.1rem; padding: 0.5rem 0.9rem; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--line); min-width: 7.5rem; }
  .bt span { font-size: 0.75rem; color: var(--muted); }
  .bt b { font-size: 1.15rem; }
  .bsrc { display: flex; flex-direction: column; justify-content: center; gap: 0.35rem; font-size: 0.78rem; margin-left: 0.3rem; }
  .bsrc a.btn { text-decoration: none; }
  .warn.desktop a { color: inherit; font-weight: 600; text-decoration: underline; }
  .warn { margin-top: 1rem; padding: 0.7rem 1rem; border-radius: 12px; background: color-mix(in srgb, var(--warn) 12%, transparent); color: var(--warn); font-size: 0.9rem; }
  .states { padding: 0 2rem 2rem; }
  .saves { padding-bottom: 1.5rem; }
  .conflict { margin: 0 0 0.8rem; display: grid; gap: 0.6rem; }
  .conflict .row { display: flex; flex-wrap: wrap; gap: 0.5rem; }
  .hist { display: grid; gap: 0.35rem; max-height: 22rem; overflow-y: auto; padding: 0.2rem; }
  .hv { display: flex; align-items: center; gap: 0.7rem; padding: 0.5rem 0.8rem; border-radius: 10px; background: var(--surface-2); border: 1px solid var(--line); }
  .hv.cur { box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 55%, transparent); }
  .hw { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 0.2rem 0.7rem; font-size: 0.88rem; align-items: baseline; }
  .hv a.btn { text-decoration: none; }
  .origin { display: flex; gap: 0.45rem; align-items: center; margin-top: 0.9rem; font-size: 0.9rem; font-weight: 600; color: var(--accent-2); }
  .origin :global(svg) { flex: none; }
  .btn.on { background: var(--grad-soft); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 55%, transparent); }
  .story { padding: 0 2rem 1.5rem; }
  .story .section-title { margin-top: 0.4rem; }
  .plats { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 1.1rem; }
  .plat { padding: 0.4rem 0.8rem; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--line); font-size: 0.85rem; color: var(--muted); }
  button.plat { all: unset; cursor: pointer; padding: 0.4rem 0.8rem; border-radius: 999px; font-size: 0.85rem; color: var(--text);
    background: var(--grad-soft); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent); }
  button.plat:hover, button.plat:focus-visible { box-shadow: inset 0 0 0 2px var(--sky); }
  .go { color: var(--sky); font-weight: 700; margin-left: 0.2rem; }
  .facts { margin: 0 0 1.1rem; padding-left: 1.2rem; line-height: 1.55; font-size: 0.92rem; color: color-mix(in srgb, var(--text) 86%, transparent); }
  .facts li + li { margin-top: 0.45rem; }
  .port { margin-bottom: 0.5rem; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--line); padding: 0.6rem 0.9rem; }
  .port summary { cursor: pointer; font-weight: 700; font-size: 0.92rem; }
  .port p { margin: 0.5rem 0 0.1rem; line-height: 1.55; font-size: 0.9rem; color: color-mix(in srgb, var(--text) 84%, transparent); }
  .credit { font-size: 0.75rem; margin-top: 0.6rem; }
  .mem-add { display: flex; gap: 0.6rem; align-items: flex-end; margin-bottom: 1rem; }
  .mem-add textarea { flex: 1; resize: vertical; min-height: 2.8rem; padding: 0.6rem 0.8rem; border-radius: 12px; border: 1px solid var(--line);
    background: var(--surface-2); color: var(--text); font: inherit; font-size: 0.9rem; }
  .mem { display: flex; gap: 0.7rem; padding: 0.6rem 0; border-top: 1px solid var(--line); }
  .mem-body { flex: 1; min-width: 0; }
  .mem-head { display: flex; gap: 0.5rem; align-items: center; font-size: 0.85rem; }
  .mem-head .btn { margin-left: auto; }
  .mem p { margin: 0.25rem 0 0; line-height: 1.5; font-size: 0.92rem; overflow-wrap: anywhere; }
  .small { font-size: 0.85rem; }
  .shot.stale { opacity: 0.45; filter: grayscale(1); cursor: not-allowed; }
  .ach { padding: 0 2rem 1.5rem; }
  .bar { height: 6px; border-radius: 6px; background: var(--surface-2); overflow: hidden; margin-bottom: 1rem; }
  .bar span { display: block; height: 100%; background: var(--grad); }
  .badges { display: grid; grid-template-columns: repeat(auto-fill, minmax(56px, 1fr)); gap: 0.5rem; }
  .badge { position: relative; aspect-ratio: 1; border-radius: 10px; overflow: visible; outline: none; }
  .badge img { width: 100%; height: 100%; border-radius: 10px; opacity: 0.55; }
  .badge.got img { opacity: 1; box-shadow: 0 0 0 2px #f5c84c; }
  .tip { display: none; position: absolute; z-index: 5; bottom: calc(100% + 8px); left: 50%; transform: translateX(-50%); width: 240px;
    padding: 0.7rem 0.8rem; border-radius: 10px; background: var(--bg-2); border: 1px solid var(--line); box-shadow: 0 12px 30px rgba(0,0,0,.6); font-size: 0.82rem; }
  .tip b, .tip span, .tip em { display: block; } .tip em { color: var(--sky); font-style: normal; margin-top: 0.3rem; }
  .badge:hover .tip, .badge:focus .tip { display: block; }
  .badge:focus { box-shadow: 0 0 0 3px var(--sky); border-radius: 10px; }
  .state-row { display: flex; gap: 1rem; overflow-x: auto; padding: 0.3rem; }
  .state { width: 200px; flex: none; }
  .shot { all: unset; cursor: pointer; display: block; position: relative; aspect-ratio: 4/3; width: 100%; border-radius: 10px; overflow: hidden; background: var(--bg-2); border: 1px solid var(--line); }
  .shot img { width: 100%; height: 100%; object-fit: cover; }
  .shot:focus-visible, :global(.pad-mode) .shot:focus { outline: 3px solid var(--sky); }
  .lbl { position: absolute; left: 0.5rem; bottom: 0.5rem; font-size: 0.78rem; font-weight: 600; background: rgba(0,0,0,.6); padding: 0.15rem 0.5rem; border-radius: 6px; }
  .srow { display: flex; justify-content: space-between; align-items: center; margin-top: 0.4rem; font-size: 0.8rem; }
  @media (max-width: 700px) {
    .overlay { padding: 0; }
    .sheet { max-height: 100vh; border-radius: 0; }
    .body { grid-template-columns: 1fr; margin-top: -80px; }
    .cover { width: 140px; }
    .info { padding-top: 0; }
    .story { padding: 0 1rem 1.2rem; }
  }
  /* phones on their side: a short hero and a small cover, so Play shows without scrolling */
  @media (max-height: 500px) and (min-width: 701px) {
    .overlay { padding: 0 max(0.5rem, env(safe-area-inset-right)) 0 max(0.5rem, env(safe-area-inset-left)); }
    .sheet { max-height: 100vh; border-radius: 0; }
    .hero { height: 96px; }
    .close { top: 0.5rem; right: 0.5rem; }
    .body { grid-template-columns: 130px 1fr; gap: 1.2rem; padding: 0 1.2rem 1rem; margin-top: -64px; }
    .info { padding-top: 64px; }
    h1 { margin: 0.2rem 0 0.5rem; }
    .desc { max-height: 4.7em; margin-top: 0.6rem; }
    .actions { margin: 0.9rem 0; }
    .big { padding: 0.7em 1.6em; }
  }
  .ripnote { margin-top: 0.5rem; font-size: 0.85rem; opacity: 0.8; }
  .ripnote.bad { color: #ff8a8a; opacity: 1; }
  .btn.ripping { animation: ripfade 2.4s ease-in-out infinite; opacity: 1; cursor: progress; }
  @keyframes ripfade { 0%, 100% { opacity: 0.45; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .btn.ripping { animation: none; opacity: 0.8; } }
  /* the progress runs along the button's bottom edge: the button keeps its size, so the row doesn't reflow */
  .btn.ripping { position: relative; }
  .ripping .ripbar { position: absolute; left: 0.7rem; right: 0.7rem; bottom: 0.3rem; height: 2px; border-radius: 2px; background: rgba(255,255,255,0.15); overflow: hidden; }
  .ripping .ripbar span { display: block; height: 100%; background: currentColor; transition: width 1s linear; }
</style>
