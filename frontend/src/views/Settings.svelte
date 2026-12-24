<script>
  import { onMount } from "svelte";
  import { api, fmtAgo } from "../lib/api.js";
  // site-local admin panels (src/local/, kept out of releases)
  const localPanels = Object.values(import.meta.glob("../local/*Panel.svelte", { eager: true })).map((m) => m.default);
  import { app, navigate, savePrefs, toast, refreshStatus, loadSystems } from "../lib/state.svelte.js";
  import { THEMES, SHADERS, ASPECTS } from "../lib/prefs.js";
  import Icon from "../components/Icon.svelte";
  import ControlsPanel from "./admin/ControlsPanel.svelte";
  import AvatarPicker from "../components/AvatarPicker.svelte";
  import Avatar from "../components/Avatar.svelte";
  import ArtPicker from "../components/ArtPicker.svelte";
  let missing = $state(null);
  let fixGame = $state(null);
  async function loadMissing() { missing = await api.get("/api/admin/missing-art"); }
  async function findArt() {
    try { await api.post("/api/admin/fix-art"); toast("Looking for missing box art in the background…"); } catch (e) { toast(e.message, "error"); }
  }
  import SourceForm from "./admin/SourceForm.svelte";
  import FolderMapper from "./admin/FolderMapper.svelte";
  import BiosPanel from "./admin/BiosPanel.svelte";
  import ScanPanel from "./admin/ScanPanel.svelte";
  import ContributorsPanel from "./admin/ContributorsPanel.svelte";
  import BootTestPanel from "./admin/BootTestPanel.svelte";
  import SoundRipAutoPanel from "./admin/SoundRipAutoPanel.svelte";
  import CoreUpdatePanel from "./admin/CoreUpdatePanel.svelte";
  import CoreHealthPanel from "./admin/CoreHealthPanel.svelte";
  import BordersPanel from "./admin/BordersPanel.svelte";
  import { SUPPORT_URL } from "../lib/support.js";
  import { rank, DEFAULT_RANKS } from "../lib/ranks.js";
  import { upd, loadUpdate, checkNow, installUpdate, notesHtml } from "../lib/updates.svelte.js";

  let { tab = "display" } = $props();

  const USER_TABS = [
    { id: "display", name: "Look & feel", icon: "palette" },
    { id: "video", name: "Video", icon: "monitor" },
    { id: "audio", name: "Sound", icon: "volume" },
    { id: "controls", name: "Controllers", icon: "pad" },
    { id: "gameplay", name: "Gameplay", icon: "play" },
    { id: "achievements", name: "RetroAchievements", icon: "trophy" },
    { id: "account", name: "Profile & account", icon: "user" },
  ];
  const ADMIN_TABS = [
    { id: "library", name: "Library", icon: "folder" },
    { id: "systems", name: "Systems", icon: "grid" },
    { id: "bios", name: "BIOS", icon: "chip" },
    { id: "boottest", name: "Boot tests", icon: "check" },
    { id: "soundrips", name: "Sound Test rips", icon: "music" },
    { id: "corehealth", name: "Core health", icon: "chart" },
    { id: "users", name: "Users", icon: "users" },
    { id: "site", name: "Site", icon: "server" },
  ];

  const p = app.prefs;
  let admin = $state({ sources: [], systems: [], folders: [], users: [], settings: {} });
  let mapping = $state(null);
  let pw = $state({ current: "", new: "" });
  let newUser = $state({ username: "", email: "", password: "", is_admin: false });

  let myEmail = $state("");
  onMount(() => {
    if (app.user?.is_admin) loadAdmin();
    loadRA();
    api.get("/api/me/account").then((a) => (myEmail = a.email || "")).catch(() => {});
  });
  let myName = $state(app.user?.username || "");
  const NAME_OK = /^[A-Za-z0-9_.-]{2,32}$/;
  async function saveName() {
    try {
      const r = await api.put("/api/me/username", { username: myName.trim() });
      app.user.username = r.username;
      myName = r.username;
      toast("Username changed");
    } catch (e) { toast(e.message, "error"); }
  }
  async function saveEmail() {
    try { await api.put("/api/me/email", { email: myEmail }); toast("Email saved"); } catch (e) { toast(e.message, "error"); }
  }

  // ---- RetroAchievements
  let ra = $state(null);
  let raForm = $state({ username: "", api_key: "" });
  let raBusy = $state(false);
  async function loadRA() { try { ra = await api.get("/api/me/ra"); } catch {} }
  async function linkRA() {
    raBusy = true;
    try { ra = await api.put("/api/me/ra", raForm); raForm = { username: "", api_key: "" }; toast("RetroAchievements account linked"); }
    catch (e) { toast(e.message, "error"); } finally { raBusy = false; }
  }
  async function unlinkRA() { ra = await api.del("/api/me/ra"); }

  async function loadAdmin() {
    const [sources, systems, folders, users, settings] = await Promise.all([
      api.get("/api/admin/sources"), api.get("/api/admin/systems"), api.get("/api/admin/folders"),
      api.get("/api/admin/users"), api.get("/api/admin/settings"),
    ]);
    Object.assign(admin, { sources, systems, folders, users, settings });
  }

  const go = (id) => navigate(`/settings/${id}`, { replace: true });

  async function changePw() {
    try { await api.put("/api/me/password", pw); pw = { current: "", new: "" }; toast("Password changed"); }
    catch (e) { toast(e.message, "error"); }
  }
  async function logout() {
    await api.post("/api/auth/logout");
    app.user = null;
    navigate("/login", { replace: true });
  }
  async function toggleSystem(s) {
    const enabled = admin.systems.filter((x) => (x.id === s.id ? !x.enabled : x.enabled)).map((x) => x.id);
    await api.put("/api/admin/systems", { enabled });
    admin.systems = await api.get("/api/admin/systems");
    await loadSystems();
  }
  async function dedupeNow() {
    const r = await api.post("/api/admin/dedupe");
    admin.settings = await api.get("/api/admin/settings");
    await loadSystems();
    toast(`${r.hidden.toLocaleString()} extra versions hidden`);
  }
  function saveIce(patch) {
    return saveSite({ ice: { ...(admin.settings.ice || {}), ...patch } });
  }
  $effect(() => { if (tab === "site" && app.user?.is_admin) loadUpdate(); });
  // phones: keep the chosen tab in view in the sideways tab strip
  $effect(() => { tab; queueMicrotask(() => document.querySelector(".settings .tabs button.on")?.scrollIntoView({ block: "nearest", inline: "center" })); });
  let rankEdit = $state(structuredClone(DEFAULT_RANKS));
  $effect(() => { if (admin.settings?.ranks) rankEdit = structuredClone($state.snapshot(admin.settings.ranks)); });
  async function saveRanks() {
    try { await saveSite({ ranks: $state.snapshot(rankEdit) }); } catch (e) { toast(e.message, "error"); }
  }
  async function saveSite(patch) {
    admin.settings = await api.put("/api/admin/settings", patch);
    await refreshStatus();
    toast("Saved");
  }
  async function delFolder(f) {
    await api.del(`/api/admin/folders/${f.id}`);
    admin.folders = await api.get("/api/admin/folders");
  }
  async function delSource(s) {
    if (!confirm(`Remove ${s.name} and all of its games from the library?`)) return;
    await api.del(`/api/admin/sources/${s.id}`);
    await loadAdmin();
    await loadSystems();
  }
  async function addUser() {
    try {
      // admin-created accounts go through the same validation as sign-ups
      await api.post("/api/admin/users", newUser);
      newUser = { username: "", email: "", password: "", is_admin: false };
      admin.users = await api.get("/api/admin/users");
      toast("User created");
    } catch (e) { toast(e.message, "error"); }
  }
  async function setAdmin(u, v) {
    try { admin.users = await api.patch(`/api/admin/users/${u.id}`, { is_admin: v }); } catch (e) { toast(e.message, "error"); }
  }
  async function delUser(u) {
    if (!confirm(`Delete ${u.username} and all of their saves?`)) return;
    try { admin.users = await api.del(`/api/admin/users/${u.id}`); } catch (e) { toast(e.message, "error"); }
  }
</script>

{#if fixGame}
  <ArtPicker game={fixGame} onclose={() => (fixGame = null)}
    ondone={(t) => { if (t === "cover") missing = missing.filter((x) => x.id !== fixGame.id); }} />
{/if}

<div class="page settings">
  <nav class="tabs">
    <div class="group">You</div>
    {#each USER_TABS as t}
      <button class:on={tab === t.id} onclick={() => go(t.id)}><Icon name={t.icon} size={18} /> {t.name}</button>
    {/each}
    {#if app.user?.is_admin}
      <div class="group">Admin</div>
      {#each ADMIN_TABS as t}
        <button class:on={tab === t.id} onclick={() => go(t.id)}><Icon name={t.icon} size={18} /> {t.name}</button>
      {/each}
    {/if}
    {#if app.user?.is_admin || app.user?.rank === "curator"}
      {#if !app.user?.is_admin}<div class="group">{rank("curator").name}</div>{/if}
      <button class:on={tab === "contributors"} onclick={() => go("contributors")}><Icon name="star" size={18} /> {rank("contributor").plural}</button>
    {/if}
  </nav>

  <section class="panel" class:wide={tab === "corehealth"}>
    {#if tab === "display"}
      <h2>Look & feel</h2>
      {#each ["Color", "Neutral", "Monochrome"] as grp}
        <div class="tgroup">{grp}</div>
        <div class="themes">
          {#each THEMES.filter((t) => t.group === grp) as t}
            <button class="theme" class:on={p.ui.theme === t.id} onclick={() => { p.ui.theme = t.id; savePrefs(); }}>
              <span class="sw" style:background={`linear-gradient(135deg, ${t.colors.join(", ")})`}></span>
              {t.name}
            </button>
          {/each}
        </div>
      {/each}
      <div class="opt">
        <div><b>Cover size</b></div>
        <input type="range" min="120" max="260" step="10" bind:value={p.ui.cardSize} oninput={savePrefs} />
      </div>
      <div class="opt">
        <div><b>TV mode</b> <span class="tag-beta">Beta</span><div class="muted">A crossbar interface for the couch, made for a controller: systems run left to right, games top to bottom. To leave it, pick Exit TV mode at the far left of the bar (or the Exit button at the top right).</div></div>
        <label class="toggle"><input type="checkbox" checked={!!p.ui.tvMode} onchange={(e) => { p.ui.tvMode = e.currentTarget.checked; savePrefs(); }} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Show the player list</b><div class="muted">Everyone on this RcadeStation, who's online and what they're playing (right side, wide screens).</div></div>
        <label class="toggle"><input type="checkbox" checked={p.ui.showUsers !== false} onchange={(e) => { p.ui.showUsers = e.currentTarget.checked; savePrefs(); }} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Show titles under covers</b></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.ui.showTitles} onchange={savePrefs} /><span></span></label>
      </div>

    {:else if tab === "video"}
      <h2>Video</h2>
      <p class="muted">Defaults for every game. You can change them per game from the in-game menu.</p>
      <div class="opt">
        <div><b>Shader</b><div class="muted">CRT scanlines, smoothing, LCD effects. Handhelds keep their LCD look.</div></div>
        <select class="input" bind:value={p.video.shader} onchange={savePrefs}>
          <option value="auto">Console default (CRT – Easymode on TV consoles)</option>
          {#each SHADERS.filter((s) => !s.gb && !s.systems) as s}<option value={s.id}>{s.name}</option>{/each}
        </select>
      </div>
      <div class="opt">
        <div><b>Aspect ratio</b></div>
        <select class="input" bind:value={p.video.aspect} onchange={savePrefs}>
          {#each ASPECTS as a}<option value={a.id}>{a.name}</option>{/each}
        </select>
      </div>
      <div class="opt">
        <div><b>Integer scaling</b><div class="muted">Pixel-perfect size; may leave borders.</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.video.integer} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Bilinear smoothing</b></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.video.smooth} onchange={savePrefs} /><span></span></label>
      </div>

    {:else if tab === "audio"}
      <h2>Sound</h2>
      <div class="opt">
        <div><b>Game volume</b></div>
        <input type="range" min="0" max="1" step="0.05" bind:value={p.audio.volume} oninput={savePrefs} />
      </div>

    {:else if tab === "controls"}
      <h2>Controllers</h2>
      <ControlsPanel />

    {:else if tab === "gameplay"}
      <h2>Gameplay</h2>
      <div class="opt">
        <div><b>Resume where I left off</b><div class="muted">Play picks up from the automatic save made when you exit.</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.play.autoResume} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Save my place when I exit</b></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.play.autoSaveOnExit} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Let others watch my games</b><div class="muted">Other players can choose "Watch" on your card in the player list. Only your button presses are sent, so watching uses very little bandwidth. Works for systems with multiplayer sync support.</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.privacy.allowWatch} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Show my games on the home page</b><div class="muted">Others see what you've played lately under "Lately on RcadeStation", and your name in multiplayer session history. Turned off, you show as "a player".</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.privacy.showActivity} onchange={savePrefs} /><span></span></label>
      </div>

    {:else if tab === "achievements"}
      <h2>RetroAchievements</h2>
      {#if ra?.linked && ra.profile}
        <div class="card ra-card">
          {#if ra.profile.avatar}<img src={ra.profile.avatar} alt="" />{/if}
          <div class="grow">
            <div class="ra-name">{ra.profile.user}</div>
            <div class="muted">{(ra.profile.points ?? 0).toLocaleString()} hardcore points · {(ra.profile.softcore_points ?? 0).toLocaleString()} softcore{ra.profile.true_points ? ` · ${ra.profile.true_points.toLocaleString()} RetroPoints` : ""}</div>
            {#if ra.profile.motto}<div class="muted small">“{ra.profile.motto}”</div>{/if}
          </div>
          <button class="btn small danger" onclick={unlinkRA}>Unlink</button>
        </div>
      {:else if ra?.linked}
        <div class="card stack narrow">
          <div class="err">Linked, but RetroAchievements didn't answer: {ra.error}</div>
          <button class="btn small danger" onclick={unlinkRA}>Unlink</button>
        </div>
      {:else}
        <div class="card stack narrow">
          <b>Link your account</b>
          <p class="muted small">Enter your username and your <b>Web API key</b>. Find the key at
            <a class="link" href="https://retroachievements.org/settings" target="_blank" rel="noopener">retroachievements.org → Settings → Keys</a>.
            It only lets RcadeStation <i>read</i> your profile and progress.</p>
          <label class="field"><span>Username</span>
            <input class="input" placeholder="Your RetroAchievements username" bind:value={raForm.username} autocomplete="off" /></label>
          <label class="field"><span>API Key (not your password)</span>
            <input class="input mono" type="text" placeholder="Paste the Web API Key from your RetroAchievements settings" bind:value={raForm.api_key}
              autocomplete="off" spellcheck="false" /></label>
          <button class="btn primary" onclick={linkRA} disabled={raBusy || !raForm.username || !raForm.api_key}>Link account</button>
        </div>
      {/if}
      <div class="opt">
        <div><b>Hardcore mode</b><div class="muted">No save states, rewind, slow motion or 3D view while achievements are active. This takes effect once achievements can unlock in RcadeStation.</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.ra.hardcore} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="opt">
        <div><b>Achievement pop-ups</b><div class="muted">Shown in the bottom-right corner while you play.</div></div>
        <label class="toggle"><input type="checkbox" bind:checked={p.ra.popups} onchange={savePrefs} /><span></span></label>
      </div>
      <div class="note muted small">
        <b>About unlocking.</b> Right now RcadeStation <i>shows</i> each game's achievements and what you've unlocked elsewhere.
        Earning achievements while playing here needs RetroAchievements to approve RcadeStation as an emulator,
        which needs a RetroAchievements engine built into the cores. Both are on the roadmap. Signing in with a password will come with that approval.
      </div>

    {:else if tab === "account"}
      <h2>Profile & account</h2>
      <div class="card" style="margin-bottom:1.5rem"><AvatarPicker /></div>
      <div class="card stack narrow" style="margin-bottom:1rem">
        <b>Username</b>
        <div class="row">
          <input class="input grow" bind:value={myName} maxlength="32" autocomplete="username" spellcheck="false" />
          <button class="btn" onclick={saveName} disabled={!NAME_OK.test(myName.trim()) || myName.trim() === app.user?.username}>Save</button>
        </div>
        <div class="muted">2–32 letters, numbers, dots, dashes or underscores. You sign in with the new name afterwards (your email still works too).</div>
      </div>
      <div class="card stack narrow" style="margin-bottom:1rem">
        <b>Email</b>
        <div class="row">
          <input class="input grow" type="email" bind:value={myEmail} placeholder="you@example.com" autocomplete="email" />
          <button class="btn" onclick={saveEmail} disabled={!myEmail}>Save</button>
        </div>
      </div>
      <div class="card stack narrow">
        <b>Change password</b>
        <input class="input" type="password" placeholder="Current password" bind:value={pw.current} autocomplete="current-password" />
        <input class="input" type="password" placeholder="New password" bind:value={pw.new} autocomplete="new-password" />
        <button class="btn primary" onclick={changePw} disabled={!pw.current || pw.new.length < 6}>Update password</button>
      </div>
      {#if window.rcadeDesktop}
        <div class="card stack narrow" style="margin-top:1rem">
          <b>Desktop app</b>
          <div class="muted">Connected to {location.host}. Version {window.rcadeDesktop.version}.</div>
          <div class="row">
            {#if window.rcadeDesktop.changeServer}<button class="btn" onclick={() => window.rcadeDesktop.changeServer()}>Change server</button>{/if}
            <button class="btn" onclick={() => window.rcadeDesktop.settings()}>App settings and emulators</button>
          </div>
        </div>
      {/if}
      <button class="btn danger" style="margin-top:1.5rem" onclick={logout}><Icon name="exit" /> Sign out</button>

    {:else if tab === "library"}
      <h2>Library</h2>
      <ScanPanel ondone={loadAdmin} />
      <div class="opt">
        <div><b>Watch folders for new games</b><div class="muted">Like Plex: every few minutes each folder's file list is checked (nothing is opened), and a folder that changed is scanned on its own, so games copied to your shares appear by themselves. A share that's offline is left alone.</div></div>
        <select class="input" aria-label="Watch folders" value={admin.settings.library_watch?.enabled === false ? "0" : String(admin.settings.library_watch?.minutes || 5)}
          onchange={(e) => { const m = +e.currentTarget.value; saveSite({ library_watch: m ? { enabled: true, minutes: m } : { enabled: false } }); }}>
          <option value="1">Every minute</option><option value="5">Every 5 minutes</option><option value="15">Every 15 minutes</option><option value="60">Every hour</option><option value="0">Off</option>
        </select>
      </div>
      <div class="opt">
        <div><b>One version of each game</b><div class="muted">Hide extra regions and revisions of the same game (keeps USA, then World, Europe, Japan; newest revision; never betas or hacks).
          Files on your shares are never touched. {admin.settings.duplicates_hidden ? `${admin.settings.duplicates_hidden.toLocaleString()} versions hidden.` : ""} Arcade sets are left alone.</div></div>
        <div class="row">
          <button class="btn small" onclick={dedupeNow}>Re-check</button>
          <label class="toggle"><input type="checkbox" checked={admin.settings.hide_duplicates} onchange={async (e) => { await saveSite({ hide_duplicates: e.currentTarget.checked }); await loadSystems(); }} /><span></span></label>
        </div>
      </div>
      <div class="opt">
        <div><b>Missing box art</b><div class="muted">Retry every game without a cover (smarter matching, retries, sibling systems). Anything left can be fixed by hand.</div></div>
        <div class="row">
          <button class="btn small" onclick={findArt}>Find missing art</button>
          <button class="btn small" onclick={async () => { try { await api.post("/api/admin/refresh-metadata"); toast("Refreshing genres and details in the background…"); } catch (e) { toast(e.message, "error"); } }}>Refresh details</button>
          <button class="btn small" onclick={loadMissing}>{missing ? "Refresh list" : "Show list"}</button>
        </div>
      </div>
      {#if missing}
        <div class="missing">
          <div class="muted small">{missing.length.toLocaleString()} games without box art{missing.length ? ". Click one to pick its art." : ""}</div>
          {#each Object.entries(missing.reduce((a, g) => ((a[g.system_id] ||= []).push(g), a), {})) as [sid, list]}
            <details>
              <summary><b>{admin.systems.find((s) => s.id === sid)?.name || sid}</b> <span class="muted">· {list.length}</span></summary>
              <div class="mlist">
                {#each list as g (g.id)}
                  <button class="btn small" onclick={() => (fixGame = g)} title={g.file_name}>{g.title}</button>
                {/each}
              </div>
            </details>
          {/each}
        </div>
      {/if}
      <div class="section-title">Sources</div>
      <div class="list">
        {#each admin.sources as s}
          <div class="li">
            <Icon name={s.kind === "smb" ? "server" : "folder"} />
            <div class="grow"><b>{s.name}</b> {#if s.path}<span class="muted">/ {s.path}</span>{/if}</div>
            <button class="btn small" onclick={() => (mapping = s)}>Map folders</button>
            <button class="btn small danger" onclick={() => delSource(s)}>Remove</button>
          </div>
        {/each}
      </div>
      {#if mapping}
        <div class="card" style="margin-top:1rem">
          {#key mapping.id}
            <FolderMapper source={mapping} systems={admin.systems} onsaved={async (f) => { admin.folders = f; mapping = null; toast("Folders saved. Scan to pick up changes."); }} />
          {/key}
        </div>
      {/if}
      <details class="add"><summary class="btn small"><Icon name="plus" size={16} /> Add a source</summary>
        <div class="card" style="margin-top:1rem"><SourceForm onadded={async (s) => { await loadAdmin(); mapping = s; }} /></div>
      </details>
      <div class="section-title">Mapped folders <span class="count">{admin.folders.length}</span></div>
      <div class="list">
        {#each admin.folders as f}
          <div class="li">
            <span class="chip">{admin.systems.find((s) => s.id === f.system_id)?.short || f.system_id}</span>
            <div class="grow">{f.path || "/"} <span class="muted">· {f.source_name}</span></div>
            <span class="muted">{f.games} games</span>
            <button class="btn small icon" aria-label="Remove folder" onclick={() => delFolder(f)}><Icon name="trash" size={15} /></button>
          </div>
        {/each}
      </div>

    {:else if tab === "systems"}
      <h2>Systems</h2>
      <p class="muted">Choose which systems appear on the site. A system shows up once it's enabled and has games.</p>
      <div class="sysgrid">
        {#each admin.systems as s}
          <div class="sysc" class:off={!s.available}>
            <div class="grow">
              <div class="m">{s.maker} · {s.year}</div>
              <b>{s.name}</b>
              <div class="muted small">{s.available ? `${s.games} games · ${s.core}` : s.note}</div>
            </div>
            {#if s.available}
              <label class="toggle"><input type="checkbox" checked={s.enabled} onchange={() => toggleSystem(s)} /><span></span></label>
            {:else}
              <span class="chip">Coming later</span>
            {/if}
          </div>
        {/each}
      </div>
      <BordersPanel />

    {:else if tab === "bios"}
      <h2>BIOS</h2>
      {#if admin.systems.length}<BiosPanel systems={admin.systems} sources={admin.sources} />{/if}

    {:else if tab === "boottest"}
      <h2>Boot tests</h2>
      <BootTestPanel />
      <CoreUpdatePanel />

    {:else if tab === "soundrips"}
      <h2>Overnight Sound Test rips</h2>
      <SoundRipAutoPanel />

    {:else if tab === "corehealth"}
      <h2>Core health</h2>
      <CoreHealthPanel />

    {:else if tab === "contributors" && (app.user?.is_admin || app.user?.rank === "curator")}
      <ContributorsPanel />

    {:else if tab === "users"}
      <h2>Users</h2>
      <div class="list">
        {#each admin.users as u}
          <div class="li">
            <Avatar avatar={u.avatar} name={u.username} size={30} />
            <div class="grow"><b>{u.username}</b> {#if u.email}<span class="muted">· {u.email}</span>{/if} <span class="muted">· joined {fmtAgo(u.created_at)}</span></div>
            <label class="row small">Admin <span class="toggle"><input type="checkbox" checked={!!u.is_admin} onchange={(e) => setAdmin(u, e.currentTarget.checked)} /><span></span></span></label>
            {#if u.id !== app.user.id}<button class="btn small danger" onclick={() => delUser(u)}>Delete</button>{/if}
          </div>
        {/each}
      </div>
      <div class="card stack narrow" style="margin-top:1.5rem">
        <b>Add a user</b>
        <input class="input" placeholder="Username" bind:value={newUser.username} />
        <input class="input" type="email" placeholder="Email (optional)" bind:value={newUser.email} />
        <input class="input" type="password" placeholder="Password" bind:value={newUser.password} autocomplete="new-password" />
        <label class="row">Admin <span class="toggle"><input type="checkbox" bind:checked={newUser.is_admin} /><span></span></span></label>
        <button class="btn primary" onclick={addUser}>Create user</button>
      </div>

    {:else if tab === "site"}
      <h2>Site</h2>
      <div class="opt">
        <div><b>Who can create an account</b><div class="muted">"Anyone" shows Create account on the sign-in page (username, email and password).</div></div>
        <select class="input" value={admin.settings.registration_mode} onchange={(e) => saveSite({ registration_mode: e.currentTarget.value })}>
          <option value="closed">Nobody (admins add users)</option>
          <option value="open">Anyone who can reach the site</option>
        </select>
      </div>
      <div class="opt">
        <div><b>Show every system</b><div class="muted">List all playable systems in the sidebar, even ones with no games yet. Their pages show what's missing, so contributors can add games. Off: only systems with games are listed.</div></div>
        <span class="toggle"><input type="checkbox" checked={admin.settings.show_all_systems ?? true} onchange={async (e) => { await saveSite({ show_all_systems: e.currentTarget.checked }); await loadSystems(); }} /><span></span></span>
      </div>
      <div class="section-title">Multiplayer connections</div>
      <p class="muted small">Players connect directly to the host. STUN servers help them find a route through home routers. If friends on strict networks (some mobile or work connections) can't connect, add a TURN relay such as coturn.</p>
      <div class="card stack ice">
        <label class="field"><span>STUN servers (one per line, blank = Google's public ones)</span>
          <textarea class="input mono" rows="2" value={admin.settings.ice?.stun || ""} placeholder="stun:stun.l.google.com:19302"
            onchange={(e) => saveIce({ stun: e.currentTarget.value })}></textarea></label>
        <label class="field"><span>TURN server (optional)</span>
          <input class="input mono" value={admin.settings.ice?.turn_url || ""} placeholder="turn:your.server:3478" onchange={(e) => saveIce({ turn_url: e.currentTarget.value })} /></label>
        <div class="row">
          <label class="field grow"><span>TURN username</span><input class="input" value={admin.settings.ice?.turn_user || ""} onchange={(e) => saveIce({ turn_user: e.currentTarget.value })} /></label>
          <label class="field grow"><span>TURN password</span><input class="input" type="password" autocomplete="new-password" data-1p-ignore data-lpignore="true" value={admin.settings.ice?.turn_pass || ""} onchange={(e) => saveIce({ turn_pass: e.currentTarget.value })} /></label>
        </div>
      </div>
      <div class="opt">
        <div><b>GitHub token (optional)</b><div class="muted">Raises GitHub's rate limit for artwork lookups on very large libraries. Read-only public scope is enough.</div></div>
        <input class="input mono" type="text" name="rcade-github-token" autocomplete="off" spellcheck="false" data-1p-ignore data-lpignore="true"
          value={admin.settings.github_token} onchange={(e) => saveSite({ github_token: e.currentTarget.value })} placeholder="ghp_… (leave empty)" />
      </div>
      <div class="opt">
        <div><b>Discogs token (optional)</b><div class="muted">Adds Discogs to where ripped soundtracks get their song names (after MusicBrainz and Wikipedia). Free: sign in at
          <a href="https://www.discogs.com/settings/developers" target="_blank" rel="noopener">discogs.com › Settings › Developers</a> and generate a personal access token.</div></div>
        <input class="input mono" type="password" name="rcade-discogs-token" autocomplete="new-password" data-1p-ignore data-lpignore="true" aria-label="Discogs token"
          value={admin.settings.discogs_token || ""} onchange={(e) => saveSite({ discogs_token: e.currentTarget.value })} placeholder="Personal access token (leave empty)" />
      </div>
      <div class="opt">
        <div><b>Time to beat (IGDB)</b><div class="muted">Shows how long each game takes to beat in its info card. Free: create an application at
          <a href="https://dev.twitch.tv/console/apps" target="_blank" rel="noopener">dev.twitch.tv/console/apps</a> (OAuth redirect <span class="mono">http://localhost</span>, category Website Integration, client type Confidential) and paste its Client ID and a new secret here.</div></div>
        <div class="stack-sm">
          <input class="input mono" type="text" name="rcade-igdb-id" autocomplete="off" spellcheck="false" data-1p-ignore data-lpignore="true" aria-label="IGDB Client ID"
            value={admin.settings.igdb?.client_id || ""} onchange={(e) => saveSite({ igdb: { ...(admin.settings.igdb || {}), client_id: e.currentTarget.value } })} placeholder="Client ID" />
          <input class="input mono" type="password" name="rcade-igdb-secret" autocomplete="new-password" data-1p-ignore data-lpignore="true" aria-label="IGDB Client Secret"
            value={admin.settings.igdb?.client_secret || ""} onchange={(e) => saveSite({ igdb: { ...(admin.settings.igdb || {}), client_secret: e.currentTarget.value } })} placeholder="Client Secret" />
        </div>
      </div>
      <div class="opt">
        <div><b>RetroAchievements for everyone (optional)</b><div class="muted">Time to beat comes first from RetroAchievements. Players who linked their own account use their key; for everyone else, enter an account name and its web API key (retroachievements.org › Settings › Keys).</div></div>
        <div class="stack-sm">
          <input class="input" type="text" name="rcade-ra-site-user" autocomplete="off" spellcheck="false" data-1p-ignore data-lpignore="true" aria-label="RetroAchievements username"
            value={admin.settings.ra_site?.username || ""} onchange={(e) => saveSite({ ra_site: { ...(admin.settings.ra_site || {}), username: e.currentTarget.value } })} placeholder="Username" />
          <input class="input mono" type="password" name="rcade-ra-site-key" autocomplete="new-password" data-1p-ignore data-lpignore="true" aria-label="RetroAchievements web API key"
            value={admin.settings.ra_site?.key || ""} onchange={(e) => saveSite({ ra_site: { ...(admin.settings.ra_site || {}), key: e.currentTarget.value } })} placeholder="Web API key" />
        </div>
      </div>
      <div class="opt">
        <div><b>Translation (beta)</b><div class="muted">Japanese games on every system can show English in their own text boxes (Translate in the game menu, or F6).
          Each line is translated once and kept for everyone, so a free plan goes a long way. <b>DeepL</b> is recommended: its free API plan covers 500,000 characters a month; sign up at
          <a href="https://www.deepl.com/pro-api" target="_blank" rel="noopener">deepl.com/pro-api</a> and copy the key from your account's API Keys tab.
          An <b>LLM</b> can use any OpenAI-compatible address, such as Ollama (<span class="mono">http://your-pc:11434/v1</span>) or a paid API.</div></div>
        <div class="stack-sm">
          <select class="input" aria-label="Translation service" value={admin.settings.translate?.provider || "off"}
            onchange={(e) => saveSite({ translate: { ...(admin.settings.translate || {}), provider: e.currentTarget.value } })}>
            <option value="off">Off (only lines already translated)</option>
            <option value="deepl">DeepL (recommended)</option>
            <option value="openai">LLM (OpenAI-compatible)</option>
          </select>
          {#if admin.settings.translate?.provider === "deepl"}
            <input class="input mono" type="password" name="rcade-deepl-key" autocomplete="new-password" data-1p-ignore data-lpignore="true" aria-label="DeepL API key"
              value={admin.settings.translate?.deepl_key || ""} onchange={(e) => saveSite({ translate: { ...(admin.settings.translate || {}), deepl_key: e.currentTarget.value } })} placeholder="DeepL API key (free keys end in :fx)" />
          {:else if admin.settings.translate?.provider === "openai"}
            <input class="input mono" type="text" name="rcade-llm-url" autocomplete="off" spellcheck="false" aria-label="LLM address"
              value={admin.settings.translate?.openai_url || ""} onchange={(e) => saveSite({ translate: { ...(admin.settings.translate || {}), openai_url: e.currentTarget.value } })} placeholder="http://your-pc:11434/v1" />
            <input class="input mono" type="text" name="rcade-llm-model" autocomplete="off" spellcheck="false" aria-label="LLM model"
              value={admin.settings.translate?.openai_model || ""} onchange={(e) => saveSite({ translate: { ...(admin.settings.translate || {}), openai_model: e.currentTarget.value } })} placeholder="Model, e.g. qwen3:30b-instruct" />
            <input class="input mono" type="password" name="rcade-llm-key" autocomplete="new-password" data-1p-ignore data-lpignore="true" aria-label="LLM API key"
              value={admin.settings.translate?.openai_key || ""} onchange={(e) => saveSite({ translate: { ...(admin.settings.translate || {}), openai_key: e.currentTarget.value } })} placeholder="API key (if it needs one)" />
          {/if}
        </div>
      </div>
      {#each localPanels as Panel}<Panel />{/each}
      <div class="opt">
        <div><b>Re-run setup wizard</b></div>
        <button class="btn" onclick={async () => { await saveSite({ setup_complete: false }); navigate("/setup"); }}>Open wizard</button>
      </div>
      <h3 style="margin-top:2rem">Updates</h3>
      <div class="opt">
        <div>
          <b>RcadeStation {upd.status?.current || app.status?.version}</b>
          <div class="muted">
            {#if upd.status?.available}Version {upd.status.latest.version} is available.
            {:else if upd.status?.latest}You have the newest version.
            {:else}Not checked yet.{/if}
            {#if upd.status?.checked_at} Last checked {fmtAgo(upd.status.checked_at)}.{/if}
            {#if upd.status?.error} <span style="color: var(--warn)">Couldn't reach GitHub: {upd.status.error}</span>{/if}
          </div>
        </div>
        <div class="row" style="gap:0.5rem">
          <button class="btn" onclick={async () => { try { await checkNow(); toast("Checked for updates"); } catch (e) { toast(e.message, "error"); } }}>Check now</button>
          {#if upd.status?.available}<button class="btn primary" onclick={installUpdate}>Install {upd.status.latest.version}</button>{/if}
        </div>
      </div>
      {#if upd.status?.available && upd.status.latest.notes}
        <div class="card relnotes">{@html notesHtml(upd.status.latest.notes)}</div>
      {/if}
      <div class="opt">
        <div><b>Check for updates automatically</b><div class="muted">Every few hours the server asks GitHub for the latest release, and admins get a notice when there's a new one. This is the only outside request RcadeStation makes on its own.</div></div>
        <span class="toggle"><input type="checkbox" checked={upd.status?.check_enabled ?? true} onchange={async (e) => { await saveSite({ update_check: e.currentTarget.checked }); await loadUpdate(); }} /><span></span></span>
      </div>
      <p class="muted small">{upd.status?.updater ? "One-click updates are on (the updater helper is running)." : "One-click updates need the updater helper from the standard docker-compose.yml; without it, update with: docker compose pull && docker compose up -d"}</p>

      <h3 style="margin-top:2rem">Ranks</h3>
      <p class="muted">What each rank is called and its color in the player list. What a rank can do stays the same:
        {rank("contributor").plural.toLowerCase()} upload missing games, {rank("curator").plural.toLowerCase()} also hand out the {rank("contributor").name} rank, admins run the site.</p>
      <div class="ranks">
        {#each Object.keys(DEFAULT_RANKS) as k (k)}
          {@const r = rankEdit[k]}
          <div class="rank-row">
            <span class="rank-what">{k === "member" ? "Everyone else" : DEFAULT_RANKS[k].name}</span>
            <input class="input" maxlength="24" placeholder={DEFAULT_RANKS[k].name} bind:value={r.name} aria-label={`${k} name`} />
            <input class="input" maxlength="24" placeholder={DEFAULT_RANKS[k].plural} bind:value={r.plural} aria-label={`${k} plural`} />
            <input type="color" value={r.color || "#c8c8d8"} oninput={(e) => (r.color = e.currentTarget.value)} aria-label={`${k} color`} />
            <span class="rank-prev" style:color={r.color || null}>{r.plural || DEFAULT_RANKS[k].plural}</span>
          </div>
        {/each}
      </div>
      <div class="row" style="gap:0.6rem; margin: 0.8rem 0 2rem">
        <button class="btn primary" onclick={saveRanks}>Save ranks</button>
        <button class="btn" onclick={() => (rankEdit = structuredClone(DEFAULT_RANKS))}>Reset to defaults</button>
      </div>
      <div class="opt">
        <div><b>Show "Support RcadeStation" links</b><div class="muted">A Ko-fi link on the How to play page and here, for anyone who'd like to support the project's development.</div></div>
        <span class="toggle"><input type="checkbox" checked={admin.settings.support_link ?? true} onchange={(e) => saveSite({ support_link: e.currentTarget.checked })} /><span></span></span>
      </div>
      <p class="muted small">RcadeStation {app.status?.version} · open source (GPL-3.0) · emulation by EmulatorJS and libretro cores{#if app.status?.support_link !== false} · <a href={SUPPORT_URL} target="_blank" rel="noopener">♥ Support on Ko-fi</a>{/if}</p>
    {/if}
  </section>
</div>

<style>
  .stack-sm { display: flex; flex-direction: column; gap: 0.4rem; min-width: 16rem; }
  .settings { display: grid; grid-template-columns: 220px 1fr; gap: 2rem; align-items: start; }
  .relnotes { font-size: 0.88rem; line-height: 1.5; max-height: 18rem; overflow-y: auto; margin-bottom: 0.8rem; }
  .relnotes :global(h4) { margin: 0.5rem 0 0.2rem; }
  .relnotes :global(ul) { margin: 0.2rem 0; padding-left: 1.2rem; }
  .ranks { display: grid; gap: 0.5rem; max-width: 52rem; }
  .rank-row { display: grid; grid-template-columns: 8.5rem 1fr 1fr 44px 8rem; gap: 0.6rem; align-items: center; }
  .rank-row input[type="color"] { width: 44px; height: 40px; padding: 0; border: 1px solid var(--line); border-radius: 10px; background: none; cursor: pointer; }
  .rank-what { font-size: 0.85rem; color: var(--muted); }
  .rank-prev { font-size: 0.72rem; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }
  .tabs { position: sticky; top: 1.5rem; display: grid; gap: 2px; }
  .tabs .group { font-size: 0.7rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); opacity: 0.7; padding: 1rem 0.75rem 0.35rem; }
  .tabs button { display: flex; gap: 0.6rem; align-items: center; border: 0; background: none; text-align: left; padding: 0.6rem 0.75rem; border-radius: 10px; cursor: pointer; color: var(--muted); font-weight: 500; }
  .tabs button:hover { background: var(--surface); color: var(--text); }
  .tabs button.on { background: var(--grad-soft); color: var(--text); }
  .panel { min-width: 0; max-width: 980px; }
  .panel.wide { max-width: none; }
  h2 { margin: 0.4rem 0 1.2rem; font-size: 1.6rem; }
  .tag-beta { font-size: 0.6rem; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase; padding: 0.08rem 0.32rem; border-radius: 4px; background: var(--accent-2); color: #fff; vertical-align: 2px; }
  .opt { display: flex; justify-content: space-between; align-items: center; gap: 2rem; padding: 1rem 0; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
  .opt .input { max-width: 300px; }
  .opt .muted { font-size: 0.85rem; margin-top: 0.15rem; }
  /* the text takes the room, the switch stays in one column at the right edge (a long
     description used to push it down under the text, on the left) */
  .opt > div:first-child { flex: 1 1 18rem; min-width: 0; max-width: 46rem; }
  .opt > .toggle { flex: none; margin-left: auto; }
  input[type="range"] { width: 260px; accent-color: var(--accent-2); }
  .tgroup { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); margin: 1.2rem 0 0.6rem; }
  .themes { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 0.8rem; margin-bottom: 1rem; }
  .theme { display: grid; gap: 0.6rem; padding: 0.7rem; border-radius: 14px; background: var(--surface); border: 2px solid transparent; cursor: pointer; text-align: left; font-weight: 600; }
  .theme.on { border-color: var(--accent-2); }
  .sw { height: 56px; border-radius: 10px; }
  .narrow { max-width: 460px; }
  .ice { max-width: 640px; margin-bottom: 1rem; }
  .missing { display: grid; gap: 0.4rem; margin: 0.5rem 0 1rem; }
  .missing summary { cursor: pointer; padding: 0.45rem 0.6rem; border-radius: 8px; background: var(--surface); }
  .mlist { display: flex; flex-wrap: wrap; gap: 0.35rem; padding: 0.6rem 0.2rem; }
  .ra-card { display: flex; gap: 1rem; align-items: center; max-width: 640px; margin-bottom: 1rem; }
  .ra-card img { width: 64px; height: 64px; border-radius: 12px; }
  .ra-name { font-size: 1.3rem; font-weight: 700; }
  .link { color: var(--sky); text-decoration: underline; }
  .mono { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; font-size: 0.9rem; }
  .err { color: var(--danger); }
  .note { margin-top: 1.5rem; padding: 1rem 1.2rem; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); line-height: 1.5; }
  .list { display: grid; gap: 0.5rem; }
  .li { display: flex; gap: 0.8rem; align-items: center; padding: 0.6rem 0.9rem; border-radius: 12px; background: var(--surface); flex-wrap: wrap; }
  .add { margin-top: 1rem; }
  .add summary { list-style: none; }
  .sysgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 0.6rem; }
  .sysc { display: flex; align-items: center; gap: 1rem; padding: 0.9rem 1rem; border-radius: 14px; background: var(--surface); border: 1px solid var(--line); }
  .sysc.off { opacity: 0.55; }
  .sysc .m { font-size: 0.7rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.1em; }
  .small { font-size: 0.82rem; }
  .avatar { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; background: var(--grad); color: #fff; font-weight: 700; }
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    .settings { grid-template-columns: 1fr; gap: 1rem; }
    /* phones: the tabs become one strip that scrolls sideways, not three rows */
    .tabs { position: static; display: flex; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; margin: 0 -1rem; padding: 0 1rem;
      mask-image: linear-gradient(90deg, transparent, #000 1rem, #000 calc(100% - 1.5rem), transparent); }
    .tabs::-webkit-scrollbar { display: none; }
    .tabs button { flex: none; white-space: nowrap; }
    .tabs .group { display: none; }
    .rank-row { grid-template-columns: 1fr 1fr 44px; }
    .rank-what { grid-column: 1 / -1; margin-top: 0.4rem; }
    .rank-prev { display: none; }
  }
</style>
