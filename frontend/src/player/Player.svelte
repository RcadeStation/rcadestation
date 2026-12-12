<script>
  import { onMount, onDestroy } from "svelte";
  import { api, media, fmtAgo } from "../lib/api.js";
  import { SYSTEM_CORE_DEFAULTS, SHELLS, resolveVideo } from "../lib/prefs.js";
  import { mergePrefs, buildControls, playerMapping, buttonsFor, SHADERS, ASPECTS, HOTKEYS, FF_SPEEDS, RW_SPEEDS, REWIND_SYSTEMS, hotkeyHeld, labelsOf, KEYBOARD } from "../lib/prefs.js";
  import { STYLES, ffKeyName, labelButton } from "../lib/padstyle.js";
  import RemapGrid from "../components/RemapGrid.svelte";
  import PadButton from "../components/PadButton.svelte";
  import AchievementPopups from "./AchievementPopups.svelte";
  import { host as startHost, tapAudio } from "./netplay.js";
  import { packName, packSaves } from "./memstick.js";
  import { syncSession } from "./sync.js";
  import { registerGbShader, writeShaderTextures } from "./gbShader.js";
  import { registerLcdShaders, GRID_SHADERS, LCD_SYSTEMS } from "./lcdShader.js";
  import { registerCrtHyllian, writeCrtTextures } from "./crtHyllian.js";
  import { watchSession } from "./watch.js";
  import { signalling } from "./netplay.js";
  import ChatPopups from "./ChatPopups.svelte";
  import QuickChat from "./QuickChat.svelte";
  import { startGamepadNav, focusFirst } from "../lib/gamepad.js";
  import { loadEmulator, parseCoreOptions, HIGHLIGHTS, BLOCKED_OPTION, allowedOptions, optionLabel, fnv, measureRefresh, pacingFor } from "./ejs.js";
  import Icon from "../components/Icon.svelte";
  import ControllerGuide from "../components/ControllerGuide.svelte";
  import TouchPad from "./TouchPad.svelte";
  import { isFighting } from "../lib/genres.js";
  import { TOUCH_LAYOUTS } from "./touchLayouts.js";
  import { deviceHeaders } from "../lib/device.js";

  const gameId = Number(location.pathname.split("/")[2]);
  const qs = new URLSearchParams(location.search);
  const startSlot = qs.has("slot") ? Number(qs.get("slot")) : null;
  // input-sync (rollback) multiplayer: everyone runs the game, only inputs travel
  const syncMode = qs.get("sync") === "1" && !!qs.get("lobby");
  const inLobby = qs.get("lobby");                       // any multiplayer game (chat etc.)
  const isLobbyHost = qs.get("role") === "host";
  // video-stream multiplayer host (systems without a rollback core)
  const netLobby = isLobbyHost && !syncMode ? qs.get("lobby") : null;
  let hostConn = null;
  let syncConn = null;
  let syncStatus = $state(null);
  let isGB = $derived(["gb", "gbc"].includes(cfg?.system?.id));
  // Pass the controller: this is your turn in a relay (the relay's save, not your own)
  const relayId = qs.get("relay") ? Number(qs.get("relay")) : null;
  const relayMode = !!relayId;
  let relay = $state(null);       // the turn: {turn, remaining, next, has_state, has_save, ...}
  let relayLeft = $state(null);   // seconds left in the turn
  let relayEndAt = 0;             // performance.now() when the turn ends (timed turns)
  let relayStartAt = 0;           // performance.now() when the turn began (manual turns count up)
  let relayManual = $derived(relay?.mode === "manual");
  let relayWarned = false;
  let relayPassing = $state(false);
  // spectating someone else's game (input sync: only their inputs travel)
  const watchMode = qs.get("role") === "watch";
  const watchName = qs.get("wname") || "the player";
  let watchShader = $state("crt-easymode.glslp");     // the watch view's CRT look (CRT – Easymode)
  let watchConn = null;
  let watchStatus = $state(null);
  // solo game that others can watch: a listener until the first spectator arrives
  let watchSig = null;
  let spectators = $state([]);
  const FPS = { nes: 60.0988, fds: 60.0988, snes: 60.0988, gb: 59.7275, gbc: 59.7275, gba: 59.7275, md: 59.9228, sms: 59.9228, gg: 59.9228, sg1000: 59.9228, segacd: 59.9228 };
  // the game's own frame rate when the core reports it (arcade boards differ), else the system's
  const gameFps = () => { try { const f = emu?.gameManager?.Module?._rcade_fps?.(); if (f > 30 && f < 90) return f; } catch {} return FPS[cfg.system.id] || 60; };
  let pacing = null;
  let stats = $state(null);      // performance overlay (toggle in the menu or F2)
  let statsTimer;
  function toggleStats() {
    if (stats) { clearInterval(statsTimer); stats = null; return; }
    let lastF = emu?.gameManager?.getFrameNum?.() || 0, lastT = performance.now();
    stats = { fps: 0 };
    statsTimer = setInterval(async () => {
      const f = emu?.gameManager?.getFrameNum?.() || 0, t = performance.now();
      const fps = Math.round(((f - lastF) * 1000) / (t - lastT));
      lastF = f; lastT = t;
      stats = { fps, hz: pacing?.hz, pace: pacing ? (pacing.vsync ? `vsync, 1 frame per ${pacing.swap} refresh${pacing.swap > 1 ? "es" : ""}` : "timer (non-60Hz-multiple display)") : "",
                guests: hostConn ? await hostConn.stats() : null, sync: syncConn?.stats() || null };
    }, 1000);
  }
  let guests = $state([]);

  let cfg = $state(null);
  let prefs = $state(null);
  let emu = null;
  let started = $state(false);
  let error = $state("");
  // nightly boot test (tools/boottest): the test browser reads how the start went from window.__rcadeBoot
  const bootTest = qs.get("boottest") === "1";
  const bootT0 = performance.now();
  if (bootTest) window.__rcadeBoot = { state: "loading", error: "", startMs: null };
  $effect(() => {
    const b = bootTest && window.__rcadeBoot;
    if (!b) return;
    if (error) { b.state = "error"; b.error = error; }
    else if (started && b.state === "loading") { b.state = "started"; b.startMs = Math.round(performance.now() - bootT0); }
  });
  let status = $state("Getting things ready…");
  // loading progress: EmulatorJS writes each step ("Download Game Data 45%",
  // "Decompress Game Data 80%"...) into its status line. We read that and turn it
  // into one bar that only moves forward, so big PS1/PSP games don't look stuck.
  let load = $state({ pct: 0, step: "" });
  const STAGES = [
    [/core/i, "Loading the emulator", 0, 12],
    [/bios/i, "Loading BIOS files", 12, 18],
    [/parent|patch/i, "Loading extra game files", 18, 22],
    [/download game data/i, "Downloading the game", 22, 80],
    [/decompress game data/i, "Unpacking the game", 80, 94],
    [/state/i, "Loading your save", 94, 97],
  ];
  // Game files (main file + extra discs) are measured from the downloads
  // themselves: EmulatorJS reports nothing while it fetches extra disc files.
  const gameDl = new Map();      // url -> {loaded, total}
  function hookDownloads() {
    if (XMLHttpRequest.prototype.__rcadeHooked) return;
    XMLHttpRequest.prototype.__rcadeHooked = true;
    const open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      const u = String(url);
      if (/\/api\/games\/\d+\/(rom|file)\//.test(u)) {
        gameDl.set(u, { loaded: 0, total: 0 });
        this.addEventListener("progress", (e) => gameDl.set(u, { loaded: e.loaded, total: e.lengthComputable ? e.total : 0 }));
        this.addEventListener("load", () => { const d = gameDl.get(u); if (d) gameDl.set(u, { loaded: d.total || d.loaded, total: d.total || d.loaded }); });
      }
      return open.call(this, method, url, ...rest);
    };
  }
  const fmtBytes = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : `${Math.round(n / 1e6)} MB`;
  function gameProgress() {
    if (!gameDl.size) return null;
    const expected = 1 + Object.keys(cfg?.external_files || {}).length;
    const known = [...gameDl.values()].filter((d) => d.total > 0);
    if (!known.length) return null;
    const big = known.filter((d) => d.total > 1e6);           // ignore playlists/cue sheets when estimating
    const avg = (big.length ? big : known).reduce((a, d) => a + d.total, 0) / (big.length || known.length);
    const total = known.reduce((a, d) => a + d.total, 0) + Math.max(0, expected - gameDl.size) * avg + (gameDl.size - known.length) * avg;
    const loaded = [...gameDl.values()].reduce((a, d) => a + d.loaded, 0);
    return { frac: Math.min(1, loaded / total), loaded, total };
  }

  let loadTimer;
  function watchLoading() {
    clearInterval(loadTimer);
    loadTimer = setInterval(() => {
      if (started || error) { clearInterval(loadTimer); return; }
      const text = (window.EJS_emulator?.textElem?.innerText || "").trim();
      const g = gameProgress();
      if (g && g.frac < 1 && !/decompress game data/i.test(text)) {
        load.pct = Math.max(load.pct, 22 + 58 * g.frac);
        load.step = `Downloading the game · ${fmtBytes(g.loaded)} of ${fmtBytes(g.total)}`;
        return;
      }
      if (!text) return;
      const stage = STAGES.find(([re]) => re.test(text));
      const pctM = text.match(/(\d+)%\s*$/), mbM = text.match(/([\d.]+)\s*MB\s*$/i);
      if (stage) {
        const [, label, lo, hi] = stage;
        const frac = pctM ? Math.min(100, Number(pctM[1])) / 100 : 0;
        load.pct = Math.max(load.pct, lo + (hi - lo) * frac);
        load.step = label + (pctM ? ` · ${pctM[1]}%` : mbM ? ` · ${Number(mbM[1]).toFixed(1)} MB` : "");
      } else if (/start|loading/i.test(text) && load.pct > 0) {
        load.pct = Math.max(load.pct, 97);
        load.step = "Starting the game";
      }
    }, 120);
  }
  let menu = $state(false);
  // controller guide: beside the menu, full size from the menu, and once per system on first play
  // The guide shows your controller. A page only sees a pad once a button is
  // pressed on it, so remember the last one used on this browser; show the
  // keyboard only if no pad was ever seen, or game keys are pressed in play.
  const seenPad = (() => { try { return localStorage.getItem("rcade.pad"); } catch { return null; } })();
  let lastInput = $state(seenPad ? "pad" : "keyboard");
  let guideStyle = $derived(lastInput === "keyboard" ? "keyboard" : padStyle);
  const GAME_KEYS = new Set(Object.values(KEYBOARD));
  const KEYNAMES = { ArrowUp: "up arrow", ArrowDown: "down arrow", ArrowLeft: "left arrow", ArrowRight: "right arrow", Enter: "enter", Tab: "tab", " ": "space", Shift: "shift" };
  function rememberPad(st) {
    padStyle = st;
    lastInput = "pad";
    try { localStorage.setItem("rcade.pad", st); } catch {}
  }
  let firstGuide = $state(false);
  let guideHold = $state(0);      // 0..1 while B is held to leave the full guide
  let guideRelease = false;       // left the guide by holding B: the menu ignores pads until B is let go
  let panel = $state("main");
  let states = $state([]);
  let coreOpts = $state([]);
  let coreVals = $state({});
  let ff = $state(false);
  let rewinding = false;
  let rewindOn = $state(false);   // rewind history kept by this run (chosen at boot: RetroArch can't switch it on later)
  let padStyle = $state((() => { try { return localStorage.getItem("rcade.pad") || "xbox"; } catch { return "xbox"; } })());
  let remapPlayer = $state(0);
  let popups;
  let discs = $state({ count: 0, current: 0 });
  let busy = $state("");
  let box = $state({ w: 0, h: 0 });
  let shellMissing = $state([]);     // shell pictures this server doesn't have
  let portrait = false;      // WonderSwan game held upright
  let shell = $state(null);   // console shell around a handheld game: {src, x, y, w, h, lcd, hole}
  let vw = $state(innerWidth), vh = $state(innerHeight);
  // touchscreens: on-screen controls while no controller is connected
  let touchDevice = $state(matchMedia("(pointer: coarse)").matches);
  let padCount = $state(0);
  let showTouch = $derived(touchDevice && started && !error && !watchMode && padCount === 0 && prefs?.input.touchPad !== "off");
  let touchPortrait = $derived(showTouch && vh > vw);
  let touchLayoutId = $derived(cfg?.system?.id);
  let resetArmed = $state(false);
  let resetArmT;
  function touchReset() {
    if (!resetArmed) { resetArmed = true; flash("Tap Reset again to reset the game"); clearTimeout(resetArmT); resetArmT = setTimeout(() => (resetArmed = false), 2500); return; }
    resetArmed = false;
    reset();
  }
  function touchSend(slot, v) { try { emu?.gameManager?.simulateInput(0, slot, v); } catch {} }
  let sysPrefs = $state({});
  let exiting = false;
  let lastSaveHash = null;
  let saveName = null;
  // the server copy this player's save continues from ("none": it started without one);
  // sent with every upload so the server can tell when another device wrote in between
  let saveBase = "none";
  let newerSave = $state(null);   // another device saved after this one loaded: { device, updated_at }
  let dropLocalSave = false;      // reloading to take that save: never upload this one on the way out
  let timers = [];
  let playedSince = 0;
  let pendingSeconds = 0;

  // Empties the emulator's save folder database (EmulatorJS keeps it in
  // IndexedDB as "/data/saves"). Not deleteDatabase(): a delete waits until
  // every other page with the database open closes it, and the emulator
  // never closes it, so with a game still open in another tab the delete
  // waited forever and the emulator's own open queued up behind it (the game
  // never started). Emptying the stores works alongside other connections.
  function clearLocalSaves() {
    return new Promise((done) => {
      const t = setTimeout(done, 3000);   // never hold up the start for it
      const finish = () => { clearTimeout(t); done(); };
      try {
        const q = indexedDB.open("/data/saves");
        q.onupgradeneeded = () => q.transaction.abort();   // no database yet: leave it to the emulator
        q.onerror = finish;
        q.onblocked = finish;
        q.onsuccess = () => {
          const db = q.result, names = [...db.objectStoreNames];
          db.onversionchange = () => db.close();
          if (!names.length) { db.close(); return finish(); }
          const tx = db.transaction(names, "readwrite");
          for (const n of names) tx.objectStore(n).clear();
          tx.oncomplete = tx.onerror = tx.onabort = () => { db.close(); finish(); };
        };
      } catch { finish(); }
    });
  }

  // ------------------------------------------------------------ boot
  onMount(async () => {
    try {
      // Battery saves live on the server only (per user). Clear the browser's
      // copy so a shared computer never mixes saves between accounts.
      await clearLocalSaves();

      // boot test of a core update: "cores=installed" asks for the installed core, to compare speed with the new build
      cfg = await api.get(`/api/games/${gameId}/play${bootTest && qs.get("cores") === "installed" ? "?installed=1" : ""}`);
      prefs = mergePrefs(cfg.prefs);
      document.documentElement.dataset.theme = prefs.ui.theme;
      document.title = `${cfg.game.title} · RcadeStation`;
      post("rcade:title", { title: `Playing ${cfg.game.title} (${cfg.system.short}) · RcadeStation` });
      sysPrefs = prefs.systems[cfg.system.id] || {};

      let saveBytes = null;
      if (relayMode) {
        relay = await api.post(`/api/relays/${relayId}/start`);
        if (relay.game_id !== gameId) throw new Error("This relay is for a different game.");
        if (relay.core_changed && relay.has_state) throw new Error("This relay's progress was saved with an earlier emulator for this system and can't be loaded.");
        if (relay.has_save) {
          const r = await api.get(`/api/relays/${relayId}/turns/${relay.turn}/resume/save`, { raw: true });
          saveBytes = new Uint8Array(await r.arrayBuffer());
          saveName = relay.save_name || null;
        }
      } else if (cfg.has_save && !watchMode) {
        const r = await api.get(`/api/games/${gameId}/save`, { raw: true });
        saveBytes = new Uint8Array(await r.arrayBuffer());
        saveName = decodeURIComponent(r.headers.get("X-Save-Name") || "");
        saveBase = r.headers.get("X-Save-Sha1") || "none";
        lastSaveHash = fnv(saveBytes);
        saveName = carryOverSave(saveName, cfg.core);
      }
      if (cfg.psp_disc_id) saveName = packName(cfg.psp_disc_id);

      if (netLobby) tapAudio(); // send game sound to the other players
      const threads = cfg.threads && window.crossOriginIsolated;
      if (cfg.threads && !threads) throw new Error("This system needs the site to be opened over HTTPS.");
      if (cfg.bios_missing.length) status = `Missing BIOS (${cfg.bios_missing.join(", ")}); trying anyway…`;

      const video = resolveVideo(prefs.video, cfg.system.id, sysPrefs, ["shader", "aspect", "smooth", "integer"]);
      if (watchMode) video.shader = watchShader;   // spectators see the game through a CRT shader
      cfg.prefs_video = video;
      const options = { ...(SYSTEM_CORE_DEFAULTS[cfg.system.id] || {}), ...allowedOptions(sysPrefs.coreOptions) };
      // rewind keeps a state every few frames: only when a button is picked, on light systems, playing alone
      rewindOn = rewindAllowed() && (prefs.input.rwKey || "none") !== "none";
      if (rewindOn) options.rewindEnabled = "enabled";

      pacing = pacingFor(await measureRefresh());
      hookDownloads();
      watchLoading();
      if (isGB) await registerGbShader();      // Game Boy shaders (their textures are ~300 KB)
      if (LCD_SYSTEMS.has(cfg.system.id)) registerLcdShaders();   // handheld LCD shaders (small text)
      await registerCrtHyllian();              // CRT – Hyllian (shader + a 15 KB colour LUT)
      emu = await loadEmulator({
        pacing,
        cfg, element: "#game", controls: buildControls(prefs.input, sysPrefs.controls), options,
        volume: prefs.audio.volume, color: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#4d6bff",
        threads, saveBytes, saveName, netplay: syncMode || (bootTest && cfg.rollback),   // boot test: rollback games are checked as netplay runs them
        hooks: {
          start: onStart,
          exit: () => { if (!started && !exiting) error = "The emulator couldn't start this game (unsupported file, or a BIOS is missing)."; },
          error: (msg) => {
            if (started) return;
            error = /network/i.test(msg || "")
              ? "Couldn't download the game from the server. The game library may be unreachable right now; try again in a moment."
              : `The emulator couldn't start this game: ${msg || "unknown error"}.`;
          },
        },
      });
    } catch (e) {
      error = e.message || String(e);
    }

    // (in the full controller guide every button is for testing: hold B to leave)
    startGamepadNav({ isSuspended: () => !menu || panel === "guide" || guideRelease, onPadStyle: rememberPad });
    timers.push(setInterval(pollCombo, 16));
    timers.push(setInterval(tickPlaytime, 1000));
    timers.push(setInterval(syncSave, 20000));
    timers.push(setInterval(layout, 500));
    window.addEventListener("message", (e) => {
      if (e.origin === location.origin && e.data?.type === "rcade:exit-request") exitGame();
      if (e.origin === location.origin && e.data?.type === "rcade:relay-request" && relayMode) {
        popups?.push({ eyebrow: "Pass the controller", title: `${String(e.data.name || "Someone")} would like a turn`, subtitle: "Hand off from the menu when you're ready", duration: 6000 });
      }
      if (e.origin === location.origin && e.data?.type === "rcade:set-volume" && prefs) setVolume(Math.max(0, Math.min(1, Number(e.data.volume) || 0)));
    });
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("keyup", onKeyUp, true);
    window.addEventListener("resize", () => { vw = innerWidth; vh = innerHeight; layout(); });
    window.addEventListener("rcade:back", () => menu && (panel === "main" ? closeMenu() : goBack()));
    window.addEventListener("pagehide", flushPlaytime);
    window.addEventListener("touchstart", () => { if (!touchDevice) { touchDevice = true; } }, { passive: true, once: true });
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") { syncSave(); flushPlaytime(); }
      else checkNewerSave();
    });
    if (!watchMode && !syncMode && !relayMode) checkNewerSave(true);
    if (relayMode) {
      timers.push(setInterval(relayTick, 500));
      timers.push(setInterval(() => relayCheckpoint().catch(() => {}), 120000));
    }
  });

  onDestroy(() => { timers.forEach(clearInterval); clearInterval(loadTimer); });

  // EmulatorJS only gives a controller a player slot if it notices it after its
  // controls panel exists; a pad that was already connected can be left with no
  // player at all (the game then ignores it). Make sure every pad has a slot.
  function ensurePads() {
    try {
      const sel = emu.gamepadSelection, pads = emu.gamepad?.gamepads || [];
      if (!sel) return;
      let changed = false;
      for (const p of pads) {
        if (!p) continue;
        const key = p.id + "_" + p.index;
        if (sel.includes(key)) continue;
        const free = sel.findIndex((x) => !x);
        if (free < 0) break;
        sel[free] = key;
        changed = true;
      }
      if (changed) emu.updateGamepadLabels?.();
    } catch {}
  }

  function mkdirs(FS, path) {
    let cur = "";
    for (const part of path.split("/").slice(1, -1)) {
      cur += "/" + part;
      try { FS.mkdir(cur); } catch {}
    }
  }

  const pick = (o, keys) => Object.fromEntries(keys.filter((k) => o[k] !== undefined).map((k) => [k, o[k]]));
  const post = (type, extra = {}) => window.parent !== window && window.parent.postMessage({ type, ...extra }, location.origin);

  let startHandled = false;
  const RELOAD_EACH_FRAME = new Set(["gba", "arcade", "psx", "a7800", "coleco", "ws", "wsc", "32x"]);
  const NO_LOAD_CHECK = new Set(["dos"]);

  async function onStart() {
    if (startHandled) return; // EmulatorJS can report "start" more than once
    startHandled = true;
    started = true;
    const gm = emu.gameManager;
    // Systems whose core loads a state slightly differently depending on what
    // it held before (mGBA's sound, FBNeo's Neo Geo): in multiplayer, every
    // frame continues from its snapshot loaded back (see cores/apply_patch.py)
    if (RELOAD_EACH_FRAME.has(cfg.system.id)) gm.Module._rcade_set_reload?.(1);
    // apply visual prefs
    const v = cfg.prefs_video;
    if (isGB) writeShaderTextures(gm.FS);
    writeCrtTextures(gm.FS);
    if (cfg.system.id === "ws" || cfg.system.id === "wsc") orientWonderSwan(gm);
    if (v.shader && v.shader !== "disabled") emu.enableShader(v.shader);
    layout();
    // server save landed under the wrong name? (first run of a game) fix it up
    if (!cfg.psp_disc_id) try {   // (PSP saves are memory-stick folders: see memstick.js)
      const path = gm.getSaveFilePath();
      const want = path.replace(/^\/data\/saves\//, "");
      if (saveName && want && saveName !== want && (relayMode ? relay?.has_save : cfg.has_save)) {
        // first run with a save from elsewhere: move it to where this core looks
        const bytes = gm.FS.readFile(`/data/saves/${saveName}`);
        mkdirs(gm.FS, path);
        gm.FS.writeFile(path, bytes);
        gm.loadSaveFiles();
      }
      saveName = want;
    } catch (e) { console.warn(e); }
    applyFFSpeed();
    applyRewindSpeed();
    coreOpts = parseCoreOptions(gm.getCoreOptions()).filter((o) => !BLOCKED_OPTION.test(o.key));
    coreVals = Object.fromEntries(coreOpts.map((o) => [o.key, (sysPrefs.coreOptions || {})[o.key] ?? (SYSTEM_CORE_DEFAULTS[cfg.system.id] || {})[o.key] ?? o.def]));
    try { discs = { count: gm.getDiskCount(), current: gm.getCurrentDisk() }; } catch {}
    // A file the core couldn't load leaves it running with no content.
    // Cores with save-state support report that as a zero-size state.
    // A streamed disc (discStream.js) can take longer to load over a slow
    // connection, so keep checking for a while before giving up.
    const loadDeadline = performance.now() + (window.EJS_emulator?.rcadeStreams?.length ? 30000 : 0);
    // DOSBox Pure has no state while its start menu is up, and shows its own
    // message for a file it can't mount, so it skips this check.
    const checkLoaded = () => {
      try {
        const info = String(gm.functions.saveStateInfo());
        // cores that can't take save states (Jaguar, Plus/4) report a zero size:
        // their game is loaded if frames are coming (found by the nightly boot test)
        if (/^Size is zero/.test(info) && gm.getFrameNum() > 30) return;
        if (!NO_LOAD_CHECK.has(cfg.system.id) && gm.supportsStates() && !info.endsWith("|1")) {
          if (performance.now() < loadDeadline) return setTimeout(checkLoaded, 1500);
          pauseEmu(true);
          started = false;
          error = "The emulator couldn't load this game file. It may be corrupt, in a format this core doesn't support, or need a BIOS.";
        }
      } catch {}
    };
    setTimeout(checkLoaded, 1500);
    if (!watchMode) api.post(`/api/games/${gameId}/playtime`, { seconds: 0, launch: true }).catch(() => {});
    playedSince = performance.now();
    if (relayMode) {
      if (relay.has_state) setTimeout(loadRelayState, 250);
      relayStartAt = performance.now() - (relay.elapsed || 0) * 1000;
      if (relay.mode === "manual") {
        relayLeft = relay.elapsed || 0;
        flash(`${relay.has_state ? "Your turn!" : "You're first!"} Hand off the controller from the menu when you're ready.`, 4500);
      } else {
        relayEndAt = performance.now() + relay.remaining * 1000;
        flash(relay.has_state ? `Your turn! ${fmtClock(relay.remaining)} on the clock.` : `You're first! ${fmtClock(relay.remaining)} on the clock.`, 4000);
      }
    } else if (!watchMode && startSlot !== null && cfg.states.some((s) => s.slot === startSlot)) {
      setTimeout(() => loadState(startSlot, true), 250);
    }
    refreshStates();
    if (!watchMode) showAchievementSummary();
    maybeFirstGuide();
    if (watchMode) { startWatching(gm); post("rcade:hud", { volume: prefs.audio.volume, quiet: true }); }
    else if (cfg.rollback && !inLobby) listenForSpectators(gm);
    ensurePads();
    timers.push(setInterval(ensurePads, 2000));
    if (syncMode) try {
      syncConn = syncSession({
        gm, lobbyId: inLobby, isHost: isLobbyHost, hostId: Number(qs.get("host")), name: cfg.user_name || "",
        mySlot: Number(qs.get("pslot")) || 0,
        slots: (qs.get("slots") || "").split(",").filter(Boolean).map(Number),
        fps: gameFps(), ice: cfg.ice_servers,
        // the host's core options win, so every copy emulates the same way
        getOptions: () => $state.snapshot(coreVals),
        setOptions: applyHostOptions,
        onStatus: (st) => {
          syncStatus = { ...(syncStatus || {}), ...st };
          if (st.left !== undefined) flash(`Player ${st.left + 1} left the game`);
          if (st.phase === "busy") error = "This game is already under way. Ask the host to start a new one.";
          if (st.phase === "host-left" && !isLobbyHost) { flash("The host ended the game"); setTimeout(exitGame, 1500); }
        },
      });
    } catch (e) {
      console.error("[sync]", e);
      pauseEmu(true);
      started = false;
      error = "Your browser loaded an outdated copy of the emulator, so this multiplayer game can't stay in step. Close the game and reload the page (Ctrl+Shift+R), then start again.";
    }
    if (netLobby) {
      hostConn = startHost({
        lobbyId: netLobby, canvas: emu.canvas, ice: cfg.ice_servers,
        onInput: (slot, i, v) => { try { gm.functions.simulateInput(slot, i, v); } catch {} },
        onGuests: (list) => {
          const before = guests.filter((g) => g.state === "connected").length;
          guests = list;
          const now = list.filter((g) => g.state === "connected").length;
          if (now > before) popups?.push({ eyebrow: "Multiplayer", title: `Player ${list.find((g) => g.state === "connected")?.slot + 1} connected`, subtitle: `${now} other player${now > 1 ? "s" : ""} in the game`, duration: 3500 });
        },
      });
    }
  }

  function startWatching(gm) {
    try {
      watchConn = watchSession({
        gm, sourceId: Number(qs.get("source")), name: cfg.user_name || "", ice: cfg.ice_servers,
        fps: gameFps(),
        setOptions: applyHostOptions,
        onStatus: (st) => {
          watchStatus = st;
          if (st.phase === "ended") { flash(`${watchName} stopped playing`); setTimeout(exitGame, 1800); }
        },
      });
    } catch (e) {
      console.error("[watch]", e);
      started = false;
      error = "Your browser loaded an outdated copy of the emulator. Close this and reload the page (Ctrl+Shift+R), then try again.";
    }
  }

  /** The host's core options, on a guest or spectator. Only values that differ
   *  are set: any change makes some cores re-apply settings to the running
   *  machine (FBNeo rewrites DIP switches and cheat memory), which would make
   *  this machine differ from the host's right after taking its state. */
  function applyHostOptions(opts) {
    const gm = emu?.gameManager;
    for (const [k, v] of Object.entries(allowedOptions(opts))) {
      if (coreVals[k] === v) continue;
      try { gm.setVariable(k, v); coreVals[k] = v; } catch {}
    }
  }

  /** A solo game on a rollback core can be watched: wait for a spectator, then
   *  switch the running game into step mode and start sending inputs. */
  function listenForSpectators(gm) {
    watchSig = signalling(null, (from, data) => {
      if (syncConn || !data?.hello || !data.watch) return;
      try {
        // RetroArch's own fast forward would stall step mode: carry it over as our speed
        const wasFF = ff;
        if (wasFF) gm.toggleFastForward(0);
        syncConn = syncSession({
          gm, solo: true, sig: watchSig, name: cfg.user_name || "", ice: cfg.ice_servers,
          fps: gameFps(),
          getOptions: () => $state.snapshot(coreVals),
          onSpectators: (names) => {
            const added = names.filter((n) => !spectators.includes(n));
            for (const n of added) popups?.push({ eyebrow: "Spectator", title: `${n} is watching`, duration: 3500 });
            spectators = names;
          },
        });
        if (wasFF) syncConn.setSpeed(ffRatio());
        syncConn.handleSignal(from, data);
      } catch (e) { console.warn("[watch] can't broadcast:", e); }
    });
  }

  async function showAchievementSummary() {
    if (prefs.ra?.popups === false) return;
    try {
      const a = await api.get(`/api/games/${gameId}/achievements`);
      if (a.status !== "ok") return;
      popups?.push({
        icon: a.icon, title: a.title || cfg.game.title,
        subtitle: `${a.earned} of ${a.total} achievements · ${a.points_earned}/${a.points_total} points`,
        eyebrow: "RetroAchievements", duration: 5000,
      });
    } catch {}
  }

  // ------------------------------------------------------------ layout / aspect
  function layout() {
    shell = null;
    if (!emu?.gameManager || !started) { box = { w: vw, h: vh }; return; }
    const S0 = SHELLS[cfg?.system?.id];
    const S = portrait && S0?.portrait ? S0.portrait : S0;
    const src = shellSrc(S);
    const useShell = src && curVideo.border && !watchMode && !touchPortrait;
    syncScreenGap(useShell ? S : null);
    if (useShell) { layoutShell(S); return; }
    const v = { ...prefs.video, ...pick(sysPrefs, ["aspect", "integer"]) };
    let ar;
    const gm = emu.gameManager;
    // a core reporting no aspect (0, e.g. DeSmuME) means its picture's own width/height
    const dw = gm.getVideoDimensions("width"), dh = gm.getVideoDimensions("height");
    const coreAr = gm.getVideoDimensions("aspect") || (dw > 0 && dh > 0 ? dw / dh : 4 / 3);
    if (v.aspect === "4:3") ar = 4 / 3;
    else if (v.aspect === "16:9") ar = 16 / 9;
    else if (v.aspect === "full") ar = vw / vh;
    else ar = coreAr;
    // portrait with on-screen controls: the game takes the top, the controls the bottom
    // landscape with on-screen controls: keep the game between the two thumb areas,
    // and above Start/Select (same unit as TouchPad's --u)
    const touchLand = showTouch && !touchPortrait;
    const u = Math.min(70, Math.max(42, Math.min(vw, vh) * 0.15));
    const hasCenter = !!(TOUCH_LAYOUTS[touchLayoutId]?.center?.length);
    const availW = touchLand ? Math.max(vw * 0.55, vw - 2 * (u * 3.3 + 14)) : vw;
    const availH = touchPortrait ? Math.max(vh * 0.4, vh - Math.max(vw * 0.95, vh * 0.42))
      : touchLand && hasCenter ? Math.max(vh * 0.7, vh - u * 0.95) : vh;
    let w = availW, h = availW / ar;
    if (h > availH) { h = availH; w = availH * ar; }
    // LCD-grid shaders need a whole-number scale or the grid beats unevenly
    // (not for spectators: the picture fills the watch page's CRT)
    if ((v.integer || GRID_SHADERS.includes(curVideo.shader)) && v.aspect !== "full" && !watchMode) {
      const bh = gm.getVideoDimensions("height") || 224;
      const n = Math.max(1, Math.floor(h / bh));
      h = bh * n; w = h * ar;
    }
    box = touchPortrait || touchLand
      ? { w: Math.round(w), h: Math.round(h), x: Math.round((vw - w) / 2), y: Math.round(Math.max(0, (availH - h) / 2)) }
      : { w: Math.round(w), h: Math.round(h) };
  }
  $effect(() => { touchPortrait; showTouch; if (started) layout(); });

  /** A battery save made by a system's previous core, renamed to where the
   *  current core looks for it before the game boots (the core reads it only
   *  then). DS: melonDS kept a raw "melonDS/<game>.sav"; DeSmuME reads
   *  "DeSmuME/<game>.dsv", which is the same raw data (it adds its footer the
   *  next time it writes). */
  function carryOverSave(name, core) {
    const m = /^melonDS\/(.+)\.sav$/i.exec(name || "");
    if (core === "desmume" && m) return `DeSmuME/${m[1]}.dsv`;
    return name;
  }

  /** WonderSwan games made to be held upright say so in the cartridge footer
   *  (flags byte, 4th from the end, bit 0). Turn the picture (and, through
   *  the core, the controls) to match, unless the player chose a rotation. */
  function orientWonderSwan(gm) {
    let vertical = false;
    try {
      const rom = gm.FS.readFile(emu.fileName.startsWith("/") ? emu.fileName : "/" + emu.fileName);
      vertical = (rom[rom.length - 4] & 1) === 1;
    } catch (e) { console.warn("[wswan] couldn't read the cartridge flags", e); }
    if (!(sysPrefs.coreOptions || {}).wswan_rotate_display) gm.setVariable("wswan_rotate_display", vertical ? "portrait" : "landscape");
    portrait = vertical;
  }

  /** DS: the border's hinge sits between the two screens, so while it shows
   *  DeSmuME leaves that much room (S.gap lines) between them; without it the
   *  screens touch again. A gap the player set themselves is left alone. */
  let dsGap = null;
  function syncScreenGap(S) {
    if (cfg?.system?.id !== "nds" || (sysPrefs.coreOptions || {}).desmume_screens_gap !== undefined) return;
    const want = String(S?.gap || 0);
    if (want === dsGap) return;
    dsGap = want;
    emu.gameManager.setVariable("desmume_screens_gap", want);
  }

  /** Handheld with its console shell: fit the shell's framing to the window
   *  and put the game exactly in the shell's screen hole. */
  /** The shell picture this server has: its src, else its alt; null when neither. */
  function shellSrc(S) {
    if (!S) return null;
    return [S.src, S.alt].find((u) => u && !shellMissing.includes(u)) || null;
  }

  function layoutShell(S) {
    // game rows on screen: a game turned upright (WonderSwan) shows its width as rows
    // (DS: two 192-line screens and the gap we just asked for, which the core shows a frame later)
    const R = S.view, gh = S.gap != null ? 384 + S.gap : emu.gameManager.getVideoDimensions(portrait ? "width" : "height") || S.screen.h;
    let k = Math.min(vw / R.w, vh / R.h);
    // whole-number scale when that costs little (crisp, even grid); else keep the fit
    const fit = (S.screen.h * k) / gh, n = Math.floor(fit);
    if (!S.fill && n >= 2 && (S.integer || n / fit > 0.9)) k = (n * gh) / S.screen.h;
    const x0 = vw / 2 - (R.x + R.w / 2) * k, y0 = vh / 2 - (R.y + R.h / 2) * k;
    const r = (v) => Math.round(v);
    box = { w: r(S.screen.w * k), h: r(S.screen.h * k), x: r(x0 + S.screen.x * k), y: r(y0 + S.screen.y * k) };
    shell = { src: shellSrc(S), x: r(x0), y: r(y0), w: r(S.w * k), h: r(S.h * k), lcd: S.lcd[curVideo.shader] || S.lcd["*"],
      hole: { x: r(x0 + S.hole.x * k), y: r(y0 + S.hole.y * k), w: r(S.hole.w * k), h: r(S.hole.h * k) } };
  }

  // ------------------------------------------------------------ menu trigger
  let comboHeld = false;
  let opening = false;
  function pollCombo() {
    const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
    if (pads.length !== padCount) padCount = pads.length;
    const want = prefs?.input.menuCombo || ["guide", "select+start"];
    let hit = false;
    for (const p of pads) {
      const b = (i) => p.buttons[i]?.pressed;
      if (want.includes("guide") && b(16)) hit = true;
      if (want.includes("select+start") && b(8) && b(9)) hit = true;
      if (want.includes("l3+r3") && b(10) && b(11)) hit = true;
    }
    if (hit && !comboHeld) toggleMenu();
    comboHeld = hit;
    if (lastInput !== "pad" && pads.some((p) => p.buttons.some((b) => b.pressed) || p.axes.some((a) => Math.abs(a) > 0.6))) lastInput = "pad";

    // full controller guide: hold B (the east button) for a second to go back
    const east = pads.some((p) => p.buttons[1]?.pressed);
    if (guideRelease && !east) guideRelease = false;
    if (menu && panel === "guide") {
      guideHold = east ? Math.min(1, guideHold + 16 / 900) : 0;
      if (guideHold >= 1) { guideHold = 0; guideRelease = true; goBack(); }
    } else if (guideHold) guideHold = 0;

    // fast-forward and rewind hotkeys (only while playing)
    const live = started && !menu;
    const ffHit = live && hotkeyHeld(prefs?.input.ffKey, pads);
    if (prefs?.input.ffMode === "hold") {
      if (ffHit !== ffHeld) setFF(ffHit, true);
    } else if (ffHit && !ffHeld) {
      setFF(!ff);
    }
    ffHeld = ffHit;
    const rwHit = live && hotkeyHeld(prefs?.input.rwKey, pads);
    if (rwHit !== rwPadHeld) { rwPadHeld = rwHit; setRewind(rwHit || rwKeyHeld); }
  }
  let ffHeld = false;
  let rwPadHeld = false, rwKeyHeld = false, spaceHeld = false;

  function onKey(e) {
    // game keys pressed while playing (or testing in the guide): show the keyboard
    if ((!menu || panel === "guide") && GAME_KEYS.has(KEYNAMES[e.key] || e.key.toLowerCase())) lastInput = "keyboard";
    if (e.key === "F2") { e.preventDefault(); toggleStats(); return; }
    if (e.key === "F3" && hasShell) { e.preventDefault(); toggleBorder(); return; }
    // RetroArch's keys: Space fast forward (toggle or hold, as set), Backspace rewind (hold)
    if (!menu && started && (e.key === " " || e.key === "Backspace") && !e.target?.closest?.("input, textarea, select")) {
      e.preventDefault();
      if (e.repeat) return;
      if (e.key === " ") {
        spaceHeld = true;
        if (syncMode || watchMode) return;
        if (prefs.input.ffMode === "hold") setFF(true, true); else toggleFF();
      } else { rwKeyHeld = true; setRewind(true); }
      return;
    }
    if (e.key === "Escape" || e.key === "F1") {
      e.preventDefault();
      e.stopPropagation();
      if (menu && panel !== "main") goBack();
      else toggleMenu();
    }
  }
  function onKeyUp(e) {
    if (e.key === " " && spaceHeld) { spaceHeld = false; if (prefs.input.ffMode === "hold" && ff) setFF(false, true); }
    if (e.key === "Backspace" && rwKeyHeld) { rwKeyHeld = false; setRewind(rwPadHeld); }
  }
  /** One step back: the full controller guide returns to Controls, everything else to the main menu. */
  function goBack() {
    panel = panel === "guide" ? "controls" : "main";
    setTimeout(() => focusFirst(document.querySelector(".menu")), 30);
  }

  function pauseEmu(on) {
    // a shared game keeps running while one player is in the menu, and a
    // spectator stays live; a solo player being watched can pause (viewers wait)
    if (!emu || (syncConn && !syncConn.solo) || watchConn) return;
    if (typeof emu.pause === "function") on ? emu.pause(true) : emu.play(true);
    else emu.gameManager.toggleMainLoop(on ? 0 : 1);
  }

  function toggleMenu() { menu ? closeMenu() : openMenu(); }

  let menuShot = null;
  async function openMenu() {
    if (!started || menu || opening) return;
    opening = true;
    // RetroArch can only take a screenshot while running: grab one, then pause
    menuShot = null;
    try {
      menuShot = await Promise.race([emu.gameManager.screenshot(), new Promise((r) => setTimeout(() => r(null), 400))]);
    } catch {}
    opening = false;
    pauseEmu(true);
    flushPlaytime();
    panel = "main";
    menu = true;
    refreshStates();
    setTimeout(() => focusFirst(document.querySelector(".menu")), 30);
  }

  function closeMenu() {
    menu = false;
    panel = "main";
    // wait for the confirm button to be released before the game sees input again
    setTimeout(() => { pauseEmu(false); playedSince = performance.now(); }, 120);
    document.querySelector("#game")?.focus?.();
  }

  // ------------------------------------------------------------ playtime + saves
  function tickPlaytime() {
    if (watchMode) return;
    if (!started || menu || document.visibilityState !== "visible") { playedSince = performance.now(); return; }
    const now = performance.now();
    pendingSeconds += (now - playedSince) / 1000;
    playedSince = now;
    if (pendingSeconds >= 60) flushPlaytime();
  }

  function flushPlaytime() {
    const secs = Math.floor(pendingSeconds);
    if (secs < 1) return;
    pendingSeconds -= secs;
    const body = JSON.stringify({ seconds: secs });
    if (!navigator.sendBeacon?.(`/api/games/${gameId}/playtime`, new Blob([body], { type: "application/json" }))) {
      api.post(`/api/games/${gameId}/playtime`, { seconds: secs }).catch(() => {});
    }
  }

  async function syncSave() {
    // a guest's copy runs the host's game: never write that over the guest's own save
    if ((syncMode && !isLobbyHost) || watchMode || dropLocalSave || relayMode) return;
    if (!started || !emu?.gameManager) return;
    try {
      const data = cfg.psp_disc_id ? packSaves(emu.gameManager.FS, cfg.psp_disc_id) : emu.gameManager.getSaveFile(true);
      if (!data || !data.length) return;
      const h = fnv(data);
      if (h === lastSaveHash) return;
      const r = await api.put(`/api/games/${gameId}/save`, data, { headers: {
        "X-Save-Name": encodeURIComponent(saveName || "save.srm"), "X-Save-Base": saveBase,
        "Content-Type": "application/octet-stream", ...deviceHeaders() } });
      lastSaveHash = h;
      if (r?.sha1) saveBase = r.sha1;
      if (r?.ignored === "blank") console.warn("server kept the existing save over a blank one");
      if (r?.conflict) {
        newerSave = null;
        flash(`This save was also changed on ${r.conflict.device}. Both copies are kept: pick one under Save history on the game's page.`, 7000);
      }
    } catch (e) { console.warn("save sync failed", e); }
  }

  // Another device saved this game since this one loaded it (a phone left
  // open, a second tab): say so, and offer to load that save instead.
  async function checkNewerSave(boot = false) {
    if (watchMode || (syncMode && !isLobbyHost) || relayMode) return;
    try {
      const h = await api.get(`/api/games/${gameId}/save/head`, { headers: deviceHeaders() });
      if (boot && h.active_elsewhere) flash(`You're also playing this on ${h.active_elsewhere}. If both save, both copies are kept.`, 6000);
      if (!boot && h.sha1 && h.sha1 !== saveBase) newerSave = { device: h.device || "another device", updated_at: h.updated_at };
    } catch {}
  }

  function loadNewerSave() {
    // reload without uploading this session's save first: the server's copy is the one wanted
    exiting = dropLocalSave = true;
    location.reload();
  }

  /** The core's screenshot is the picture before the frontend turns it, so a
   *  vertical arcade game comes out lying on its side. When the picture's shape
   *  doesn't match the game's on-screen shape, turn it the way RetroArch does
   *  (90° anticlockwise, the usual rotation for vertical boards). */
  async function upright(shot) {
    if (!shot) return shot;
    try {
      const gm = emu.gameManager;
      const ar = gm.getVideoDimensions("aspect");
      const img = await createImageBitmap(new Blob([shot], { type: "image/png" }));
      if (!ar || (ar < 1) === (img.width / img.height < 1)) { img.close?.(); return shot; }
      const c = document.createElement("canvas");
      c.width = img.height; c.height = img.width;
      const g = c.getContext("2d");
      g.translate(0, c.height);
      g.rotate(-Math.PI / 2);
      g.drawImage(img, 0, 0);
      img.close?.();
      const blob = await new Promise((r) => c.toBlob(r, "image/png"));
      return blob ? new Uint8Array(await blob.arrayBuffer()) : shot;
    } catch { return shot; }
  }

  // ------------------------------------------------------------ states
  async function refreshStates() {
    try { states = await api.get(`/api/games/${gameId}/states`); } catch {}
  }
  const slotInfo = (n) => states.find((s) => s.slot === n);

  async function saveState(slot, quiet = false) {
    if (!emu.gameManager.supportsStates()) { flash("This core doesn't support save states"); return false; }
    busy = "Saving…";
    try {
      const state = emu.gameManager.getState();
      await api.put(`/api/games/${gameId}/states/${slot}`, new Uint8Array(state), { headers: { "Content-Type": "application/octet-stream" } });
      try {
        const shot = menu ? menuShot : await Promise.race([emu.gameManager.screenshot(), new Promise((r) => setTimeout(() => r(null), 800))]);
        if (shot) await api.put(`/api/games/${gameId}/states/${slot}/shot`, await upright(shot), { headers: { "Content-Type": "image/png" } });
      } catch {}
      await refreshStates();
      if (!quiet) flash(slot ? `Saved to slot ${slot}` : "Saved");
      return true;
    } catch (e) {
      flash("Save failed: " + e.message);
      return false;
    } finally { busy = ""; }
  }

  /** A state made by a different core (the system's emulator changed since):
   *  its contents mean nothing to the current one. */
  const oldCore = (st) => !!st?.core && st.core !== cfg.core;

  async function loadState(slot, silent = false) {
    if (oldCore(slotInfo(slot) || cfg.states?.find((s) => s.slot === slot))) {
      flash("This save state is from an earlier emulator for this system and can't be loaded. In-game saves carry over.");
      return;
    }
    busy = "Loading…";
    try {
      const r = await api.get(`/api/games/${gameId}/states/${slot}`, { raw: true });
      emu.gameManager.loadState(new Uint8Array(await r.arrayBuffer()));
      if (syncConn?.solo) setTimeout(() => syncConn?.resyncSpectators(), 400);
      if (!silent) flash(slot ? `Loaded slot ${slot}` : "Resumed");
      if (menu) closeMenu();
    } catch (e) {
      flash("Load failed: " + e.message);
    } finally { busy = ""; }
  }

  // ------------------------------------------------------------ controller guide
  /** The first time someone plays a system, show its controller guide for a few seconds. */
  function maybeFirstGuide() {
    const sid = cfg.system.id;
    if (bootTest || watchMode || showTouch || prefs.ui.seenGuides?.[sid]) return;
    prefs.ui.seenGuides = { ...(prefs.ui.seenGuides || {}), [sid]: 1 };
    api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {});
    setTimeout(() => {
      firstGuide = true;
      setTimeout(() => (firstGuide = false), 9000);
    }, 1500);
  }
  const comboText = () => {
    const st = STYLES[padStyle] || STYLES.xbox;
    const c = prefs?.input.menuCombo || ["guide", "select+start"];
    if (padCount === 0) return "Esc";
    return [c.includes("guide") && st.home, c.includes("select+start") && `${st.select} + ${st.start}`, c.includes("l3+r3") && `${st.l3} + ${st.r3}`].filter(Boolean).join(" or ");
  };

  // ------------------------------------------------------------ relay (Pass the controller)
  const fmtClock = (sec) => `${Math.floor(sec / 60)}:${String(Math.max(0, Math.floor(sec % 60))).padStart(2, "0")}`;

  async function loadRelayState() {
    try {
      const r = await api.get(`/api/relays/${relayId}/turns/${relay.turn}/resume/state`, { raw: true });
      emu.gameManager.loadState(new Uint8Array(await r.arrayBuffer()));
      if (syncConn?.solo) setTimeout(() => syncConn?.resyncSpectators(), 400);
    } catch (e) {
      flash("Couldn't load the relay's progress: " + e.message, 6000);
    }
  }

  function relayTick() {
    if (relayPassing || !relayStartAt) return;
    if (relayManual) { relayLeft = Math.round((performance.now() - relayStartAt) / 1000); return; }   // time played so far
    if (!relayEndAt) return;
    relayLeft = Math.max(0, Math.round((relayEndAt - performance.now()) / 1000));
    if (relayLeft <= 60 && !relayWarned) {
      relayWarned = true;
      flash(relay.next ? `1 minute left, then ${relay.next} takes over` : "1 minute left in your turn", 5000);
    }
    if (relayLeft <= 0) relayPass("time");
  }

  /** Upload where the game is now: the state, the in-game save and a screenshot. */
  async function relayCheckpoint(shotIn = null) {
    if (!relayMode || !started || !emu?.gameManager?.supportsStates()) return;
    const gm = emu.gameManager;
    const base = `/api/relays/${relayId}/turns/${relay.turn}`;
    const bin = { "Content-Type": "application/octet-stream" };
    await api.put(`${base}/state`, new Uint8Array(gm.getState()), { headers: bin });
    try {
      const data = cfg.psp_disc_id ? packSaves(gm.FS, cfg.psp_disc_id) : gm.getSaveFile(true);
      if (data?.length) await api.put(`${base}/save`, data, { headers: { ...bin, "X-Save-Name": encodeURIComponent(saveName || "save.srm") } });
    } catch {}
    try {
      // (the core can only take a screenshot while running: the menu keeps the one it took on opening)
      const shot = shotIn || (menu && menuShot ? menuShot : await Promise.race([gm.screenshot(), new Promise((r) => setTimeout(() => r(null), 800))]));
      if (shot) await api.put(`${base}/shot`, await upright(shot), { headers: { "Content-Type": "image/png" } });
    } catch {}
  }

  /** End the turn: save where the game is and hand it to the next player. */
  async function relayPass(reason = "pass") {
    if (relayPassing) return;
    relayPassing = exiting = true;
    let shot = menu ? menuShot : null;
    if (!shot) try { shot = await Promise.race([emu.gameManager.screenshot(), new Promise((r) => setTimeout(() => r(null), 800))]); } catch {}
    if (menu) { menu = false; panel = "main"; }
    pauseEmu(true);
    busy = reason === "time" ? "Time's up! Passing the controller…" : "Passing the controller…";
    let msg = "Turn over.";
    try {
      await relayCheckpoint(shot);
      const r = await api.post(`/api/relays/${relayId}/turns/${relay.turn}/pass`, { reason });
      msg = r.grab ? "The controller is up for grabs. Thanks for playing!" : r.next ? `Passed the controller to ${r.next}` : "Turn saved. You're up again when your turn comes round.";
    } catch (e) {
      msg = e.status === 409 ? "Your turn had already ended; it was passed on with your last checkpoint." : "Couldn't pass the turn: " + e.message;
    }
    flushPlaytime();
    syncConn?.end();
    try { watchSig?.close(); } catch {}
    post("rcade:relay-done", { relay: relayId, msg });
    post("rcade:exit");
    if (window.parent === window) location.href = `/relay/${relayId}`;
  }

  // ------------------------------------------------------------ settings
  function saveSysPrefs() {
    prefs.systems[cfg.system.id] = $state.snapshot(sysPrefs);
    api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {});
  }
  /** Console border on/off, from the menu or F3 (saved for the system). */
  function toggleBorder() {
    setVideo("border", !curVideo.border);
    flash(curVideo.border ? "Console border on" : "Console border off · F3 to bring it back");
  }
  function setVideo(key, val) {
    // watching: a shader picked here is for this session only, not your own games
    if (watchMode && key === "shader") { watchShader = val; emu.enableShader(val); layout(); return; }
    if (key === "border" && touchDevice) key = "borderTouch";
    sysPrefs[key] = val;
    saveSysPrefs();
    if (key === "shader") emu.enableShader(val);
    layout();
  }
  function setCoreOpt(key, val) {
    coreVals[key] = val;
    emu.gameManager.setVariable(key, val);
    sysPrefs.coreOptions = { ...(sysPrefs.coreOptions || {}), [key]: val };
    saveSysPrefs();
  }
  function cycle(o, dir = 1) {
    const i = o.values.indexOf(coreVals[o.key]);
    setCoreOpt(o.key, o.values[(i + dir + o.values.length) % o.values.length]);
  }
  let volSaveT;
  function setVolume(v) {
    prefs.audio.volume = v;
    emu.setVolume(v);
    clearTimeout(volSaveT);   // a slider drag sends many changes: save once it settles
    volSaveT = setTimeout(() => api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {}), 500);
  }
  // The on-screen volume bar: appears when the mouse moves, fades after a few
  // quiet seconds (stays while the pointer is on it).
  let volShown = $state(false), volHover = false, volTimer, preMute = 0.6;
  function pokeVol() {
    // the watch page's CRT covers this player's own bar: it shows its own copy
    if (watchMode) post("rcade:hud", { volume: prefs?.audio?.volume ?? 1 });
    volShown = true;
    clearTimeout(volTimer);
    volTimer = setTimeout(() => { if (!volHover) volShown = false; }, 2500);
  }
  function toggleMute() {
    if (prefs.audio.volume > 0) { preMute = prefs.audio.volume; setVolume(0); }
    else setVolume(preMute || 0.6);
  }
  function ffRatio() {
    const v = prefs.input.ffSpeed || "3";
    return v === "unlimited" ? 8 : parseFloat(v) || 3;
  }
  function setFF(on, quiet = false) {
    ff = on;
    if (syncConn?.solo) syncConn.setSpeed(on ? ffRatio() : 1);   // step mode: our own clock runs faster
    else emu.gameManager.toggleFastForward(on ? 1 : 0);
    if (!quiet) flash(on ? "⏩ Fast forward on" : "Fast forward off");
  }
  function toggleFF() { if (!syncMode && !watchMode) setFF(!ff); }
  /** Rewind can run here at all: a light system, playing alone (a sync game or a
   *  spectator's copy would fall out of step). */
  function rewindAllowed() {
    return REWIND_SYSTEMS.has(cfg?.system?.id) && !syncMode && !watchMode;
  }
  function setRewind(on) {
    if (on === rewinding) return;
    if (on && !rewindOn) {
      if ((prefs.input.rwKey || "none") !== "none" && rewindAllowed()) flash("Rewind starts working the next time you start a game");
      else if (!rewindAllowed()) flash(`Rewind isn't available for ${cfg.system.short}${syncMode ? " in multiplayer" : ""}`);
      return;
    }
    if (on && syncConn) { flash("Rewind is paused while someone is watching"); return; }
    rewinding = on;
    try { emu.gameManager.functions.toggleRewind(on ? 1 : 0); } catch (e) { console.warn("[rewind]", e); }
  }
  function applyRewindSpeed() {
    if (!rewindOn) return;
    try { emu.gameManager.setRewindGranularity(parseInt(prefs.input.rwSpeed || "2", 10)); } catch {}
  }
  /** A single button picked as a hotkey that this system's player 1 also uses. */
  function hotkeyClash(id) {
    if (!id || id.includes("+")) return "";
    const map = playerMapping(prefs.input, sysPrefs.controls, 0);
    const hit = buttonsFor(cfg.system.id).find((b) => labelsOf(map[b.i]).some((l) => labelButton(l) === id));
    return hit ? hit.name : "";
  }
  function armReset() {
    if (resetArmed) { clearTimeout(resetArmT); resetArmed = false; reset(); return; }
    resetArmed = true;
    clearTimeout(resetArmT);
    resetArmT = setTimeout(() => (resetArmed = false), 3000);
  }
  function applyFFSpeed() {
    const v = prefs.input.ffSpeed || "3";
    try { emu.gameManager.setFastForwardRatio(v === "unlimited" ? 0 : parseFloat(v)); } catch {}
  }
  function setInputPref(key, val) {
    prefs.input[key] = val;
    if (key === "ffSpeed") { applyFFSpeed(); if (ff && syncConn?.solo) syncConn.setSpeed(ffRatio()); }
    if (key === "rwSpeed") applyRewindSpeed();
    if (key === "rwKey" && val !== "none" && !rewindOn && rewindAllowed()) flash("Rewind starts working the next time you start a game");
    api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {});
  }

  // per-system controller remap, applied live
  function remap(i, label) {
    sysPrefs.controls ||= {};
    (sysPrefs.controls[remapPlayer] ||= {})[i] = label;
    saveSysPrefs();
    applyControls();
  }
  function resetRemap() {
    if (sysPrefs.controls) delete sysPrefs.controls[remapPlayer];
    saveSysPrefs();
    applyControls();
  }
  function applyControls() {
    const built = buildControls(prefs.input, sysPrefs.controls);
    for (const p of Object.keys(built)) emu.controls[p] = built[p];
    try { emu.checkGamepadInputs?.(); } catch {}
  }
  function setDisc(i) {
    emu.gameManager.setCurrentDisk(i);
    discs.current = i;
    flash(`Disc ${i + 1} inserted`);
  }
  function reset() {
    emu.gameManager.restart();
    if (syncConn?.solo) setTimeout(() => syncConn?.resyncSpectators(), 400);
    closeMenu();
  }

  let flashMsg = $state("");
  let flashT;
  function flash(m, ms = 2200) { flashMsg = m; clearTimeout(flashT); flashT = setTimeout(() => (flashMsg = ""), ms); }

  async function exitGame() {
    if (exiting) return;
    exiting = true;
    busy = "Saving your game…";
    try {
      if (relayMode) await relayCheckpoint(menu ? menuShot : null).catch(() => {});
      else if (prefs.play.autoSaveOnExit && started && !syncMode && !watchMode && emu.gameManager.supportsStates()) await saveState(0, true);
      await syncSave();
      flushPlaytime();
    } catch {}
    hostConn?.end();
    syncConn?.end();
    watchConn?.end();
    try { watchSig?.close(); } catch {}
    if (relayMode) post("rcade:relay-done", { relay: relayId, msg: relayManual ? "It's still your turn. Come back from the relay page, or hand off the controller from the game menu."
      : relayLeft > 0 ? `Your turn is still running: ${fmtClock(relayLeft)} left. Come back from the relay page.` : "" });
    post("rcade:exit");
    if (window.parent === window) location.href = relayMode ? `/relay/${relayId}` : "/";
  }

  let highlights = $derived(coreOpts.filter((o) => HIGHLIGHTS[o.key]));
  let others = $derived(coreOpts.filter((o) => !HIGHLIGHTS[o.key]));
  let hasShell = $derived(!!shellSrc(SHELLS[cfg?.system?.id]) && !watchMode);
  // phones and tablets: no console border unless asked for there (too cramped), the LCD shader stays.
  // Their choice is kept apart (borderTouch), since prefs follow the account to the PC too.
  let curVideo = $derived(prefs ? { ...resolveVideo(prefs.video, cfg?.system?.id, sysPrefs, ["shader", "aspect", "smooth", "integer", "border"]),
    ...(touchDevice ? { border: !!sysPrefs.borderTouch } : {}), ...(watchMode ? { shader: watchShader } : {}) } : {});
</script>

<svelte:window onpointermove={pokeVol} onpointerdown={pokeVol} />

<div class="stage" class:shelled={!!shell}>
  {#if shell}
    <div class="lcd" aria-hidden="true" style:left={`${shell.hole.x}px`} style:top={`${shell.hole.y}px`}
      style:width={`${shell.hole.w}px`} style:height={`${shell.hole.h}px`} style:background={shell.lcd}></div>
  {/if}
  <div class="box" class:placed={shell || box.x != null} style:width={`${box.w || vw}px`} style:height={`${box.h || vh}px`}
    style:left={box.x != null ? `${box.x}px` : null} style:top={box.y != null ? `${box.y}px` : null}>
    <div id="game"></div>
  </div>
  {#if shell}
    <img class="shell" src={shell.src} alt="" aria-hidden="true" style:left={`${shell.x}px`} style:top={`${shell.y}px`}
      style:width={`${shell.w}px`} style:height={`${shell.h}px`}
      onerror={() => { shellMissing.push(shell.src); layout(); }} />
  {/if}

  {#if !started && !error}
    <div class="loading" style:--bg={cfg?.game.snap ? `url(${media(cfg.game.snap)})` : "none"}>
      <div class="ld">
        {#if cfg?.game.cover}<img src={media(cfg.game.cover)} alt="" />{/if}
        <div class="t">{cfg?.game.title || ""}</div>
        <div class="muted">{cfg?.system.name || ""}</div>
        <div class="ready">{status}</div>
        <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(load.pct)} aria-label="Loading">
          <div class="fill" class:indeterminate={load.pct === 0} style:width={load.pct ? `${load.pct}%` : null}></div>
        </div>
        <div class="muted small step">{load.step || " "}</div>
      </div>
    </div>
  {/if}

  {#if error}
    <div class="loading err">
      <div class="ld">
        <div class="t">Couldn't start the game</div>
        <div class="muted">{error}</div>
        <button class="btn primary" data-autofocus onclick={() => post("rcade:exit")}>Back to library</button>
      </div>
    </div>
  {/if}

  {#if showTouch && !menu}
    <TouchPad systemId={touchLayoutId} fighting={isFighting(cfg?.game)} variant={!!sysPrefs.touchAlt} portrait={touchPortrait} top={touchPortrait ? (box.y || 0) + box.h : 0} send={touchSend} onmenu={openMenu}
      onreset={TOUCH_LAYOUTS[touchLayoutId]?.reset && !syncMode ? touchReset : null} />
  {/if}

  {#if menu && panel === "guide"}
    <div class="guide-full" role="dialog" aria-label="Controller guide">
      <header>
        <div>
          <div class="sys display">{cfg.system.short}</div>
          <div class="title">Controller guide</div>
        </div>
        <button class="btn" onclick={goBack}><Icon name="back" /> Controls</button>
      </header>
      <ControllerGuide systemName={cfg.system.short} systemId={cfg.system.id} input={prefs.input} sysControls={sysPrefs.controls} style={guideStyle} />
      <div class="hold muted">
        {#if padCount > 0}
          <span class="ring" style:--p={guideHold}><PadButton btn="east" style={padStyle} /></span> Hold to go back to Controls
        {:else}Esc to go back to Controls{/if}
      </div>
    </div>
  {:else if menu}
    <div class="menu-wrap" role="presentation">
      <div class="menu" data-nav-scope role="dialog" aria-label="Game menu">
        <header>
          {#if cfg.game.cover}<img src={media(cfg.game.cover)} alt="" />{/if}
          <div>
            <div class="sys display">{cfg.system.short}</div>
            <div class="title">{cfg.game.title}</div>
          </div>
        </header>

        {#if panel === "main"}
          <div class="items">
            {#if newerSave}
              <div class="newer"><Icon name="info" /> Saved on {newerSave.device} {fmtAgo(newerSave.updated_at)}, after you started here.</div>
              <button onclick={loadNewerSave}><Icon name="restart" /> Load the save from {newerSave.device}</button>
              <button onclick={() => (newerSave = null)}><Icon name="play" /> Keep playing here <span class="v">both copies kept</span></button>
            {/if}
            <button data-autofocus onclick={closeMenu}><Icon name="play" /> Resume</button>
            {#if relayMode}
              <button onclick={() => relayPass("pass")}><Icon name="users" /> {relayManual ? "Hand off the controller" : "Pass the controller"}
                <span class="v">{relay?.next_rule === "grab" ? "to whoever wants it" : relay?.next ? `to ${relay.next}` : "end my turn"}{relayLeft !== null && !relayManual ? ` · ${fmtClock(relayLeft)} left` : ""}</span></button>
            {/if}
            <div class="sep"></div>
            {#if !syncMode && !watchMode && !relayMode}
              <button onclick={() => (panel = "save")}><Icon name="save" /> Save state</button>
              <button onclick={() => (panel = "load")} disabled={!states.length}><Icon name="folder" /> Load state</button>
            {/if}
            {#if discs.count > 1 && !watchMode}<button onclick={() => (panel = "disc")}><Icon name="disc" /> Swap disc <span class="v">Disc {discs.current + 1} of {discs.count}</span></button>{/if}
            <div class="sep"></div>
            <label class="vol"><Icon name="volume" /> <span>Volume</span>
              <input type="range" min="0" max="1" step="0.05" value={prefs.audio.volume} oninput={(e) => setVolume(Number(e.currentTarget.value))} aria-label="Volume" />
              <span class="v">{Math.round(prefs.audio.volume * 100)}%</span></label>
            <button onclick={() => (panel = "display")}><Icon name="monitor" /> Display <span class="v">shaders, border, fullscreen</span></button>
            {#if !watchMode}<button onclick={() => { firstGuide = false; panel = "controls"; }}><Icon name="pad" /> Controls <span class="v">buttons, fast forward{rewindAllowed() ? ", rewind" : ""}</span></button>{/if}
            {#if coreOpts.length && !watchMode}<button onclick={() => (panel = "core")}><Icon name="settings" /> Core options</button>{/if}
            <div class="sep"></div>
            {#if !syncMode && !watchMode && !relayMode}<button class:armed={resetArmed} onclick={armReset}><Icon name="restart" /> {resetArmed ? "Press again to reset" : "Reset game"} {#if resetArmed}<span class="v">unsaved progress is lost</span>{/if}</button>{/if}
            <button class="exit" onclick={exitGame}><Icon name="exit" /> {watchMode ? "Stop watching" : relayMode ? (relayManual ? "Leave for now (still your turn)" : "Leave for now (the clock keeps running)") : inLobby && isLobbyHost ? "End game for everyone" : inLobby ? "Leave game" : "Exit game"}</button>
          </div>
          {#if inLobby || relayMode || (!watchMode && spectators.length)}<QuickChat onsend={() => flash("Sent")} />{/if}
        {:else if panel === "save" || panel === "load"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> {panel === "save" ? "Save state" : "Load state"}</button>
            <div class="slots">
              {#each [0, 1, 2, 3, 4, 5, 6, 7, 8, 9] as n}
                {@const s = slotInfo(n)}
                {#if panel === "save" ? n > 0 : !!s}
                  <button class="slot" data-autofocus={n === (panel === "save" ? 1 : states[0]?.slot) ? true : undefined}
                    onclick={() => (panel === "save" ? saveState(n) : loadState(n))}>
                    <div class="shot">
                      {#if s}<img src={`/api/games/${gameId}/states/${n}/shot?t=${s.created_at}`} alt="" onerror={(e) => (e.currentTarget.style.opacity = 0)} />{/if}
                    </div>
                    <div class="sl"><b>{n ? `Slot ${n}` : "Auto save"}</b> <span class="muted">{s ? (oldCore(s) ? "Earlier emulator: can't load" : fmtAgo(s.created_at)) : "Empty"}</span></div>
                  </button>
                {/if}
              {/each}
            </div>
          </div>
        {:else if panel === "display"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Display</button>
            <p class="muted small">Shader, aspect, border and scaling are saved for every {cfg.system.short} game.</p>
            <div class="opts">
              <label class="o"><span>Shader</span>
                <select class="input" value={curVideo.shader} onchange={(e) => setVideo("shader", e.currentTarget.value)}>
                  {#each SHADERS.filter((s) => (!s.gb || isGB) && (!s.systems || s.systems.includes(cfg.system.id))) as s}<option value={s.id}>{s.name}</option>{/each}
                </select></label>
              <label class="o"><span>Aspect ratio</span>
                <select class="input" value={curVideo.aspect} onchange={(e) => setVideo("aspect", e.currentTarget.value)}>
                  {#each ASPECTS as a}<option value={a.id}>{a.name}</option>{/each}
                </select></label>
              {#if SHELLS[cfg.system.id]}
                <label class="o"><span>Console border <span class="key">F3</span></span>
                  <select class="input" value={curVideo.border ? "1" : ""} onchange={(e) => setVideo("border", !!e.currentTarget.value)}>
                    <option value="1">On</option><option value="">Off</option>
                  </select></label>
              {/if}
              <label class="o"><span>Integer scaling</span>
                <select class="input" value={curVideo.integer ? "1" : ""} onchange={(e) => setVideo("integer", !!e.currentTarget.value)}>
                  <option value="">Off</option><option value="1">On</option>
                </select></label>
              <button class="o" onclick={() => post("rcade:fullscreen")}><span>Fullscreen</span><span class="v">Toggle</span></button>
              <button class="o" onclick={toggleStats}><span>Performance stats <span class="key">F2</span></span><span class="v">{stats ? "On" : "Off"}</span></button>
            </div>
          </div>
        {:else if panel === "core"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Core options</button>
            <p class="muted small">{cfg.core} · saved for every {cfg.system.short} game. Some options apply after Reset.</p>
            <div class="opts scroll">
              {#each highlights as o (o.key)}
                <button class="o hl" onclick={() => cycle(o)}><span>{optionLabel(o.key)}</span><span class="v">{coreVals[o.key]}</span></button>
              {/each}
              {#if highlights.length && others.length}<div class="div">All options</div>{/if}
              {#each others as o (o.key)}
                <button class="o" onclick={() => cycle(o)}><span>{optionLabel(o.key)}</span><span class="v">{coreVals[o.key]}</span></button>
              {/each}
            </div>
          </div>
        {:else if panel === "controls"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Controls for {cfg.system.name}</button>
            <div class="row">
              {#each [0, 1, 2, 3] as p}
                <button class="btn small" class:primary={remapPlayer === p} onclick={() => (remapPlayer = p)}>P{p + 1}</button>
              {/each}
              <span class="grow"></span>
              <button class="btn small" onclick={() => (panel = "guide")}><Icon name="pad" /> Test buttons</button>
              <button class="btn small" onclick={resetRemap}>Reset</button>
            </div>
            <div class="scroll">
              <p class="muted small">Select a button, then press the {STYLES[padStyle].name} button you want for it; + adds a second one. Saved for every {cfg.system.short} game.</p>
              {#if touchDevice}
                <div class="row touch-opts">
                  <button class="btn small" class:primary={prefs.input.touchPad !== "off"} onclick={() => { prefs.input.touchPad = prefs.input.touchPad === "off" ? "auto" : "off"; api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {}); }}>
                    On-screen controls: {prefs.input.touchPad === "off" ? "Off" : "On"}</button>
                  {#if TOUCH_LAYOUTS[cfg.system.id]?.alt}
                    <button class="btn small" onclick={() => { sysPrefs.touchAlt = !sysPrefs.touchAlt; saveSysPrefs(); }}>
                      {sysPrefs.touchAlt ? TOUCH_LAYOUTS[cfg.system.id].alt.name : "3-button pad"}</button>
                  {/if}
                </div>
              {/if}
              <RemapGrid compact buttons={buttonsFor(cfg.system.id)} mapping={playerMapping(prefs.input, sysPrefs.controls, remapPlayer)}
                style={padStyle} onassign={remap} />

              {#if !syncMode}
                <div class="div">Fast forward · every system</div>
                <div class="opts">
                  {#if touchDevice || prefs.input.ffKey === "none"}
                    <button class="o hl" onclick={toggleFF}><span>Fast forward now</span><span class="v">{ff ? "On" : "Off"}</span></button>
                  {/if}
                  <label class="o"><span>Button</span>
                    <select class="input" value={prefs.input.ffKey} onchange={(e) => setInputPref("ffKey", e.currentTarget.value)}>
                      {#each HOTKEYS as k}<option value={k}>{ffKeyName(k, padStyle)}</option>{/each}
                    </select></label>
                  <label class="o"><span>Button mode</span>
                    <select class="input" value={prefs.input.ffMode} onchange={(e) => setInputPref("ffMode", e.currentTarget.value)}>
                      <option value="toggle">Press to toggle</option>
                      <option value="hold">Hold to speed up</option>
                    </select></label>
                  <label class="o"><span>Speed</span>
                    <select class="input" value={prefs.input.ffSpeed} onchange={(e) => setInputPref("ffSpeed", e.currentTarget.value)}>
                      {#each FF_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
                    </select></label>
                </div>
                {#if hotkeyClash(prefs.input.ffKey)}<p class="warn small"><Icon name="info" /> {ffKeyName(prefs.input.ffKey, padStyle)} is also {hotkeyClash(prefs.input.ffKey)} in {cfg.system.short} games.</p>{/if}

                <div class="div">Rewind · every system</div>
                {#if rewindAllowed()}
                  <div class="opts">
                    <label class="o"><span>Button <span class="muted">(hold)</span></span>
                      <select class="input" value={prefs.input.rwKey || "none"} onchange={(e) => setInputPref("rwKey", e.currentTarget.value)}>
                        {#each HOTKEYS as k}<option value={k}>{k === "none" ? "Off" : ffKeyName(k, padStyle)}</option>{/each}
                      </select></label>
                    <label class="o"><span>Speed</span>
                      <select class="input" value={prefs.input.rwSpeed || "2"} onchange={(e) => setInputPref("rwSpeed", e.currentTarget.value)} disabled={(prefs.input.rwKey || "none") === "none"}>
                        {#each RW_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
                      </select></label>
                  </div>
                  {#if prefs.input.rwKey && prefs.input.rwKey !== "none" && prefs.input.rwKey === prefs.input.ffKey}<p class="warn small"><Icon name="info" /> Fast forward and rewind are on the same button.</p>
                  {:else if hotkeyClash(prefs.input.rwKey)}<p class="warn small"><Icon name="info" /> {ffKeyName(prefs.input.rwKey, padStyle)} is also {hotkeyClash(prefs.input.rwKey)} in {cfg.system.short} games.</p>{/if}
                  {#if prefs.input.rwKey && prefs.input.rwKey !== "none" && !rewindOn}<p class="muted small">Rewind starts working the next time you start a game.</p>{/if}
                {:else}
                  <p class="muted small">Not available for {cfg.system.short}: its save states are too big to keep a rewind history without slowing the game. The button you pick on an NES, SNES, Genesis or handheld game works here too.</p>
                {/if}
                <p class="muted small">On a keyboard: <span class="key">Space</span> fast forward{rewindOn ? ", hold " : ""}{#if rewindOn}<span class="key">Backspace</span> to rewind{/if}.</p>
              {/if}
            </div>
          </div>
        {:else if panel === "disc"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Swap disc</button>
            <div class="items">
              {#each Array(discs.count) as _, i}
                <button onclick={() => setDisc(i)}><Icon name="disc" /> Disc {i + 1} {#if i === discs.current}<span class="v">Inserted</span>{/if}</button>
              {/each}
            </div>
          </div>
        {/if}
        <div class="hint muted">
          <span><PadButton btn="east" style={padStyle} /> Back</span>
          <span><PadButton btn="south" style={padStyle} /> Select</span>
          <span>←→ Change values</span>
          <span>Esc Close</span>
        </div>
      </div>
      {#if panel === "main" && vw >= 1280 && !watchMode}
        <aside class="guide-side" aria-label="Your controls">
          <div class="gs-h">Your controls for {cfg.system.short}</div>
          <ControllerGuide systemName={cfg.system.short} compact live={false} systemId={cfg.system.id} input={prefs.input} sysControls={sysPrefs.controls} style={guideStyle} />
          <div class="muted small gs-f">Open <b>Controls</b> to change or test your buttons.</div>
        </aside>
      {/if}
    </div>
  {/if}

  {#if firstGuide && started && !menu}
    <div class="guide-first" role="status">
      <div class="gs-h">How to play {cfg.system.name}</div>
      <ControllerGuide systemName={cfg.system.short} compact live={false} systemId={cfg.system.id} input={prefs.input} sysControls={sysPrefs.controls} style={guideStyle} />
      <div class="muted small">See this any time in the menu ({comboText()}) → Controls</div>
    </div>
  {/if}

  <AchievementPopups bind:this={popups} />
  {#if stats}
    <div class="stats">
      <div><b>{stats.fps ?? "–"}</b> fps game · display <b>{stats.hz ?? "?"}</b> Hz</div>
      <div class="muted">{stats.pace}</div>
      {#each stats.guests || [] as g}
        <div>P{g.slot + 1}: ping <b>{g.rtt ?? "?"}</b> ms · sending <b>{g.fps ?? "?"}</b> fps {g.w ? `@ ${g.w}×${g.h}` : ""}{g.limited ? ` · limited by ${g.limited}` : ""}{g.encoder ? ` · ${g.encoder}` : ""}</div>
      {/each}
      {#if stats.sync?.spectators}<div>Watched by <b>{stats.sync.spectators}</b></div>{/if}
      {#if watchConn}<div>Watching {watchName} · {watchConn.stats().buffered} frames buffered · frame {watchConn.stats().frame}</div>{/if}
      {#if stats.sync && !syncConn?.solo}
        <div>Input sync · ping <b>{stats.sync.rtt ?? "?"}</b> ms · delay <b>{stats.sync.delay}</b> frames · frame {stats.sync.frame}</div>
        <div class="muted">rollbacks {stats.sync.rollbacks} ({stats.sync.rolledFrames} frames re-run) · waits {stats.sync.stalls} · resyncs {stats.sync.resyncs} · ahead by {Math.round(stats.sync.advantage * 10) / 10}</div>
      {/if}
    </div>
  {/if}
  <!-- being watched: spectators' messages as a big notice at the top (lobby chat stays small) -->
  {#if inLobby || !watchMode}<ChatPopups myId={cfg?.user_id} big={!inLobby} />{/if}
  {#if syncMode && started && syncStatus && syncStatus.phase !== "running"}
    <div class="busy"><div class="spinner"></div>{syncStatus.phase === "host-left" ? "The host left the game" : isLobbyHost ? "Waiting for the other players to load…" : "Connecting to the host…"}</div>
  {:else if syncMode && syncStatus?.waitingFor?.length}
    <div class="hosting">Waiting for Player {syncStatus.waitingFor.map((s) => s + 1).join(" & ")}…</div>
  {/if}
  {#if started && !menu && prefs && !showTouch}
    <!-- tabindex -1 and blur after use: the keyboard keeps going to the game, not the slider.
         Hidden with on-screen controls: phones have volume keys, and the bar would cover Start. -->
    <div class="hud">
    <div class="volbar" class:shown={volShown} role="group" aria-label="Volume"
      onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
      <button tabindex="-1" onclick={(e) => { toggleMute(); e.currentTarget.blur(); }} aria-label={prefs.audio.volume > 0 ? "Mute" : "Unmute"} title={prefs.audio.volume > 0 ? "Mute" : "Unmute"}>
        <Icon name={prefs.audio.volume > 0 ? "volume" : "mute"} size={20} />
      </button>
      <input tabindex="-1" type="range" min="0" max="1" step="0.05" value={prefs.audio.volume} style:--pct={`${prefs.audio.volume * 100}%`}
        oninput={(e) => setVolume(Number(e.currentTarget.value))} onpointerup={(e) => e.currentTarget.blur()} onchange={(e) => e.currentTarget.blur()} aria-label="Volume" />
      <span class="pct">{Math.round(prefs.audio.volume * 100)}</span>
    </div>
    </div>
    {#if watchMode && window.top !== window}
      <!-- watching: switch between the CRT and the plain full-size picture -->
      <div class="volbar shellbar" class:shown={volShown} role="group" aria-label="Screen"
        onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
        <button class="wide" tabindex="-1" onclick={(e) => { post("rcade:fullscreen"); e.currentTarget.blur(); }} title="Back to the TV">
          <Icon name="shrink" size={20} /><span>TV view</span>
        </button>
      </div>
    {:else if hasShell}
      <!-- handhelds: console border on/off, bottom right, shown with the volume bar on mouse movement -->
      <div class="volbar shellbar" class:shown={volShown} role="group" aria-label="Console border"
        onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
        <button class="wide" tabindex="-1" onclick={(e) => { toggleBorder(); e.currentTarget.blur(); }} title={curVideo.border ? "Full screen: hide the console (F3)" : "Show the console around the game (F3)"}>
          <Icon name={curVideo.border ? "expand" : "shrink"} size={20} />
          <span>{curVideo.border ? "Full screen" : "Console view"}</span>
        </button>
      </div>
    {/if}
  {/if}
  {#if watchMode && started}
    {#if watchStatus?.phase !== "running"}
      <div class="busy"><div class="spinner"></div>{watchStatus?.phase === "ended" ? `${watchName} stopped playing` : `Connecting to ${watchName}'s game…`}</div>
    {/if}
    <!-- the watch page's header already says who; this is for a stand-alone player tab -->
    {#if window.top === window}<div class="hosting watching" title="You're watching; press Guide or Esc for options"><Icon name="eye" /> Watching {watchName}</div>{/if}
  {:else if spectators.length}
    <div class="hosting" title={spectators.join(", ")}><Icon name="eye" /> {spectators.length === 1 ? `${spectators[0]} is watching` : `${spectators.length} watching`}</div>
  {/if}
  {#if netLobby && started}
    <div class="hosting" title="Players connected to your game">
      <span class="live"></span> Hosting · {guests.filter((g) => g.state === "connected").length + 1} playing
    </div>
  {/if}
  {#if relayMode && started && relayLeft !== null && !relayPassing}
    <div class="relay-clock" class:low={!relayManual && relayLeft <= 60} class:menu-open={menu} aria-live="polite">
      <Icon name="users" size={14} /> <b>{fmtClock(relayLeft)}</b>{#if relayManual}<span class="nx">your turn · hand off from the menu</span>{:else if relay?.next}<span class="nx">then {relay.next}</span>{/if}
    </div>
  {/if}
  {#if busy}<div class="busy"><div class="spinner"></div>{busy}</div>{/if}
  {#if newerSave && !menu && started}
    <div class="hosting newer-tag" title="Open the menu to load it"><Icon name="info" /> Newer save on {newerSave.device} · open the menu</div>
  {/if}
  {#if flashMsg}<div class="flash">{flashMsg}</div>{/if}
</div>

<style>
  .stage { position: fixed; inset: 0; display: grid; place-items: center; background: #000; }
  /* a console border sits on the theme's backdrop (as the watch page's TV does), not on black */
  .stage.shelled { background: var(--backdrop, #000); }
  .box { position: relative; }
  .box.placed { position: fixed; }
  /* console shell: drawn over the game (its screen is a hole), clicks pass through */
  .shell { position: fixed; z-index: 1; pointer-events: none; max-width: none; user-select: none; }
  .lcd { position: fixed; }
  #game { width: 100%; height: 100%; }
  .loading {
    position: fixed; inset: 0; display: grid; place-items: center; z-index: 5;
    background: linear-gradient(rgba(5, 4, 18, 0.82), rgba(5, 4, 18, 0.95)), var(--bg); background-size: cover; background-position: center;
  }
  .ld { display: grid; gap: 0.6rem; justify-items: center; text-align: center; padding: 2rem; max-width: 520px; }
  .ld img { width: 160px; border-radius: 12px; box-shadow: 0 25px 60px -10px #000; margin-bottom: 0.6rem; }
  .ld .t { font-size: 1.6rem; font-weight: 700; }
  .ld .spinner { margin: 1rem 0 0.4rem; }
  .ld .ready { margin-top: 0.9rem; font-weight: 600; }
  .bar { width: min(360px, 70vw); height: 8px; border-radius: 99px; overflow: hidden; background: color-mix(in srgb, var(--text) 12%, transparent); }
  .bar .fill { height: 100%; border-radius: inherit; background: var(--grad, var(--accent)); box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 60%, transparent); transition: width 0.25s ease; }
  /* before EmulatorJS reports anything: a sliding sliver so it never looks frozen */
  .bar .fill.indeterminate { width: 30%; animation: slide 1.2s ease-in-out infinite; }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
  .ld .step { min-height: 1.2em; }
  .small { font-size: 0.85rem; }
  .err .t { color: var(--danger); }

  .menu-wrap { position: fixed; inset: 0; z-index: 20; display: flex; align-items: center; justify-content: center; gap: 1.2rem; padding: 4vh 1rem; background: rgba(4, 3, 14, 0.62); backdrop-filter: blur(4px); animation: fade 0.15s ease; }
  @keyframes fade { from { opacity: 0; } }
  .menu { width: min(480px, 94vw); max-height: 88vh; padding: 1.5rem 1.4rem 1.1rem; display: flex; flex-direction: column; gap: 0.9rem; overflow-y: auto;
    border-radius: 22px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-solid) 90%, transparent);
    box-shadow: 0 40px 100px -20px rgba(0,0,0,.85); animation: pop 0.2s cubic-bezier(.2,.8,.3,1); }
  @keyframes pop { from { transform: scale(0.96); opacity: 0; } }
  header { display: flex; gap: 1rem; align-items: center; padding-bottom: 0.8rem; border-bottom: 1px solid var(--line); }
  header img { width: 56px; border-radius: 8px; }
  .sys { color: var(--accent-2); font-size: 0.7rem; font-weight: 700; }
  .title { font-weight: 700; font-size: 1.15rem; line-height: 1.2; }
  .items { display: grid; gap: 4px; }
  .items button, .back, .o {
    display: flex; align-items: center; gap: 0.8rem; width: 100%; text-align: left; padding: 0.85rem 1rem; border-radius: 12px;
    border: 1px solid transparent; background: none; cursor: pointer; font-size: 1.02rem; font-weight: 500; color: var(--text);
  }
  .items button:hover, .o:hover { background: var(--surface); }
  .items button:focus, .o:focus, .back:focus, .slot:focus { background: var(--grad-soft) !important; border-color: color-mix(in srgb, var(--accent) 50%, transparent); outline: none !important; box-shadow: none !important; }
  .items button:disabled { opacity: 0.4; }
  .v { margin-left: auto; color: var(--sky); font-size: 0.9rem; font-weight: 600; text-align: right; }
  .exit { color: var(--danger) !important; margin-top: 0.4rem; }
  .vol { display: flex; gap: 0.8rem; align-items: center; padding: 0.6rem 1rem; font-size: 1.02rem; font-weight: 500; }
  .vol input { flex: 1; min-width: 0; accent-color: var(--accent-2); }
  .vol .v { min-width: 2.6rem; text-align: right; }
  .sep { height: 1px; margin: 0.3rem 0.6rem; background: var(--line); }
  .sep:first-child, .sep + .sep { display: none; }
  .items button.armed { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 45%, transparent) !important; }
  .key { display: inline-block; padding: 0 0.35rem; margin-left: 0.25rem; border: 1px solid var(--line); border-radius: 5px; font-size: 0.72rem; font-weight: 600; color: var(--muted); vertical-align: 0.1em; }
  .warn { display: flex; gap: 0.4rem; align-items: center; color: var(--warn, #f5b942); margin: 0.2rem 0 0; }
  .back { color: var(--muted); font-weight: 600; }
  .sub { display: grid; gap: 0.8rem; }
  .slots { display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; }
  .slot { all: unset; cursor: pointer; display: grid; gap: 0.4rem; padding: 0.5rem; border-radius: 12px; border: 1px solid var(--line); background: var(--surface); }
  .shot { aspect-ratio: 4 / 3; border-radius: 8px; background: #000; overflow: hidden; }
  .shot img { width: 100%; height: 100%; object-fit: cover; }
  .sl { font-size: 0.85rem; display: flex; justify-content: space-between; gap: 0.3rem; }
  .opts { display: grid; gap: 0.4rem; }
  .opts.scroll { max-height: 56vh; overflow-y: auto; }
  .o { justify-content: space-between; }
  label.o { display: grid; grid-template-columns: 1fr 1.3fr; cursor: default; }
  .o.hl span:first-child { font-weight: 600; }
  .div { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); padding: 0.8rem 1rem 0.2rem; }
  .hint { font-size: 0.8rem; padding-top: 0.6rem; border-top: 1px solid var(--line); display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; }
  .hint span { display: flex; gap: 0.35rem; align-items: center; }
  .scroll { max-height: 50vh; overflow-y: auto; padding-right: 4px; }
  .row { display: flex; gap: 0.4rem; align-items: center; }
  .grow { flex: 1; }
  .stats { position: fixed; top: 1rem; left: 1rem; z-index: 16; padding: 0.5rem 0.75rem; border-radius: 10px; background: rgba(0,0,0,.7); color: #fff;
    font: 12px/1.5 ui-monospace, monospace; display: grid; gap: 2px; pointer-events: none; }
  .stats .muted { color: #aab; }
  .hosting { position: fixed; top: 1rem; right: 1rem; z-index: 15; display: flex; gap: 0.5rem; align-items: center; padding: 0.25rem 0.7rem;
    border-radius: 99px; background: rgba(0,0,0,.55); color: #fff; font-size: 0.78rem; font-weight: 600; opacity: 0.8; }
  /* bottom-left volume control, shown on mouse movement */
  .hud { position: fixed; left: 1rem; bottom: 1rem; z-index: 16; display: flex; gap: 0.6rem; pointer-events: none; }
  .volbar { display: flex; align-items: center; gap: 0.6rem; padding: 0.35rem 0.9rem 0.35rem 0.4rem;
    border-radius: 99px; background: rgba(8, 6, 24, 0.72); border: 1px solid rgba(255,255,255,.12); backdrop-filter: blur(10px); color: #fff;
    opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.3s, transform 0.3s; }
  .volbar.shown { opacity: 1; transform: none; pointer-events: auto; }
  .shellbar { position: fixed; right: 1rem; bottom: 1rem; z-index: 16; padding: 0.35rem; }
  .volbar button.wide { width: auto; height: 34px; padding: 0 0.9rem 0 0.6rem; border-radius: 99px; display: flex; gap: 0.5rem; font-size: 0.85rem; font-weight: 600; }
  .volbar button { all: unset; cursor: pointer; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; }
  .volbar button:hover { background: rgba(255,255,255,.12); }
  .volbar input { appearance: none; width: 140px; height: 6px; border-radius: 99px; cursor: pointer;
    background: linear-gradient(90deg, var(--accent) var(--pct), rgba(255,255,255,.22) var(--pct)); }
  .volbar input::-webkit-slider-thumb { appearance: none; width: 16px; height: 16px; border-radius: 50%; background: #fff; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 45%, transparent); }
  .volbar input::-moz-range-thumb { width: 16px; height: 16px; border: 0; border-radius: 50%; background: #fff; }
  .volbar .pct { min-width: 2ch; font-size: 0.8rem; font-weight: 600; font-variant-numeric: tabular-nums; opacity: 0.8; }
  .hosting .live { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 8px var(--ok); }
  .busy, .flash { position: fixed; z-index: 30; left: 50%; transform: translateX(-50%); padding: 0.7rem 1.2rem; border-radius: 12px; background: rgba(10, 8, 30, 0.9); border: 1px solid var(--line); display: flex; gap: 0.8rem; align-items: center; font-weight: 500; }
  .busy { top: 45%; }
  .guide-side { width: min(700px, 46vw); padding: 1rem 1.1rem 0.8rem; border-radius: 22px; background: rgba(14, 12, 34, 0.92); border: 1px solid var(--line);
    box-shadow: 0 30px 80px -20px #000; animation: fade 0.15s ease; }
  .gs-f { text-align: center; margin-top: 0.2rem; }
  .gs-h { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); font-weight: 700; margin-bottom: 0.3rem; }
  .guide-full { position: fixed; inset: 0; z-index: 21; display: flex; flex-direction: column; justify-content: center; gap: 0.8rem; padding: 2vh max(2vw, 0.8rem);
    background: rgba(6, 5, 18, 0.94); backdrop-filter: blur(6px); animation: fade 0.15s ease; }
  .guide-full header { display: flex; justify-content: space-between; align-items: center; width: min(1640px, 100%); margin: 0 auto; }
  .guide-full :global(.guide) { width: min(1640px, 100%); margin: 0 auto; }
  .guide-full .title { font-size: 1.5rem; font-weight: 800; }
  .hold { display: flex; justify-content: center; align-items: center; gap: 0.5rem; font-size: 0.88rem; }
  .ring { display: inline-grid; place-items: center; padding: 3px; border-radius: 50%; background: conic-gradient(var(--sky) calc(var(--p) * 360deg), transparent 0); }
  .guide-first { position: fixed; left: 50%; bottom: 3vh; transform: translateX(-50%); z-index: 15; width: min(820px, 94vw); padding: 0.8rem 1rem 0.7rem; border-radius: 20px;
    background: rgba(10, 8, 28, 0.88); border: 1px solid var(--line); pointer-events: none; text-align: center; animation: guideIn 0.4s ease, guideOut 0.6s ease 8.4s forwards; }
  @keyframes guideIn { from { opacity: 0; transform: translate(-50%, 12px); } }
  @keyframes guideOut { to { opacity: 0; } }
  .relay-clock { position: fixed; top: 0.8rem; right: 0.8rem; z-index: 17; display: flex; gap: 0.4rem; align-items: center; padding: 0.3rem 0.65rem; border-radius: 999px;
    background: rgba(0,0,0,.55); color: #fff; font-size: 0.82rem; font-variant-numeric: tabular-nums; opacity: 0.75; pointer-events: none; transition: opacity .2s, background .2s; }
  .relay-clock.menu-open { opacity: 1; }
  .relay-clock.low { background: rgba(200, 40, 60, .85); opacity: 1; animation: pulse 1s ease-in-out infinite alternate; }
  .relay-clock .nx { opacity: 0.75; font-size: 0.75rem; }
  @keyframes pulse { to { transform: scale(1.06); } }
  .busy .spinner { width: 20px; height: 20px; border-width: 2px; }
  .flash { bottom: 2rem; animation: fade 0.2s; max-width: min(90vw, 560px); text-align: center; }
  .hosting.newer-tag { right: auto; left: 1rem; }
  .newer { display: flex; gap: 0.5rem; align-items: center; padding: 0.6rem 0.8rem; margin-bottom: 0.3rem; border-radius: 10px; font-size: 0.88rem;
    background: color-mix(in srgb, var(--warn) 14%, transparent); color: var(--warn); }
</style>
