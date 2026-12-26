<script>
  import { capSharedMemory } from "./applemem.js";
  import { onMount, onDestroy, untrack } from "svelte";
  import { api, media, fmtAgo, setReadOnly } from "../lib/api.js";
  import { wasmSimd, NEEDS_SIMD } from "../lib/wasm.js";
  import { DESKTOP_AVAILABLE } from "../lib/desktop.js";
  import { installMeter, measure } from "./bench.js";
  import { systemCoreDefaults, SHELLS, resolveVideo, inheritedPrefs } from "../lib/prefs.js";
  import { mergePrefs, buildControls, playerMapping, buttonsFor, SHADERS, ASPECTS, FF_SPEEDS, controlsFor, RW_SPEEDS, rewindSystem, hotkeyHeld, hotkeyOn, shouldersBusy, comboTriggers, labelsOf, remapKey, KEYBOARD } from "../lib/prefs.js";
  import { STYLES, ffKeyName, labelButton, styleOf, menuKeys, backHeld } from "../lib/padstyle.js";
  import RemapGrid from "../components/RemapGrid.svelte";
  import PadButton from "../components/PadButton.svelte";
  import AchievementPopups from "./AchievementPopups.svelte";
  import { host as startHost, tapAudio } from "./netplay.js";
  import { packName, packSaves } from "./memstick.js";
  import { syncSession } from "./sync.js";
  import { registerGbShader, writeShaderTextures, gbTint } from "./gbShader.js";
  import LinkScreen from "./LinkScreen.svelte";
  import { registerLcdShaders, GRID_SHADERS, LCD_SYSTEMS } from "./lcdShader.js";
  import { registerCrtHyllian, writeCrtTextures } from "./crtHyllian.js";
  import { can3D, CAMERAS, Nes3D } from "./nes3d.js";
  import { NesText, screenLines, diskPrompt } from "./nestext.js";
  import { ScreenText } from "./screentext.js";
  import { hasCapture } from "./r3d.js";
  import { watchSession } from "./watch.js";
  import { signaling } from "./netplay.js";
  import ChatPopups from "./ChatPopups.svelte";
  import QuickChat from "./QuickChat.svelte";
  import { startGamepadNav, focusFirst } from "../lib/gamepad.js";
  import { linkSaver, loadCart } from "./linkSave.js";
  import { writeRtc, readRtc, setRtc, fetchRom, loadEmulator, parseCoreOptions, HIGHLIGHTS, BLOCKED_OPTION, SYNC_OPTIONS, allowedOptions, optionLabel, fnv, measureRefresh, pacingFor } from "./ejs.js";
  import Icon from "../components/Icon.svelte";
  import ControllerGuide from "../components/ControllerGuide.svelte";
  import TouchPad from "./TouchPad.svelte";
  import { isFighting } from "../lib/genres.js";
  import { TOUCH_LAYOUTS } from "./touchLayouts.js";
  import { baseId, bySystem } from "../lib/japanese.js";     // (Japan's own machines: their western system's entries)
  import { deviceHeaders } from "../lib/device.js";
  import { loadNative, nativeEngine } from "./native.js";

  const gameId = Number(location.pathname.split("/")[2]);
  const qs = new URLSearchParams(location.search);
  const startSlot = qs.has("slot") ? Number(qs.get("slot")) : null;
  // input-sync (rollback) multiplayer: everyone runs the game, only inputs travel
  const syncMode = qs.get("sync") === "1" && !!qs.get("lobby");
  const inLobby = qs.get("lobby");                       // any multiplayer game (chat etc.)
  const isLobbyHost = qs.get("role") === "host";
  // link cable: two Game Boys in one core (cores/patches/gambatte.py), two Game Boy
  // Advances (cores/patches/mgba.py), two Game Gears (genesis_plus_gx.py) or two
  // Neo Geo Pockets (mednafen_ngp.py), player 1's game first.
  // The page's game is this player's own; which machine is theirs is their player slot.
  const linkGames = syncMode && qs.get("link") ? qs.get("link").split(",").map(Number) : null;
  const linkMode = linkGames?.length === 2;
  const mySlot = Number(qs.get("pslot")) || 0;
  // What this player looks at: their own screen, both side by side, or their own with the
  // other one small in a corner. Kept on this device (a phone and a PC suit different ones).
  const LINK_VIEWS = [
    { id: "own", name: "My screen" },
    { id: "side", name: "Side by side" },
    { id: "corner", name: "Other screen in the corner" },
  ];
  let linkView = $state(LINK_VIEWS.some((v) => v.id === localStorage.getItem("rcade.linkView")) ? localStorage.getItem("rcade.linkView") : "own");
  let linkSide = $derived(linkMode && linkView === "side");
  let linkSystems = $state([]);      // both games' systems, player 1's first
  let linkGba = $derived(linkMode && cfg?.system?.id === "gba");
  // one machine's picture (the cores' pictures are 256 pixels a line either way)
  let linkGeom = $state(null);       // the core's own screen size, when it says (Lynx: 0x211)
  let LINK_SCREEN = $derived(linkGeom ? linkGeom : linkGba ? { w: 240, h: 160 } : linkMode && /^ngpc?$/.test(cfg?.system?.id) ? { w: 160, h: 152 } : linkMode && cfg?.system?.id === "lynx" ? { w: 160, h: 102 } : linkMode && /^wsc?$/.test(cfg?.system?.id) ? { w: 224, h: 144 } : { w: 160, h: 144 });
  // video-stream multiplayer host (systems without a rollback core)
  // LAN Play: every player runs their own copy with their own save, and only the console's
  // wireless traffic travels, through the server (PSP ad hoc: desktop adhoc.rs, backend adhoc.py)
  const lanMode = qs.get("lan") === "1" && !!inLobby;
  const netLobby = isLobbyHost && !syncMode && !lanMode ? qs.get("lobby") : null;
  let hostConn = null;
  let syncConn = null;
  let syncStatus = $state(null);
  // Still not in after a while: often the other player's window is minimized or covered
  // (two accounts on one computer), and browsers stop running games out of sight.
  let syncSlow = $state(false);
  $effect(() => {
    const waiting = syncMode && started && syncStatus && !["running", "host-left"].includes(syncStatus.phase);
    syncSlow = false;
    if (!waiting) return;
    const t = setTimeout(() => (syncSlow = true), 8000);
    return () => clearTimeout(t);
  });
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
  const gameFps = () => { try { const f = emu?.gameManager?.Module?._rcade_fps?.(); if (f > 30 && f < 90) return f; } catch {} return FPS[baseId(cfg.system.id)] || 60; };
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
  const textTrial = bootTest && qs.get("translate") === "1";   // a nightly translator trial: its misses are reported
  const bootT0 = performance.now();
  if (bootTest) window.__rcadeBoot = { state: "loading", error: "", startMs: null };
  // device benchmark (bench.js, Admin › Core health): a clean start, nothing saved, measured, reported to the page
  const bench = qs.get("bench") === "1";
  const benchMeter = bench ? installMeter() : null;
  if (bench) { setReadOnly(); window.__rcadeNoKeep = true; }
  $effect(() => {
    const b = bootTest && window.__rcadeBoot;
    if (!b) return;
    if (error) { b.state = "error"; b.error = error; }
    else if (started && b.state === "loading") { b.state = "started"; b.startMs = Math.round(performance.now() - bootT0); }
  });
  $effect(() => { if (bench && error) post("rcade:bench", { error }); });
  async function runBench(gm) {
    const startMs = Math.round(performance.now() - bootT0);    // page opened to game running
    let r;
    try { r = await measure(benchMeter, gm, { press: qs.get("press") === "1" }); }
    catch (e) { r = { error: e?.message || String(e) }; }
    post("rcade:bench", { result: { ...r, startMs } });
  }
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
  // Controls: remaps for every game of the system, or for this game only (on top of those)
  let remapScope = $state("system");
  let ctl = $derived(controlsFor(sysPrefs, gameId));
  /** The buttons this game remaps for a player, over the system's. */
  const gameMarked = (p) => new Set(Object.keys(sysPrefs.gameControls?.[gameId]?.[remapKey(p, playerStyles[p])] || {}).map(Number));
  // Each player's controller: some have their own button defaults (see
  // playerMapping). EmulatorJS decides which pad belongs to which player.
  let playerStyles = $state([]);
  let busyLR = $state(false);   // this system's games use L and R: the M30's hotkeys there need Select too
  let combo = $state([]);   // triggers that need Select held as a hotkey here (the N64's Z)
  function readHotkeyUse() {
    busyLR = shouldersBusy(prefs.input, ctl, 0, cfg.system.id);
    combo = comboTriggers(prefs.input, ctl, 0, playerStyles[0], cfg.system.id);
  }
  function readStyles() {
    const pads = Array.from(navigator.getGamepads?.() || []).filter(Boolean);
    return [0, 1, 2, 3].map((n) => {
      const sel = emu?.gamepadSelection?.[n];
      const p = (sel && pads.find((x) => `${x.id}_${x.index}` === sel)) || pads[n];
      return p ? styleOf(p) : padStyle;
    });
  }
  let popups;
  let discs = $state({ count: 0, current: 0 });
  let busy = $state("");
  let box = $state({ w: 0, h: 0 });
  let shellMissing = $state([]);     // shell pictures this server doesn't have
  let portrait = false;      // WonderSwan game held upright
  let shell = $state(null);   // console shell around a handheld game: {src, x, y, w, h, lcd, hole}
  // the desktop app's engine draws the game in a layer under this page: the LCD margin
  // there is only painted around the game, so its picture shows through
  let nativeLayer = $state(false);
  function lcdCutout(hole, b) {
    if (b.x == null) return null;
    const x1 = b.x - hole.x, y1 = b.y - hole.y, x2 = x1 + b.w, y2 = y1 + b.h, W = hole.w, H = hole.h;
    return `polygon(evenodd, 0 0, ${W}px 0, ${W}px ${H}px, 0 ${H}px, 0 0, ${x1}px ${y1}px, ${x1}px ${y2}px, ${x2}px ${y2}px, ${x2}px ${y1}px, ${x1}px ${y1}px)`;
  }
  let vw = $state(innerWidth), vh = $state(innerHeight);
  let menuH = $state(0);   // the controls panel beside the menu is as tall as the menu
  // touchscreens: on-screen controls while no controller is connected
  let touchDevice = $state(matchMedia("(pointer: coarse)").matches);
  let padCount = $state(0);
  let showTouch = $derived(touchDevice && started && !error && !watchMode && padCount === 0 && prefs?.input.touchPad !== "off");
  let touchPortrait = $derived(showTouch && vh > vw);
  let touchLayoutId = $derived(baseId(cfg?.system?.id));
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
  let saveRtc = 0;                // Game Boy cartridge clock kept with the save (0: none)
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
      // a guest in a sync game asks for the host's core options too (cfg.host_core_options)
      const q = bootTest && qs.get("cores") === "installed" ? "?installed=1" : syncMode && !isLobbyHost ? `?lobby=${encodeURIComponent(inLobby)}` : "";
      cfg = await api.get(`/api/games/${gameId}/play${q}`);
      prefs = mergePrefs(cfg.prefs);
      document.documentElement.dataset.theme = prefs.ui.theme;
      document.title = `${cfg.game.title} · RcadeStation`;
      post("rcade:title", { title: `Playing ${cfg.game.title} (${cfg.system.short}) · RcadeStation` });
      sysPrefs = prefs.systems[cfg.system.id] || inheritedPrefs(prefs, cfg.system.id);
      if (cfg.desktop) {
        // a desktop-only system (PS2, GameCube...): in the app, its engine runs the ones it has a
        // core for (Dreamcast) here like any game; the others go to the app's emulator programs
        const nat = nativeEngine();
        const engineCan = cfg.engine_core && nat && await nat.can(cfg.system.id, cfg.engine_core).catch(() => false);
        if (!engineCan) {
          // (hosting online: the app streams the emulator program to the guests; Windows from alpha.17)
          const bridgeApp = window.rcadeDesktop || window.parent?.rcadeDesktop;
          if (isLobbyHost && qs.get("stream") === "1" && bridgeApp && !/linux/i.test(bridgeApp.platform || "") && !bridgeApp.winHost)
            throw new Error(`Hosting ${cfg.system.name} games online from Windows needs the newest app: it updates by itself when started again.`);
          // (LAN Play: everyone runs their own copy; the app links them, Xbox System Link)
          post("rcade:native", { id: gameId, lobby: isLobbyHost && qs.get("stream") === "1" ? inLobby : null, lan: lanMode ? inLobby : null, ice: $state.snapshot(cfg.ice_servers) || [] });   // (a plain copy: a state proxy can't be posted)
          throw new Error(`${cfg.system.name} games play in the RcadeStation desktop app for Windows and Linux, which runs ${cfg.desktop} natively on your PC.`);
        }
        cfg.core = cfg.engine_core;
      }

      let saveBytes = null;
      if (relayMode) {
        relay = await api.post(`/api/relays/${relayId}/start`);
        if (relay.game_id !== gameId) throw new Error("This session is for a different game.");
        if (relay.core_changed && relay.has_state) throw new Error("This session's progress was saved with an earlier emulator for this system and can't be loaded.");
        if (relay.has_save) {
          const r = await api.get(`/api/relays/${relayId}/turns/${relay.turn}/resume/save`, { raw: true });
          saveBytes = new Uint8Array(await r.arrayBuffer());
          saveName = relay.save_name || null;
        }
      } else if (cfg.has_save && !watchMode && !bench) {
        const r = await api.get(`/api/games/${gameId}/save`, { raw: true });
        saveBytes = new Uint8Array(await r.arrayBuffer());
        saveName = decodeURIComponent(r.headers.get("X-Save-Name") || "");
        saveBase = r.headers.get("X-Save-Sha1") || "none";
        saveRtc = isGB ? Number(r.headers.get("X-Save-Rtc")) || 0 : 0;
        lastSaveHash = fnv(saveBytes) + (saveRtc ? `:${saveRtc}` : "");
        saveName = carryOverSave(saveName, cfg.core);
      }
      if (cfg.psp_disc_id) saveName = packName(cfg.psp_disc_id);
      // a lockstep game online (the app's Dreamcast, GameCube, Wii, PS2): memory cards stay out of
      // their states, so every player plays from the host's save, in a folder of the app's own
      // that is emptied first (onlineSave); the host's progress is still stored as usual (syncSave)
      const onlineSave = syncMode && (!!cfg.lockstep || qs.get("lockstep") === "1");
      if (onlineSave) {
        saveBytes = null; saveName = null;
        const r = await api.get(`/api/lobbies/${inLobby}/host-save`, { raw: true }).catch(() => null);
        if (r?.ok) { saveBytes = new Uint8Array(await r.arrayBuffer()); saveName = decodeURIComponent(r.headers.get("X-Save-Name") || ""); }
      }

      if (netLobby) tapAudio(); // send game sound to the other players
      const threads = cfg.threads && window.crossOriginIsolated;
      if (threads) capSharedMemory();          // (iPhone/iPad: a 4 GB shared memory is refused, bug #8)
      if (cfg.bios_missing.length) status = `Missing BIOS (${cfg.bios_missing.join(", ")}); trying anyway…`;

      const video = resolveVideo(prefs.video, cfg.system.id, sysPrefs, ["shader", "aspect", "smooth", "integer"]);
      if (watchMode) video.shader = watchShader;   // spectators see the game through a CRT shader
      // boot tests check that games start: the test browser has no graphics card, and a CRT
      // shader drawn by its CPU took 8 cores and timed out its screenshots (games judged blank)
      if (bootTest) video.shader = "disabled";
      cfg.prefs_video = video;
      const options = { ...coreDefaults(), ...allowedOptions(coreChoices()), ...(syncMode ? SYNC_OPTIONS : {}) };
      // rewind keeps a state every few frames: only when a button is picked, on light systems, playing alone
      rewindOn = rewindAllowed() && (prefs.input.rwKey || "none") !== "none";
      if (rewindOn) options.rewindEnabled = "enabled";

      pacing = pacingFor(await measureRefresh());
      hookDownloads();
      watchLoading();
      if (isGB) await registerGbShader();      // Game Boy shaders (their textures are ~300 KB)
      if (linkMode || LCD_SYSTEMS.has(baseId(cfg.system.id))) registerLcdShaders({ smoothGrid: touchDevice });   // handheld LCD shaders (small text)
      await registerCrtHyllian();              // CRT – Hyllian (shader + a 15 KB color LUT)
      readHotkeyUse();
      // in the desktop app, a game its own engine runs (playing alone): under this page, natively
      const native = nativeEngine();
      // (online play, watching and the link cable too: the engine runs sync.js's step mode,
      // engine/step.rs, and fetches a link game's second cartridge itself)
      // A core whose states differ between the app's engine and the browser's (cores.py
      // STATE_PORTABLE): the app plays it with its own engine, the browser with its core, and
      // what one made (a save state, a game to watch) the other can't continue. Online play,
      // the link cable and passing the controller don't mix the two (the lobby checks).
      // (engine=web in the address: the browser's core, for comparing and troubleshooting)
      // (online, a core whose native builds don't yet keep in step, cores.NATIVE_SYNC_TODO: the
      // browser's core here too, as for everyone else in the game)
      const useNative = !!native && qs.get("engine") !== "web" && !bench
        && !(syncMode && cfg.native_sync === false)
        && await native.can(cfg.system.id, cfg.core).catch(() => false);
      // (the browser's core needs threads or SIMD for some systems; the app's engine doesn't)
      if (!useNative && cfg.threads && !threads) throw new Error("This system needs the site to be opened over HTTPS.");
      if (!useNative && cfg.simd && !wasmSimd) throw new Error(NEEDS_SIMD);
      // (a core whose states only load across, cores.STATE_LOADABLE: save states and turns
      // move between the two; watching needs the same engine)
      if (cfg.state_portable === false && !cfg.desktop && (watchMode || cfg.state_shared !== true)) {
        const startState = startSlot !== null ? cfg.states?.find((s) => s.slot === startSlot) : null;
        const madeNative = watchMode ? qs.get("snative") === "1"
          : relayMode && relay?.has_state ? relay.state_engine === "native"
          : startState ? startState.engine === "native" : useNative;
        if (madeNative !== useNative) {
          const app = "the RcadeStation desktop app", where = madeNative ? app : "a web browser";
          throw new Error(watchMode
            ? `${qs.get("wname") || "This player"} is playing in ${where}. ${cfg.system.name} games played there can be watched from ${where} only.`
            : relayMode ? `This session's last turn was played in ${where}. Take your turn there: ${cfg.system.name} games don't move between the two yet.`
            : `This save state was made in ${where}. Continue it there, or start the game fresh here.`);
        }
      }
      nativeLayer = useNative;
      engineKind = useNative ? "native" : "web";
      const link = linkMode ? await loadLinkGames(!useNative) : null;
      if (linkMode) linkCart = { sram: saveBytes, rtc: saveRtc };
      // (a desktop-only system has no browser core to fall back on)
      if (cfg.desktop && !useNative) throw new Error(`${cfg.system.name} games can't be played this way yet.`);
      if (lanMode && !useNative) throw new Error("LAN Play needs the RcadeStation desktop app.");
      emu = await (useNative ? (o) => loadNative({ ...o, engine: native, linkGames, onlineSave, adhoc: lanMode ? { lobby: inLobby, name: qs.get("pname") || "" } : null }) : loadEmulator)({
        pacing,
        cfg: link ? { ...cfg, ...link.main } : cfg, link, element: "#game", controls: buildControls(prefs.input, ctl, playerStyles = readStyles(), cfg.system.id), options,
        // phones and tablets: full level, the device's volume buttons set the loudness
        // (the saved level is shared with desktops, and there's no slider here)
        volume: touchDevice ? 1 : prefs.audio.volume, color: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#4d6bff",
        // (a link game's saves go in later, both at once: see linkCart)
        threads, saveBytes: linkMode ? null : saveBytes, saveName, saveRtc, netplay: syncMode || (bootTest && cfg.rollback),   // boot test: rollback games are checked as netplay runs them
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
      if (e.origin === location.origin && e.data?.type === "rcade:menu-toggle") toggleMenu();
      if (e.origin === location.origin && e.data?.type === "rcade:relay-request" && relayMode) {
        popups?.push({ eyebrow: "Couch Mode", title: `${String(e.data.name || "Someone")} would like a turn`, subtitle: "Hand off from the menu when you're ready", duration: 6000 });
      }
      if (e.origin === location.origin && e.data?.type === "rcade:set-volume" && prefs) setVolume(Math.max(0, Math.min(1, Number(e.data.volume) || 0)));
      // the phone's back gesture (PlayerHost): one step back through the menu, or open it
      if (e.origin === location.origin && e.data?.type === "rcade:sys-back") {
        if (menu) panel === "main" ? closeMenu() : goBack();
        else openMenu();
      }
      // the back gesture took full screen away: the next touch brings it back
      if (e.origin === location.origin && e.data?.type === "rcade:want-fullscreen") {
        window.addEventListener("pointerdown", () => post("rcade:fullscreen-on"), { capture: true, once: true });
      }
    });
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("keyup", onKeyUp, true);
    window.addEventListener("resize", () => { vw = innerWidth; vh = innerHeight; layout(); });
    window.addEventListener("rcade:back", () => menu && (panel === "main" ? closeMenu() : goBack()));
    window.addEventListener("rcade:guide", () => toggleMenu());     // (the desktop app, with the page on its own)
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

  // The player's own core options. Not in a link game: some of them decide which
  // Game Boy the core builds, and both browsers have to build the same two.
  // a sync game's guest boots with the host's options: some only apply when the core starts
  const coreChoices = () => (linkMode ? {} : cfg?.host_core_options || sysPrefs.coreOptions || {});
  // (in a link game the same for both cartridges of a family, e.g. a Game Boy beside a Game Boy Color)
  const coreDefaults = () => systemCoreDefaults(linkMode ? ({ gbc: "gb", ngp: "ngpc" }[cfg.system.id] || cfg.system.id) : cfg.system.id);

  /** Both browsers boot the same thing: player 1's game as the core's game, player 2's beside it. */
  async function loadLinkGames(withRom = true) {
    const [one, two] = await Promise.all(linkGames.map((id) => api.get(`/api/games/${id}/play`)));
    linkSystems = [one.system.id, two.system.id];
    return {
      main: { rom_url: one.rom_url, rom_name: one.rom_name, external_files: one.external_files, bios_url: one.bios_url },
      rom: withRom ? await fetchRom(two.rom_url) : null,
    };
  }

  /** Pick a view, or (without one) go to the next: the F4 key, the menu, the on-screen
   *  button, and the controller's fast forward shortcut, which has no other use here. */
  function showLinkView(id) {
    if (!linkMode || !started) return;
    const i = LINK_VIEWS.findIndex((v) => v.id === linkView);
    linkView = id || LINK_VIEWS[(i + 1) % LINK_VIEWS.length].id;
    try { localStorage.setItem("rcade.linkView", linkView); } catch {}
    setLinkView(emu.gameManager.Module);
    emu.enableShader(curVideo.shader);
    layout();
    flash(linkSide ? `Side by side · you're on the ${mySlot ? "right" : "left"}` : LINK_VIEWS.find((v) => v.id === linkView).name);
  }

  let linkCart = null;       // the save this player brings: { sram, rtc }
  let linkSaves = null;      // stores both players' saves together (linkSave.js)
  let linkGone = false;      // the other player left

  /** Host: both saves into both machines, then switch them on. The state sent to the guest has it all. */
  function startLinkCarts(carts) {
    const gm = emu.gameManager;
    for (const [slot, cart] of carts) if (cart) loadCart(gm.Module, slot, cart);
    // (the app's engine: the reset goes in order with the writes above)
    if (gm.Module.rcadeNative) gm.Module.rcadeReset(); else gm.restart();
  }
  function startLinkSaves(M) {
    linkSaves = linkSaver({
      M, mySlot, run: qs.get("run"), base: saveBase === "none" ? null : saveBase, name: saveName || `${cfg.rom_name.replace(/\.[^.]+$/, "")}.srm`,
      onStored: (a) => {
        if (a.conflict) flash(`Your save was also changed on ${a.conflict.device}. Both copies are kept: pick one under Save history on the game's page.`, 7000);
        // (no "saved" message: some games scribble in their save memory without saving)
      },
      onTrouble: (text) => flash(text, 6000),
    });
  }

  /** Show and play this player's own Game Boy (LinkControl in cores/patches/gambatte.py
   *  and mgba.py: view, sound, unplugged). Each player's own choice, never part of the shared state. */
  function setLinkView(M) {
    if (M.rcadeNative) {
      // the app's engine: written in order with the frames (the third value, unplugged, stays)
      M.rcadeMemSet(0x210, 0, new Uint8Array(new Int32Array([linkSide ? 2 : mySlot, 1 << mySlot]).buffer));
      if (M._rcade_memory_size(0x211) === 12) M.rcadeMem(0x211).then((b) => {
        if (b?.length === 12) { const g = new Int32Array(b.slice().buffer); linkGeom = { w: g[0], h: g[1] }; layout(); }
      });
      return;
    }
    const p = M._rcade_memory_ptr?.(0x210);
    if (!p) throw new Error("this core has no link cable");
    const c = new Int32Array(M.HEAPU8.buffer, p, 3);
    c[0] = linkSide ? 2 : mySlot;      // 2: both, player 1 on the left
    c[1] = 1 << mySlot;
    if (M._rcade_memory_size?.(0x211) === 12) {
      const g = new Int32Array(M.HEAPU8.buffer, M._rcade_memory_ptr(0x211), 3);
      linkGeom = { w: g[0], h: g[1] };
    }
  }

  const pick = (o, keys) => Object.fromEntries(keys.filter((k) => o[k] !== undefined).map((k) => [k, o[k]]));
  const post = (type, extra = {}) => window.parent !== window && window.parent.postMessage({ type, ...extra }, location.origin);

  let startHandled = false;
  const RELOAD_EACH_FRAME = new Set(["gba", "arcade", "psx", "a7800", "coleco", "ws", "wsc", "32x", "lynx", "segacd", "pcfx", "jaguar", "3do"]);
  const NO_LOAD_CHECK = new Set(["dos"]);

  async function onStart() {
    if (startHandled) return; // EmulatorJS can report "start" more than once
    startHandled = true;
    started = true;
    const gm = emu.gameManager;
    // Systems whose core loads a state slightly differently depending on what
    // it held before (mGBA's sound, FBNeo's Neo Geo): in multiplayer, every
    // frame continues from its snapshot loaded back (see cores/apply_patch.py)
    if (linkMode || RELOAD_EACH_FRAME.has(baseId(cfg.system.id))) gm.Module._rcade_set_reload?.(1);
    // apply visual prefs
    const v = cfg.prefs_video;
    if (isGB) writeShaderTextures(gm.FS);
    writeCrtTextures(gm.FS);
    if (cfg.system.id === "ws" || cfg.system.id === "wsc") orientWonderSwan(gm);
    // Cores that take the keyboard directly (Amstrad CPC: games ask for keys) hear it only
    // while the game's canvas has focus, and a plain canvas can't take it: make it
    // focusable, focus it now and after any click in the game that isn't on a control
    // (the console border and shader layers sit on top of it and would take the focus).
    if (emu.defaultCoreOpts?.useKeyboard && emu.canvas) {
      const cv = emu.canvas;
      cv.tabIndex = 0;
      cv.style.outline = "none";
      cv.focus({ preventScroll: true });
      document.addEventListener("pointerup", (e) => {
        if (!e.target.closest?.("button, input, select, textarea, a, [contenteditable]")) cv.focus({ preventScroll: true });
      });
    }
    const shader = linkMode ? curVideo.shader : v.shader;
    if (shader && shader !== "disabled") emu.enableShader(shader);
    layout();
    // server save landed under the wrong name? (first run of a game) fix it up
    if (!cfg.psp_disc_id && !linkMode) try {   // (a link game's main file is player 1's; PSP saves are memory-stick folders: see memstick.js)
      const path = gm.getSaveFilePath();
      const want = path.replace(/^\/data\/saves\//, "");
      if (saveName && want && saveName !== want && (relayMode ? relay?.has_save : cfg.has_save)) {
        // first run with a save from elsewhere: move it to where this core looks
        const bytes = gm.FS.readFile(`/data/saves/${saveName}`);
        mkdirs(gm.FS, path);
        gm.FS.writeFile(path, bytes);
        writeRtc(gm.FS, path, saveRtc);
        gm.loadSaveFiles();
      }
      saveName = want;
      if (isGB && !syncMode && !gm.Module.rcadeNative) {      // the cartridge's own clock (again once RetroArch has run the
        setRtc(gm.Module, saveRtc);  // reload above, which it does on a later frame)
        setTimeout(() => emu?.gameManager && setRtc(emu.gameManager.Module, saveRtc), 1000);
      }
    } catch (e) { console.warn(e); }
    // the desktop app's engine: the cartridge's clock straight in (its save went in before the game)
    if (gm.Module.rcadeNative && isGB && !syncMode) setRtc(gm.Module, saveRtc);
    applyFFSpeed();
    applyRewindSpeed();
    has3d = can3D(gm.Module);
    // the Famicom reads its letters by tile; any other game from Japan, by reading the screen
    // a game whose region nobody knows (a file named without one, a system whose cartridges
    // don't say, like the PC Engine's) may be Japanese too: offered, but off until turned on
    // for that game alone
    regionUnknown = !String(cfg.game.region || "").trim() && !JAPANESE.test(cfg.game.title);
    screenMode = !hasCapture(gm.Module) && (JAPANESE.test(`${cfg.game.region || ""} ${cfg.game.title}`) || regionUnknown);
    hasText = (hasCapture(gm.Module) || screenMode) && !watchMode && !bench;
    if (hasText && textOn) loadTextInfo();
    const allOpts = parseCoreOptions(gm.getCoreOptions());
    coreOpts = allOpts.filter((o) => !BLOCKED_OPTION.test(o.key) && !(syncMode && o.key in SYNC_OPTIONS));
    coreVals = Object.fromEntries(coreOpts.map((o) => [o.key, coreChoices()[o.key] ?? coreDefaults()[o.key] ?? o.def]));
    // (sent to guests too: the same fixed values, for this core's own options only)
    if (syncMode) for (const o of allOpts) if (o.key in SYNC_OPTIONS) coreVals[o.key] = SYNC_OPTIONS[o.key];
    try { discs = { count: gm.getDiskCount(), current: gm.getCurrentDisk() }; } catch {}
    // Disk System: our FCEUmm says how many sides there are, which is in, and when the game asks for another
    fds = cfg.system.id === "fds" && typeof gm.Module._rcadefds_sides === "function" ? gm.Module : null;
    if (fds) { discs = { count: fds._rcadefds_sides(), current: fds._rcadefds_side() }; timers.push(setInterval(pollDisk, 300)); }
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
        if (!NO_LOAD_CHECK.has(baseId(cfg.system.id)) && gm.supportsStates() && !info.endsWith("|1")) {
          if (performance.now() < loadDeadline) return setTimeout(checkLoaded, 1500);
          pauseEmu(true);
          started = false;
          error = "The emulator couldn't load this game file. It may be corrupt, in a format this core doesn't support, or need a BIOS.";
        }
      } catch {}
    };
    setTimeout(checkLoaded, 1500);
    if (!watchMode && !bench) api.post(`/api/games/${gameId}/playtime`, { seconds: 0, launch: true }).catch(() => {});
    if (bench) runBench(gm);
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
    if (!watchMode && !bench) showAchievementSummary();
    maybeFirstGuide();
    pollGameButtons(gm.Module);
    if (watchMode) { startWatching(gm); post("rcade:hud", { volume: prefs.audio.volume, quiet: true }); }
    // a system played on a TV: the page may show it on the watch page's CRT (Discord idea #3)
    if (crtCapable) { post("rcade:crt-capable", { on: true }); post("rcade:hud", { volume: prefs.audio.volume, quiet: true }); }
    else if (cfg.rollback && !inLobby) listenForSpectators(gm);
    ensurePads();
    timers.push(setInterval(ensurePads, 2000));
    if (syncMode) try {
      if (linkMode) { setLinkView(gm.Module); startLinkSaves(gm.Module); }
      syncConn = syncSession({
        gm, lobbyId: inLobby, isHost: isLobbyHost, hostId: Number(qs.get("host")), name: cfg.user_name || "",
        mySlot, lockstep: qs.get("lockstep") === "1" || !!cfg.lockstep,
        slots: (qs.get("slots") || "").split(",").filter(Boolean).map(Number),
        fps: gameFps(), ice: cfg.ice_servers,
        ...(linkMode ? { cart: linkCart, loadCarts: startLinkCarts, onSettled: (f, p) => linkSaves.settled(f, p) } : {}),
        // the host's core options win, so every copy emulates the same way
        getOptions: () => $state.snapshot(coreVals),
        setOptions: applyHostOptions,
        onStatus: (st) => {
          syncStatus = { ...(syncStatus || {}), ...st };
          if (st.left !== undefined && linkMode && !linkGone) {
            // no playing on alone: a trade could then end up in one of the two saves
            linkGone = true;
            linkSaves.stop();
            if (!exiting) { flash("The other player unplugged the cable. Both saves are as they were last stored.", 4000); setTimeout(exitGame, 3500); }
          } else if (st.left !== undefined) flash(`Player ${st.left + 1} left the game`);
          if (st.phase === "busy") error = "This game is already under way. Ask the host to start a new one.";
          if (st.phase === "host-left") { linkGone = true; linkSaves?.stop(); }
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
    watchSig = signaling(null, (from, data) => {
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

  // ------------------------------------------------------------ ambient glow
  // The bars beside the picture are filled with a soft, dim glow of the game
  // itself (like a TV's ambient light) instead of black. The game's canvas is
  // captured as a stream at 10 fps (works with WebGL without
  // preserveDrawingBuffer), drawn into a 64x36 canvas, blurred and blended with
  // the last frames so it drifts rather than flickers, and the browser stretches
  // that across the screen: a few thousand pixels a frame, nothing for a tablet.
  // Not with a console border, the watch page's TV, the 3D view, a link cable
  // pair or a stretched picture, nor when the bars are only a sliver.
  const AMB_W = 64, AMB_H = 36;
  let ambientEl = $state();
  let showAmbient = $derived(started && curVideo.ambient !== false && !shell && !watchMode && !show3d && !linkSide
    && curVideo.aspect !== "full" && box.w > 0 && (vw - box.w > 48 || vh - box.h > 48));
  // (the app's engine draws the game under the page, with no canvas here: the app makes the glow)
  // (showAmbient read first, so the effect runs again when it changes)
  $effect(() => { const on = showAmbient; if (nativeLayer) emu?.setAmbient?.(on); });
  $effect(() => {
    const out = ambientEl;
    if (!showAmbient || !out || nativeLayer) return;
    const cv = document.querySelector("#game canvas");
    if (!cv?.captureStream) return;
    let stream, video, alive = true, timer = 0;
    try {
      stream = cv.captureStream(10);
      video = Object.assign(document.createElement("video"), { muted: true, playsInline: true, srcObject: stream });
      video.play().catch(() => {});
    } catch { return; }
    const g = out.getContext("2d");
    g.fillStyle = "#000"; g.fillRect(0, 0, AMB_W, AMB_H);
    if ("filter" in g) g.filter = "blur(2px) saturate(1.5) brightness(1.15)";   // a touch more color: the glow is shown dimmed
    const draw = () => {
      if (!alive) return;
      if (!document.hidden && video.readyState >= 2 && video.videoWidth) {
        g.globalAlpha = 0.35;     // blend into the last frames: no flicker on flashes and cuts
        g.drawImage(video, -6, -4, AMB_W + 12, AMB_H + 8);
      }
      timer = setTimeout(draw, 100);
    };
    draw();
    return () => { alive = false; clearTimeout(timer); stream?.getTracks().forEach((t) => t.stop()); if (video) video.srcObject = null; };
  });

  // ------------------------------------------------------------ layout / aspect
  function layout() {
    shell = null;
    if (!emu?.gameManager || !started) { box = { w: vw, h: vh }; return; }
    const S0 = bySystem(SHELLS, cfg?.system?.id);
    const S = portrait && S0?.portrait ? S0.portrait : S0;
    const src = shellSrc(S);
    const useShell = src && curVideo.border && !linkSide && !watchMode && !showTouch;   // on-screen controls: the game gets the whole screen
    syncScreenGap(useShell ? S : null);
    if (useShell) { layoutShell(S); return; }
    const v = { ...prefs.video, ...pick(sysPrefs, ["aspect", "integer"]) };
    let ar;
    const gm = emu.gameManager;
    // a core reporting no aspect (0, e.g. DeSmuME) means its picture's own width/height
    const dw = gm.getVideoDimensions("width"), dh = gm.getVideoDimensions("height");
    const coreAr = gm.getVideoDimensions("aspect") || (dw > 0 && dh > 0 ? dw / dh : 4 / 3);
    if (linkSide) ar = (2 * LINK_SCREEN.w) / LINK_SCREEN.h;      // two screens wide (the core says so a frame later)
    else if (v.aspect === "4:3") ar = 4 / 3;
    else if (v.aspect === "16:9") ar = 16 / 9;
    else if (v.aspect === "full") ar = vw / vh;
    else ar = coreAr;
    // portrait with on-screen controls: the game takes the top, the controls the bottom
    // landscape with on-screen controls: the picture takes the full height; Start and
    // Select sit above the pads (TouchPad), and the translucent pads may cover the
    // picture's outer edge rather than shrink it. Only very wide pictures are held
    // back from the thumb areas (same unit as TouchPad's --u).
    const touchLand = showTouch && !touchPortrait;
    const u = Math.min(70, Math.max(42, Math.min(vw, vh) * 0.15));
    const availW = touchLand ? Math.max(vw * 0.55, vw - 2 * (u * 1.7 + 14)) : vw;
    const availH = touchPortrait ? Math.max(vh * 0.4, vh - Math.max(vw * 0.95, vh * 0.42)) : vh;
    let w = availW, h = availW / ar;
    if (h > availH) { h = availH; w = availH * ar; }
    // LCD-grid shaders need a whole-number scale or the grid beats unevenly (touch screens
    // get the anti-aliased grid instead, so handhelds fill the phone)
    // (not for spectators: the picture fills the watch page's CRT)
    if ((v.integer || (GRID_SHADERS.includes(curVideo.shader) && !touchDevice)) && (v.aspect !== "full" || linkSide) && !watchMode) {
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
  async function orientWonderSwan(gm) {
    let vertical = false;
    try {
      // (the desktop app's engine reads the cartridge's last bytes itself)
      const rom = emu.readRomTail ? await emu.readRomTail(16)
        : gm.FS.readFile(emu.fileName.startsWith("/") ? emu.fileName : "/" + emu.fileName);
      vertical = (rom[rom.length - 4] & 1) === 1;
    } catch (e) { console.warn("[wswan] couldn't read the cartridge flags", e); }
    if (!(sysPrefs.coreOptions || {}).wswan_rotate_display) gm.setVariable("wswan_rotate_display", vertical ? "portrait" : "landscape");
    if (portrait !== vertical) { portrait = vertical; layout(); }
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
  /** Where the other player's small screen goes: beside the picture when there is room
   *  (bottom right, above the on-screen buttons), else over its top right corner. */
  let cornerStyle = $derived.by(() => {
    const right = shell ? shell.hole.x + shell.hole.w :      // (over the console's plastic, not its screen)
      (vw + box.w) / 2;
    const room = vw - right - 32;
    if (!showTouch && room >= 160) {
      const w = Math.min(room, Math.round(vw * 0.26), 480);
      return `right:1rem;bottom:4.5rem;width:${w}px;height:${Math.round((w * LINK_SCREEN.h) / LINK_SCREEN.w)}px`;
    }
    const x = box.x ?? (vw - box.w) / 2, y = box.y ?? (vh - box.h) / 2, w = Math.round(box.w * 0.3);
    return `left:${Math.round(x + box.w - w - 8)}px;top:${Math.round(y + 8)}px;width:${w}px;height:${Math.round((w * LINK_SCREEN.h) / LINK_SCREEN.w)}px`;
  });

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
    if (emu?.controls && pads.length) {   // another kind of controller took a player's place
      const now = readStyles();
      if (now.join() !== playerStyles.join()) { playerStyles = now; applyControls(); }
    }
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

    // full controller guide: hold the back button for a second to go back
    const back = pads.some(backHeld);
    if (guideRelease && !back) guideRelease = false;
    if (menu && panel === "guide") {
      guideHold = back ? Math.min(1, guideHold + 16 / 900) : 0;
      if (guideHold >= 1) { guideHold = 0; guideRelease = true; goBack(); }
    } else if (guideHold) guideHold = 0;

    // fast-forward and rewind hotkeys (only while playing)
    const live = started && !menu;
    const ffHit = live && hotkeyHeld(prefs?.input.ffKey, pads, busyLR, combo);
    if (linkMode) {
      if (ffHit && !ffHeld) showLinkView();
    } else if (prefs?.input.ffMode === "hold") {
      if (ffHit !== ffHeld) setFF(ffHit, true);
    } else if (ffHit && !ffHeld) {
      setFF(!ff);
    }
    ffHeld = ffHit;
    // no rewind here and the button is the game's: don't say so at every press
    const rwHit = live && hotkeyHeld(prefs?.input.rwKey, pads, busyLR)
      && (rewindAllowed() || !hotkeyClash(prefs.input.rwKey));
    if (rwHit !== rwPadHeld) { rwPadHeld = rwHit; setRewind(rwHit || rwKeyHeld); }
  }
  let ffHeld = false;
  let rwPadHeld = false, rwKeyHeld = false, spaceHeld = false;

  function onKey(e) {
    // game keys pressed while playing (or testing in the guide): show the keyboard
    if ((!menu || panel === "guide") && GAME_KEYS.has(KEYNAMES[e.key] || e.key.toLowerCase())) lastInput = "keyboard";
    if (e.key === "F2") { e.preventDefault(); toggleStats(); return; }
    if (e.key === "F4" && linkMode && !e.altKey) { e.preventDefault(); if (!e.repeat) showLinkView(); return; }
    if (e.key === "F4" && has3d && !e.altKey) { e.preventDefault(); if (!e.repeat) toggle3d(); return; }
    if (e.key === "F6" && hasText) { e.preventDefault(); if (!e.repeat) toggleText(); return; }
    if (e.key === "F3" && hasShell && !linkSide) { e.preventDefault(); toggleBorder(); return; }
    // RetroArch's keys: Space fast forward (toggle or hold, as set), Backspace rewind (hold).
    // Not on a computer that takes the keyboard (Amstrad CPC): there they're its own keys.
    if (!menu && started && (e.key === " " || e.key === "Backspace") && !emu?.defaultCoreOpts?.useKeyboard && !e.target?.closest?.("input, textarea, select")) {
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
    if (bench) return;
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
    // (a link game stores both players' saves together: linkSave.js)
    if ((syncMode && !isLobbyHost) || linkMode || watchMode || dropLocalSave || relayMode || bench) return;
    if (!started || !emu?.gameManager) return;
    try {
      // (PSP: memory-stick folders, packed by the page in the browser and by the app's engine natively)
      const data = cfg.psp_disc_id && engineKind !== "native" ? packSaves(emu.gameManager.FS, cfg.psp_disc_id) : await emu.gameManager.getSaveFile(true);
      if (!data || !data.length) return;
      // the cartridge's clock too, but not from a multiplayer game: that one runs on made-up time
      const rtc = isGB && !syncMode ? await readRtc(emu.gameManager.Module) : 0;
      const h = fnv(data) + (rtc ? `:${rtc}` : "");
      if (h === lastSaveHash) return;
      const r = await api.put(`/api/games/${gameId}/save`, data, { headers: {
        ...(rtc ? { "X-Save-Rtc": String(rtc) } : {}),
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
    if (watchMode || (syncMode && !isLobbyHost) || linkMode || relayMode) return;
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
      const state = await emu.gameManager.getState();
      await api.put(`/api/games/${gameId}/states/${slot}`, new Uint8Array(state), { headers: { "Content-Type": "application/octet-stream",
        ...(engineKind === "native" ? { "X-State-Engine": "native" } : {}) } });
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
  /** A state made by the other engine (the desktop app's or the browser's) where their states don't load in each other. */
  let engineKind = $state("web");
  const otherEngine = (st) => !!st && cfg.state_portable === false && cfg.state_shared !== true && !cfg.desktop && (st.engine === "native") !== (engineKind === "native");

  async function loadState(slot, silent = false) {
    if (oldCore(slotInfo(slot) || cfg.states?.find((s) => s.slot === slot))) {
      flash("This save state is from an earlier emulator for this system and can't be loaded. In-game saves carry over.");
      return;
    }
    if (otherEngine(slotInfo(slot) || cfg.states?.find((s) => s.slot === slot))) {
      flash(engineKind === "native"
        ? "This save state was made in a web browser. Continue it there."
        : "This save state was made in the RcadeStation desktop app. Continue it there.", 6000);
      return;
    }
    busy = "Loading…";
    try {
      const r = await api.get(`/api/games/${gameId}/states/${slot}`, { raw: true });
      await emu.gameManager.loadState(new Uint8Array(await r.arrayBuffer()));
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
    if (bootTest || bench || watchMode || showTouch || prefs.ui.seenGuides?.[sid]) return;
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
      await emu.gameManager.loadState(new Uint8Array(await r.arrayBuffer()));
      if (syncConn?.solo) setTimeout(() => syncConn?.resyncSpectators(), 400);
    } catch (e) {
      flash("Couldn't load the session's progress: " + e.message, 6000);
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
    await api.put(`${base}/state`, new Uint8Array(await gm.getState()), { headers: { ...bin, ...(engineKind === "native" ? { "X-State-Engine": "native" } : {}) } });
    try {
      // (await: the desktop app's engine hands its save over asynchronously)
      const data = cfg.psp_disc_id && engineKind !== "native" ? packSaves(gm.FS, cfg.psp_disc_id) : await gm.getSaveFile(true);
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
  // ------------------------------------------------------------ 3D view (NES, see nes3d.js)
  let has3d = $state(false);
  let canvas3d = $state(null);
  let scene3d = null;
  // Hardcore achievements: no 3D view (it shows more than the game does). Achievements
  // can't unlock in RcadeStation yet; when they can, this becomes
  // "achievements are active in this session && prefs.ra.hardcore".
  const hardcoreActive = false;
  let show3d = $derived(has3d && started && !!sysPrefs.view3d && !hardcoreActive);
  const key3d = `rcade.3d.${gameId}`;      // what the view learned about this game's tiles
  function keep3d() {
    if (!scene3d) return;
    try { localStorage.setItem(key3d, JSON.stringify(scene3d.learned())); } catch {}
  }
  $effect(() => {
    const canvas = show3d && canvas3d;
    if (!canvas) return;
    return untrack(() => {
      let learned = null;
      try { learned = JSON.parse(localStorage.getItem(key3d) || "null"); } catch {}
      try {
        scene3d = new Nes3D(emu.gameManager.Module, canvas, { learned, camera: sysPrefs.camera3d, sway: sysPrefs.sway3d !== false, far: far3d(), side: /platform|side.?scroll|run.?(and|&|n'?).?gun/i.test(cfg?.game?.genre || ""),
          brawler: /beat.?em.?up|brawler/i.test(cfg?.game?.genre || ""),
          overhead: /role|rpg|adventure/i.test(cfg?.game?.genre || ""), ground: sysPrefs.ground3d?.[gameId] || "auto", touch: touchDevice });
      } catch (e) {
        console.warn("[3d]", e);
        has3d = false;
        flash("This browser can't show the 3D view (it needs WebGL 2)");
        return;
      }
      const t = setInterval(keep3d, 20000);
      window.addEventListener("pagehide", keep3d);
      return () => { clearInterval(t); window.removeEventListener("pagehide", keep3d); keep3d(); scene3d.destroy(); scene3d = null; };
    });
  });
  // draw distance (the level passed, laid out around the screen): single player only
  const far3d = () => sysPrefs.far3d !== false && !syncMode;
  function set3d(key, val) {
    sysPrefs[key] = val;
    saveSysPrefs();
    if (key === "camera3d") scene3d?.setCamera(val);
    if (key === "sway3d" && scene3d) scene3d.opts.sway = val;
    if (key === "far3d") scene3d?.setFar(far3d());
    if (key === "ground3d") scene3d?.setGround(val[gameId] || "auto");
  }
  function toggle3d() {
    if (!has3d) return;
    if (hardcoreActive) { flash("The 3D view is off in hardcore mode"); return; }
    set3d("view3d", !sysPrefs.view3d);
    flash(sysPrefs.view3d ? "3D view on · drag or use the right stick to look around · F4 to go back" : "3D view off");
  }
  // drag to look around, wheel to zoom, double-click to go back to the start
  const drag3d = new Map();
  function down3d(e) { e.preventDefault(); drag3d.set(e.pointerId, e); e.currentTarget.setPointerCapture?.(e.pointerId); }
  function move3d(e) {
    const a = drag3d.get(e.pointerId);
    if (!a || !scene3d) return;
    if (drag3d.size === 2) {         // two fingers: pinch to zoom
      const o = [...drag3d.values()].find((x) => x.pointerId !== e.pointerId), d = (p) => Math.hypot(p.clientX - o.clientX, p.clientY - o.clientY);
      scene3d.zoomBy(d(e) / Math.max(1, d(a)));
    } else scene3d.turn(-(e.clientX - a.clientX) * 0.002, (e.clientY - a.clientY) * 0.002);
    drag3d.set(e.pointerId, e);
  }
  function up3d(e) { drag3d.delete(e.pointerId); }

  // ------------------------------------------------------------ live translation (NES, see nestext.js)
  let hasText = $state(false);
  let screenMode = $state(false);      // not the Famicom: the screen's text is read by the server's OCR (screentext.js)
  const JAPANESE = /japan|\(j\)|\bjp\b/i;
  let regionUnknown = $state(false);
  // on for every game of the system, or (region unknown) for this game only
  let textOn = $derived(regionUnknown && screenMode ? textTrial || !!sysPrefs.translateGames?.[gameId] : !!sysPrefs.translate);
  let textHeld = false;               // the game paused for fast text's English (screentext.js hold)
  let canvasText = $state(null);
  let reader = null;
  let screenText = $state.raw(null);   // the screen reader (screentext.js), to tint its English for the shader
  let textInfo = $state(null);
  const learnedTiles = $derived(new Set(textInfo?.table?.auto || []));   // learned by the player, not checked by an admin         // { table, service, can_teach } from the server
  let textCaption = $state("");
  let textUnknown = $state(0);         // letters on screen nobody has taught yet
  let teach = $state(null);            // teaching the letters: { drag, rect, tiles, edits }
  let showText = $derived(hasText && started && textOn && !show3d && !hardcoreActive);
  async function loadTextInfo() {
    if (textInfo) return textInfo;
    try { textInfo = await api.get(`/api/games/${gameId}/text-table`); } catch (e) { flash(e.message, 4000); }
    return textInfo;
  }
  // a translation report (textlog.py): the game's picture and what the reader saw. Sent on its
  // own when Japanese stays untranslated, or when the player presses Report
  const shotNow = () => Promise.race([emu.gameManager.screenshot(), new Promise((r) => setTimeout(() => r(null), 800))]);
  const toB64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000)); return btoa(s); };
  // what the player sees, for a report: the game's picture now with the English laid on it as
  // drawn (over: the reader's layer, the picture's size) and the subtitle bar under it, as big
  // against the picture as on their screen. Size and placement problems show in it.
  async function seenNow(over) {
    const shot = await shotNow();
    if (!shot) return "";
    const pic = await createImageBitmap(new Blob([shot], { type: "image/png" }));
    const capEl = document.querySelector(".textcaption"), cap = textCaption && capEl;
    const sc = cap && textRect?.w ? pic.width / textRect.w : 1;
    const capPx = cap ? parseFloat(getComputedStyle(capEl).fontSize) * sc : 0;
    const capLines = cap ? textCaption.split("\n") : [];
    const c = document.createElement("canvas");
    c.width = pic.width; c.height = pic.height + (cap ? Math.ceil(capEl.getBoundingClientRect().height * sc) : 0);
    const g = c.getContext("2d");
    g.imageSmoothingEnabled = false;
    g.drawImage(pic, 0, 0);
    if (over) g.drawImage(over, 0, 0, over.width, over.height, 0, 0, pic.width, pic.height);
    if (cap) {
      g.fillStyle = "rgba(0,0,0,0.75)"; g.fillRect(0, pic.height, c.width, c.height - pic.height);
      g.fillStyle = "#fff"; g.font = `${capPx}px ${getComputedStyle(capEl).fontFamily}`; g.textBaseline = "top";
      capLines.forEach((l, i) => g.fillText(l, 4, pic.height + 2 + i * capPx * 1.25, c.width - 8));
    }
    const blob = await new Promise((r) => c.toBlob(r, "image/png"));
    return blob ? toB64(new Uint8Array(await blob.arrayBuffer())) : "";
  }
  async function sendTextReport(kind, reason, png, detail, over) {
    try {
      if (!png) png = await shotNow();
      const b = png ? toB64(png) : "";
      let seen = "";
      if (kind === "user") {
        try { seen = await seenNow(over); } catch {}
        const capEl = document.querySelector(".textcaption");
        detail = { ...(detail || {}), screen: { picture: textRect, dpr: window.devicePixelRatio || 1,
          caption: capEl ? { font: getComputedStyle(capEl).fontSize, rect: capEl.getBoundingClientRect().toJSON() } : null } };
      }
      const r = await api.post(`/api/games/${gameId}/text-report`, { kind, reason, png: b, seen, detail: JSON.parse(JSON.stringify(detail || {})) });
      return r?.ok;
    } catch { return false; }
  }
  async function reportText() {
    const r = screenText || reader;
    if (!r) return;
    const snap = r.snapshot();
    flash((await sendTextReport("user", "player", snap.png, snap.detail, snap.over)) ? "Thanks! The screen and what was read were sent, to fix the translation" : "The report didn't go through: try again in a few seconds", 5000);
  }
  // any other system: the screen read whole by the server, once it holds still
  $effect(() => {
    const canvas = showText && screenMode && canvasText;
    if (!canvas) return;
    let warned = false;
    const b64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000)); return btoa(s); };
    const r = new ScreenText(emu.gameManager, canvas, {
      // (a game played on its side, the WonderSwan's vertical ones: turned as it's shown)
      read: async (png) => api.post(`/api/games/${gameId}/ocr-screen`, { png: b64(await upright(png)) }),
      translate: async (text, menu, before = "") => (await api.post(`/api/games/${gameId}/translate`, { text, menu: !!menu, options: Array.isArray(menu) ? menu.slice(0, 12) : [], ocr: true, before })).text,
      report: bootTest && !textTrial ? null : (why, png, detail) => sendTextReport("auto", why, png, detail),
      // fast text: the game waits for a line's English (not while the menu has it paused)
      hold: (on) => { if (menu) { textHeld = false; return; } if (on !== textHeld) { textHeld = on; pauseEmu(on); } },
      onChange: (e, what) => {
        textCaption = r.caption;
        if (what === "catch-up") flash("Fast text · the game waits a moment for each new line's English", 5000);
        if (e && !warned) { warned = true; flash(e.message || "The translation didn't come through", 6000); }
      },
    });
    if (bootTest || qs.has("textdebug")) window.__rcadeScreen = r;   // (textdebug: the reader, for looking into it)
    r.subtitles = untrack(() => sysPrefs.textStyle) === "subtitles";
    screenText = r;
    return () => { r.destroy(); textCaption = ""; screenText = null; };
  });
  // the English is drawn over the picture, where the shader can't reach: with a Game Boy
  // shader on, it's drawn in that shader's greens
  $effect(() => {
    const st = screenText, shader = curVideo?.shader;
    if (!st) return;
    st.tint = gbTint(shader);
    st.draw();
  });
  $effect(() => {
    const canvas = showText && !screenMode && canvasText;
    if (!canvas) return;
    let warned = false;
    const r = reader = new NesText(emu.gameManager.Module, canvas, {
      table: untrack(() => textInfo?.table),
      translate: async (text, menu) => (await api.post(`/api/games/${gameId}/translate`, { text, menu: !!menu, options: Array.isArray(menu) ? menu.slice(0, 12) : [] })).text,
      report: bootTest && !textTrial ? null : (why, png, detail) => sendTextReport("auto", why, png, detail),
      onChange: (e) => {
        textCaption = r.caption;
        textUnknown = r.unknown || 0;
        if (e && !warned) { warned = true; flash(e.message || "The translation didn't come through", 6000); }
      },
    });
    if (bootTest) window.__rcadeText = r;     // the nightly boot tests look at what it read
    r.subtitles = untrack(() => sysPrefs.textStyle) === "subtitles";
    // the game's letters, learned from its own font: when nothing is known yet, or a box has letters nobody named
    // Looking for the font scans the emulator's memory (a tenth of a second or more): rarely, and
    // less and less often while it finds nothing, so a game never stutters for it.
    const LETTER = /^[\u3041-\u3096\u30a1-\u30f60-9A-Zー、。「」!?・゛゜]$/u;
    let wait = 0, gap = 3, busy = false, lastPost = 0, pending = {}, ocrRest = 0;
    const keep = (found, ocr) => {                  // what was found joins the table here and on the server
      const t = textInfo?.table || { tiles: {} }, auto = new Set(t.auto || []), tiles = { ...t.tiles };
      for (const [k, v] of Object.entries(found)) {
        if (!LETTER.test(v)) { delete found[k]; continue; }       // (what the server takes: kana, A-Z, 0-9, marks)
        if (!(k in tiles) || (ocr && auto.has(k))) { tiles[k] = v; auto.add(k); }   // a taught letter always wins
      }
      textInfo = { ...textInfo, table: { ...t, tiles, auto: [...auto] } };
      Object.assign(pending, found);
    };
    const post = (ocr) => {
      if (!Object.keys(pending).length || Date.now() - lastPost < 3500) return;
      lastPost = Date.now();
      api.post(`/api/games/${gameId}/text-table/learned`, { tiles: pending, ocr }).catch(() => {});
      pending = {};
    };
    let ticks = 0;
    const learner = setInterval(async () => {
      if (busy) return;
      ticks++;
      const fromPicker = r.takePicker();             // letters named by their place in a name-entry picker
      if (fromPicker) { keep(fromPicker, true); post(true); }
      if (textInfo?.ocr) {
        // the server reads each line with a letter nobody named from its picture (OCR), once:
        // nothing is searched in the emulator's memory, so the game never stutters for it
        post(true);
        // a quarter second after a line appears, all its box's lines at once (the server reads one in ~0.1 s)
        // (the server takes so many lines a minute: one it turned away, or that didn't get through,
        // is asked again after a pause, not given up on; only a line it couldn't read is)
        if (Date.now() < ocrRest) return;
        const lines = r.ocrLines().slice(0, 6);
        if (!lines.length) return;
        busy = true;
        const found = {};
        await Promise.all(lines.map(async (l) => {
          let bin = "";
          for (const v of l.ink) bin += v ? "\x01" : "\x00";
          let res = null;
          try { res = await api.post(`/api/games/${gameId}/ocr`, { w: l.w, h: l.h, ink: btoa(bin) }); }
          catch (e) {
            if (e?.status === 429 || !e?.status || e.status >= 502) { ocrRest = Date.now() + (e?.status === 429 ? 15000 : 5000); return; }
          }
          if (res?.readings) Object.assign(found, r.ocrName(l, res.readings));
          else r.ocrAsked.add(l.id);
        }));
        busy = false;
        if (Object.keys(found).length) { keep(found, true); post(true); }
        return;
      }
      if (ticks % 4) return;                // the font search below keeps its pace of once a second
      if (--wait > 0) return;
      // no OCR on this server: the letters are learned from the game's own font in memory, rarely,
      // and less and less often while it finds nothing
      const known = Object.keys(textInfo?.table?.tiles || {}).length;
      if (known >= 40 && !r.unknown) return;
      busy = true;
      const found = await r.learn().catch(() => null);
      busy = false;
      wait = gap;
      if (!found) { if (r.learnTried) gap = Math.min(gap * 2, 30); return; }
      gap = 3;
      keep(found, false);
      post(false);
    }, 250);
    return () => { clearInterval(learner); r.destroy(); if (reader === r) reader = null; textCaption = ""; textUnknown = 0; };
  });
  $effect(() => { const t = textInfo?.table; untrack(() => reader?.setTable(t)); });
  // the overlay sits exactly on the game's picture (the box can be larger: the picture is centered in it)
  let textRect = $state(null);
  $effect(() => {
    if (!showText) return;
    // (the desktop app's engine draws the picture to fill #game exactly, under the page)
    const el = document.querySelector("#game canvas") || (emu?.native ? document.querySelector("#game") : null);
    if (!el) return;
    const fit = () => { const r = el.getBoundingClientRect(); textRect = { x: r.left, y: r.top, w: r.width, h: r.height }; };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    addEventListener("resize", fit);
    const t = setInterval(fit, 1000);     // moved without changing size (a border turned on)
    return () => { ro.disconnect(); removeEventListener("resize", fit); clearInterval(t); };
  });
  /** Replace the Japanese with English (in the game's pixels), or keep it and show the English as subtitles. */
  function setTextStyle(style) {
    sysPrefs.textStyle = style;
    saveSysPrefs();
    for (const r of [reader, screenText]) if (r) { r.subtitles = style === "subtitles"; r.draw(); }
  }
  async function toggleText() {
    if (!hasText) return;
    if (hardcoreActive) { flash("Translation is off in hardcore mode"); return; }
    const on = !textOn;
    if (on && !(await loadTextInfo())) return;
    if (regionUnknown && screenMode) sysPrefs.translateGames = { ...(sysPrefs.translateGames || {}), [gameId]: on };
    else sysPrefs.translate = on;
    saveSysPrefs();
    if (!on) { flash("Translation off"); return; }
    if (show3d) flash("Translation shows once the 3D view is off (F4)", 4000);
    else if (screenMode) flash(textInfo.service === "off" ? "Translation on · only lines already translated show: no translation service is set up" : "Translation on (beta) · English appears once the text holds still · F6 to turn off", 5000);
    else if (!textInfo.table) flash("Translation on (beta) · learning this game's letters from its font: the first box of text may take a moment", 6000);
    else if (textInfo.service === "off") flash("Translation on · only lines already translated show: no translation service is set up", 6000);
    else flash("Translation on (beta) · English appears once a box of text is finished · F6 to turn off", 4000);
  }

  // teaching the letters: drag a box around some text, then say what each tile is
  function teachStart() {
    if (!reader) return;
    menu = false;
    teach = { drag: null, rect: null, tiles: [], edits: {}, sheet: null, sel: -1 };
  }
  function nesAt(e) {
    const r = canvasText.getBoundingClientRect(), [cx0, cy0] = reader.crop;
    return [Math.floor(((e.clientX - r.left) / r.width) * canvasText.width) + cx0, Math.floor(((e.clientY - r.top) / r.height) * canvasText.height) + cy0];
  }
  function teachDown(e) { if (!teach || teach.rect || teach.sheet) return; e.preventDefault(); teach.drag = { a: nesAt(e), b: nesAt(e) }; e.currentTarget.setPointerCapture?.(e.pointerId); }
  function teachMove(e) { if (teach?.drag) teach.drag.b = nesAt(e); }
  function teachUp() {
    if (!teach?.drag) return;
    const { a, b } = teach.drag;
    teach.drag = null;
    const rect = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    if (rect[2] - rect[0] < 6 || rect[3] - rect[1] < 6) return;
    const tiles = reader.tilesIn(...rect);
    if (!tiles.length) { flash("No tiles there: drag across the text itself"); return; }
    // the commonest tile in a text box is nearly always the empty one
    const blank = tiles.reduce((m, t) => (t.count > m.count ? t : m), tiles[0]);
    teach.edits = Object.fromEntries(tiles.map((t) => [t.key, t.char ?? (t === blank && !blank.char ? " " : null)]));   // null: not taught
    teach.rect = rect;
    teach.tiles = tiles;
  }
  async function teachSave() {
    const tiles = { ...(textInfo?.table?.tiles || {}) }, auto = new Set(textInfo?.table?.auto || []);
    for (const [k, v] of Object.entries(teach.edits)) {
      if (v !== tiles[k] || v === null) auto.delete(k);        // an admin set it: checked
      if (v != null) tiles[k] = v; else delete tiles[k];        // "": not text
    }
    try {
      await api.put(`/api/games/${gameId}/text-table`, { tiles, auto: [...auto] });
      textInfo = { ...textInfo, table: { tiles, auto: [...auto] } };
      flash(`Letters saved (${Object.keys(tiles).length} known)`);
      teach = null;
    } catch (e) { flash(e.message, 5000); }
  }
  // the dragged box on screen (CSS pixels)
  function teachRect({ a, b }) {
    const r = canvasText.getBoundingClientRect(), sx = r.width / canvasText.width, sy = r.height / canvasText.height, [cx0, cy0] = reader.crop;
    return { x: r.left + (Math.min(a[0], b[0]) - cx0) * sx, y: r.top + (Math.min(a[1], b[1]) - cy0) * sy, w: Math.abs(a[0] - b[0]) * sx, h: Math.abs(a[1] - b[1]) * sy };
  }
  // the whole font at once: found in the emulator's memory, in alphabet order
  function teachSheet() {
    const sheet = reader?.fontSheet() || [];
    if (!sheet.length) { flash("Couldn't find the game's letters in memory: drag a box around some text instead", 5000); return; }
    teach.edits = { ...Object.fromEntries(sheet.map((t) => [t.key, t.char ?? null])), ...teach.edits };
    teach.sheet = sheet;
    teach.sel = sheet.findIndex((t) => t.char == null);
    teach.rect = null;
  }
  // type a row of the alphabet from the chosen tile on: あいうえお fills five tiles in a row
  function teachType(e) {
    const str = [...e.currentTarget.value.replace(/\s/g, "")];
    if (!str.length || teach.sel < 0) return;
    let i = teach.sel;
    for (const ch of str) { if (i >= teach.sheet.length) break; teach.edits[teach.sheet[i].key] = ch; i++; }
    teach.sel = Math.min(i, teach.sheet.length - 1);
    e.currentTarget.value = "";
  }
  const TEACH_KEYS = [[" ", "Blank"], ["゛", "゛ mark"], ["゜", "゜ mark"], ["", "Not text"]];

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
    if (key === "shader") emu.enableShader(curVideo.shader);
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
    // the watch page's CRT (and the CRT View) covers this player's own bar: it shows its own copy
    if (watchMode || crtCapable) post("rcade:hud", { volume: prefs?.audio?.volume ?? 1 });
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
    if (on && (syncMode || watchMode)) return;   // the keyboard, the controller and the menu all come through here
    ff = on;
    if (syncConn?.solo) syncConn.setSpeed(on ? ffRatio() : 1);   // step mode: our own clock runs faster
    else emu.gameManager.toggleFastForward(on ? 1 : 0);
    if (!quiet) flash(on ? "⏩ Fast forward on" : "Fast forward off");
  }
  function toggleFF() { if (!syncMode && !watchMode) setFF(!ff); }
  /** Rewind can run here at all: a light system, playing alone (a sync game or a
   *  spectator's copy would fall out of step). */
  function rewindAllowed() {
    return rewindSystem(cfg?.system?.id) && !syncMode && !watchMode;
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
  /** A hotkey that works differently here than its buttons say (M30 triggers, N64 Z): named in words. */
  const hkSpecial = (id) => (padStyle === "m30" && (id === "lt" || id === "rt")) || combo.includes(id);
  /** A single button picked as a hotkey that this system's player 1 also uses. */
  function hotkeyClash(id) {
    id = hotkeyOn(id, playerStyles[0], busyLR);
    if (!id || id.includes("+")) return "";
    const map = playerMapping(prefs.input, ctl, 0, playerStyles[0], cfg.system.id);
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
    const k = remapKey(remapPlayer, playerStyles[remapPlayer]);
    if (remapScope === "game") ((((sysPrefs.gameControls ||= {})[gameId] ||= {})[k] ||= {})[i] = label);
    else (((sysPrefs.controls ||= {})[k] ||= {})[i] = label);
    saveSysPrefs();
    applyControls();
  }
  function resetRemap() {
    const k = remapKey(remapPlayer, playerStyles[remapPlayer]);
    if (remapScope === "game") {
      delete sysPrefs.gameControls?.[gameId]?.[k];
      if (sysPrefs.gameControls?.[gameId] && !Object.keys(sysPrefs.gameControls[gameId]).length) delete sysPrefs.gameControls[gameId];
    } else if (sysPrefs.controls) delete sysPrefs.controls[k];
    saveSysPrefs();
    applyControls();
  }
  function applyControls() {
    readHotkeyUse();
    const built = buildControls(prefs.input, ctl, playerStyles, cfg.system.id);
    for (const p of Object.keys(built)) emu.controls[p] = built[p];
    try { emu.checkGamepadInputs?.(); } catch {}
  }
  // a Disk System game's "discs" are the sides of its disks: the game asks for them as A and B
  const discName = (i) => cfg.system.id !== "fds" ? `Disc ${i + 1}`
    : discs.count <= 2 ? `Side ${"AB"[i] ?? i + 1}` : `Disk ${(i >> 1) + 1} side ${"AB"[i & 1]}`;
  // ------------------------------------------------------------ Disk System sides
  // The core turns the disk over with its L button (cores/patches/fceumm.py): the disk comes
  // out, and the next side goes in a second later. It's pressed like any button, so netplay
  // plays it on every machine. On the Disk System only player 1's L reaches the drive.
  // A game asks for a side in one of two ways, both seen here:
  //  - it waits for the disk to come out, checking the drive as fast as it can (rcadefds_want);
  //  - it checks the drive now and then, as Zelda does all through play (Breeder, Fairytale,
  //    Touma Senki): then the words on the screen tell. When the drive has been quiet for a
  //    second, the text lines on the screen are read (server OCR, each line once) and matched
  //    against SIDE B / Bめん / DISK 2のSIDE A (diskPrompt in nestext.js), which also says
  //    which side it wants.
  let fds = null;
  let diskAsk = $state(false);       // the banner is up
  let diskWant = $state(-1);         // the side asked for, when the screen said (else: the next one)
  let turning = false, checking = false, lastCheck = 0;
  const lineText = new Map();        // a line's picture (id) → what the OCR read
  const canTurn = !watchMode && mySlot === 0;
  function pollDisk() {
    if (!fds || !started) return;
    const side = fds._rcadefds_side();
    if (side !== discs.current) { discs.current = side; diskAsk = false; diskWant = -1; }
    if (!canTurn || turning || discs.count < 2) return;
    const inn = !!fds._rcadefds_inserted(), busy = inn && !!fds._rcadefds_want();
    const quiet = inn && typeof fds._rcadefds_quiet === "function" && fds._rcadefds_quiet() >= 2;
    if (!busy && !quiet) { if (diskAsk) { diskAsk = false; diskWant = -1; } return; }   // the drive is at work, or the disk is out
    if (busy && !diskAsk) diskAsk = true;
    if (!checking && textInfo?.ocr !== false && Date.now() - lastCheck > 4000) { lastCheck = Date.now(); checkScreen(busy); }
  }
  async function checkScreen(busy) {
    checking = true;
    try {
      let found = null;
      for (const l of (await screenLines(fds)).slice(0, 8)) {
        let text = lineText.get(l.id);
        if (text === undefined) {
          let bin = "";
          for (const v of l.ink) bin += v ? "\x01" : "\x00";
          const res = await api.post(`/api/games/${gameId}/ocr`, { w: l.w, h: l.h, ink: btoa(bin) }).catch(() => null);
          if (!res?.readings) continue;                    // asked again next time
          text = res.readings.map((r) => r.text).join("\n");
          if (lineText.size > 400) lineText.clear();
          lineText.set(l.id, text);
        }
        for (const t of text.split("\n")) if ((found = diskPrompt(t))) break;
        if (found) break;
      }
      if (!fds || turning) return;
      let want = -1;
      if (found?.other) want = discs.current ^ 1;
      else if (found) want = (found.disk ? found.disk - 1 : discs.current >> 1) * 2 + found.side;
      if (want >= discs.count || want === discs.current) want = -1;     // the side that's in: not a request
      diskWant = want;
      diskAsk = busy || want >= 0;
    } catch {
    } finally {
      checking = false;
    }
  }
  const diskSteps = $derived(diskWant >= 0 ? (diskWant - discs.current + discs.count) % discs.count : 1);
  async function turnDisk(times = 1) {
    if (!fds || !canTurn || turning || times < 1) return;
    turning = true;
    diskAsk = false;
    diskWant = -1;
    const gm = emu.gameManager, wait = (ms) => new Promise((r) => setTimeout(r, ms));
    if (menu) { closeMenu(); await wait(300); }     // the game must be running to see the press
    for (let t = 0; t < times; t++) {
      gm.simulateInput(0, 10, 1); await wait(120); gm.simulateInput(0, 10, 0);
      await wait(1400);                              // out, then the next side in (60 frames)
    }
    turning = false;
    discs.current = fds._rcadefds_side();
    flash(`${discName(discs.current)} inserted`);
  }
  // the button that turns the disk over, as this player would press it
  const turnKey = $derived.by(() => {
    const c = emu?.controls?.[0]?.[10] || {};
    if (lastInput === "pad") { const b = labelButton(c.value2 || ""); return b ? { pad: b } : null; }
    // EmulatorJS keeps keyboard keys as key codes (81 is Q)
    const v = c.value, CODES = { 9: "Tab", 13: "Enter", 32: "Space", 37: "←", 38: "↑", 39: "→", 40: "↓" };
    const name = typeof v === "number" || /^\d+$/.test(v ?? "") ? (CODES[+v] || ((+v >= 48 && +v <= 90) ? String.fromCharCode(+v) : ""))
      : String(v ?? "").replace(/ arrow$/, "").toUpperCase();
    return name ? { key: name } : null;
  });

  // Favorite from the game menu. The library (the page around this frame) hears
  // of it too, so its stars and Favorites row are right when the player exits.
  let favBusy = false;
  async function toggleFavorite() {
    if (favBusy) return;
    const on = !cfg.game.fav;
    favBusy = true;
    cfg.game.fav = on;
    try {
      await (on ? api.post(`/api/games/${gameId}/favorite`) : api.del(`/api/games/${gameId}/favorite`));
      try { window.parent.dispatchEvent(new CustomEvent("rcade:fav", { detail: { id: gameId, fav: on } })); } catch {}
    } catch {
      cfg.game.fav = !on;
    } finally {
      favBusy = false;
    }
  }

  function setDisc(i) {
    if (fds) { turnDisk((i - discs.current + discs.count) % discs.count); return; }
    emu.gameManager.setCurrentDisk(i);
    discs.current = i;
    flash(`${discName(i)} inserted`);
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
      if (linkSaves && started && !linkGone) {
        busy = "Saving both games…";
        await linkSaves.finish();
        linkSaves.stop();
      }
      await syncSave();
      flushPlaytime();
    } catch {}
    hostConn?.end();
    syncConn?.end();
    watchConn?.end();
    try { watchSig?.close(); } catch {}
    if (emu?.native) await emu.exit();      // the app's engine: end the game (its save is synced above)
    if (relayMode) post("rcade:relay-done", { relay: relayId, msg: relayManual ? "It's still your turn. Come back from the session's page, or hand off the controller from the game menu."
      : relayLeft > 0 ? `Your turn is still running: ${fmtClock(relayLeft)} left. Come back from the session's page.` : "" });
    post("rcade:exit");
    if (window.parent === window) location.href = relayMode ? `/relay/${relayId}` : "/";
  }

  let highlights = $derived(coreOpts.filter((o) => HIGHLIGHTS[o.key]));
  let others = $derived(coreOpts.filter((o) => !HIGHLIGHTS[o.key]));
  // the game's own names for player 1's buttons, as the core describes them (FBNeo: every arcade
  // game's, Street Fighter II's Weak Punch ... Strong Kick), by RetroPad id = the guide's slot.
  // Generic names (Button 1, Fire 2, Start) add nothing and are left out (Discord idea #1)
  let gameButtons = $state(null);
  // the remap list's rows, named the same way (Weak Punch, not Button 1)
  let namedButtons = $derived(!cfg ? [] : buttonsFor(cfg.system.id).map((b) => (gameButtons?.[b.i] ? { ...b, name: gameButtons[b.i] } : b)));
  // the core names its buttons while the game loads, which can be after the start event: ask
  // again for a while (once named, the names stay)
  function pollGameButtons(M, tries = 0) {
    const g = readGameButtons(M);
    if (g) gameButtons = g;
    else if (tries < 20 && cfg?.system?.id === "arcade" && typeof M?._rcade_input_desc === "function") setTimeout(() => pollGameButtons(M, tries + 1), 1000);
  }
  function readGameButtons(M) {
    if (cfg?.system?.id !== "arcade" || typeof M?._rcade_input_desc !== "function") return null;
    const out = {};
    for (const id of [0, 1, 8, 9, 10, 11, 12, 13]) {          // B, Y, A, X, L, R, L2, R2
      const p = M._rcade_input_desc(0, id);
      if (!p) continue;
      const name = M.UTF8ToString(p).replace(/^(P1|Player 1|1P)\s+/i, "").trim();
      if (name && !/^(button|fire|btn)\s*\d+$/i.test(name) && !/^(start|coin|select|service)\b/i.test(name)) out[id] = name;
    }
    return Object.keys(out).length ? out : null;
  }
  let hasShell = $derived(!!shellSrc(bySystem(SHELLS, cfg?.system?.id)) && !watchMode);
  // home consoles, arcade and computers were played on a CRT: those can go on the TV (handhelds
  // have their own screens: the console border instead)
  const HANDHELDS = new Set(["gb", "gbc", "gba", "gg", "ngp", "ngpc", "lynx", "ws", "wsc", "psp", "nds", "vb", "pokemini"]);
  // (not in the app's own engine: the TV is drawn from the game's canvas, and there the game is
  // drawn under the page, with no canvas; the app's CRT shaders do the picture there)
  let crtCapable = $derived(!!cfg?.system?.id && !HANDHELDS.has(cfg.system.id) && !hasShell && !watchMode && !linkMode && !nativeLayer && window.top !== window);
  // The CRT View's TV draws a copy of the game picture over this frame: anything else this
  // player shows (its menu, loading, questions) would be hidden under it. While one is up the
  // host lifts this frame above the TV picture.
  let overlayUp = $derived(!!(menu || error || !started || busy || diskAsk || newerSave || (firstGuide && started)));
  $effect(() => { if (crtCapable) post("rcade:overlay", { on: overlayUp }); });
  // phones and tablets: no console border unless asked for there (too cramped), the LCD shader stays.
  // Their choice is kept apart (borderTouch), since prefs follow the account to the PC too.
  // A green Game Boy next to a Game Boy Color, side by side: the one filter covers both
  // pictures, and the Game Boy's would turn the color game green. Use the plain LCD there.
  const linkVideo = () => (linkSide && linkSystems[0] !== linkSystems[1]
    && SHADERS.find((s) => s.id === (sysPrefs?.shader ?? cfg?.prefs_video?.shader))?.gb ? { shader: "gbc-lcd.glslp" } : {});
  let curVideo = $derived(prefs ? { ...resolveVideo(prefs.video, cfg?.system?.id, sysPrefs, ["shader", "aspect", "smooth", "integer", "border", "ambient"]),
    ...(linkVideo()), ...(touchDevice ? { border: !!sysPrefs.borderTouch } : {}), ...(watchMode ? { shader: watchShader } : {}), ...(bootTest ? { shader: "disabled" } : {}) } : {});
</script>

<svelte:window onpointermove={pokeVol} onpointerdown={pokeVol} />

<div class="stage" class:shelled={!!shell}>
  {#if showAmbient}<canvas class="ambient" width={AMB_W} height={AMB_H} bind:this={ambientEl} aria-hidden="true"></canvas>{/if}
  {#if shell}
    <div class="lcd" aria-hidden="true" style:left={`${shell.hole.x}px`} style:top={`${shell.hole.y}px`}
      style:width={`${shell.hole.w}px`} style:height={`${shell.hole.h}px`} style:background={shell.lcd}
      style:clip-path={nativeLayer ? lcdCutout(shell.hole, box) : null}></div>
  {/if}
  <div class="box" class:placed={shell || box.x != null} style:width={`${box.w || vw}px`} style:height={`${box.h || vh}px`}
    style:left={box.x != null ? `${box.x}px` : null} style:top={box.y != null ? `${box.y}px` : null}>
    <div id="game"></div>
  </div>
  {#if show3d}
    <canvas class="view3d" bind:this={canvas3d} aria-label="3D view of the game"
      style:left={box.x != null ? `${box.x}px` : "0"} style:top={box.x != null ? `${box.y}px` : "0"}
      style:width={box.x != null ? `${box.w}px` : "100vw"} style:height={box.x != null ? `${box.h}px` : "100vh"}
      onpointerdown={down3d} onpointermove={move3d} onpointerup={up3d} onpointercancel={up3d}
      onwheel={(e) => scene3d?.zoomBy(Math.exp(-e.deltaY * 0.001))} ondblclick={() => scene3d?.reset()}></canvas>
  {/if}
  {#if showText}
    {@const bx = textRect || { x: 0, y: 0, w: 0, h: 0 }}
    <canvas class="viewtext" class:teaching={teach && !teach.rect && !teach.sheet} bind:this={canvasText} aria-hidden="true"
      style:left={`${bx.x}px`} style:top={`${bx.y}px`} style:width={`${bx.w}px`} style:height={`${bx.h}px`}
      onpointerdown={teachDown} onpointermove={teachMove} onpointerup={teachUp} onpointercancel={teachUp}></canvas>
    {#if teach?.drag && canvasText}
      {@const d = teachRect(teach.drag)}
      <div class="teachbox" style:left={`${d.x}px`} style:top={`${d.y}px`} style:width={`${d.w}px`} style:height={`${d.h}px`}></div>
    {/if}
    {#if textUnknown && textInfo?.can_teach && !teach}
      <button class="untaught" style:left={`${bx.x + 8}px`} style:top={`${bx.y + 8}px`} onclick={teachStart}>Letters not taught yet: this box stays in Japanese · Teach</button>
    {/if}
    {#if textCaption}<div class="textcaption" style:left={`${bx.x}px`} style:width={`${bx.w}px`} style:top={`${bx.y + bx.h}px`}>{textCaption}</div>{/if}
    {#if teach}
      <div class="teach" role="dialog" aria-label="Teach the letters">
        {#if !teach.rect && !teach.sheet}
          <div class="th"><b>Teach the letters</b><button class="btn sm" onclick={() => (teach = null)}>Cancel</button></div>
          <p class="muted">Pause on a screen full of text, then drag a box around it. Each different tile in the box is listed once.
            Or see every letter the game has at once:</p>
          <div class="th"><button class="btn" onclick={teachSheet}>Whole font</button></div>
        {:else if teach.sheet}
          <div class="th"><b>The game's letters</b><span class="muted">Click the first letter of a row, then type the row: あいうえお fills them in order.
            {#if learnedTiles.size}Letters with a dashed outline were learned by the player itself: correct any it got wrong.{/if}</span></div>
          <div class="sheet">
            {#each teach.sheet as t, i (t.key)}
              <button class="st" class:sel={teach.sel === i} class:known={teach.edits[t.key] != null} class:learned={learnedTiles.has(t.key) && teach.edits[t.key] === textInfo?.table?.tiles?.[t.key]} onclick={() => (teach.sel = i)} title={(teach.edits[t.key] ?? "not taught") + (learnedTiles.has(t.key) ? " · learned by itself: check it" : "")}>
                <img src={t.image} alt="" /><span>{teach.edits[t.key] === "" ? "×" : teach.edits[t.key] === " " ? "␣" : teach.edits[t.key] ?? ""}</span>
              </button>
            {/each}
          </div>
          {#if teach.sel >= 0}
            {@const cur = teach.sheet[teach.sel]}
            <div class="th">
              <input class="input grow" placeholder="Type from the chosen letter on, then Enter" onkeydown={(e) => { if (e.key === "Enter" && !e.isComposing) teachType(e); }} />
              <select class="input" value="" aria-label="Special" onchange={(e) => { teach.edits[cur.key] = e.currentTarget.value === "-" ? "" : e.currentTarget.value === "?" ? null : e.currentTarget.value; e.currentTarget.value = ""; }}>
                <option value="">…</option>{#each TEACH_KEYS as [v, n]}<option value={v || "-"}>{n}</option>{/each}<option value="?">Untaught</option>
              </select>
            </div>
          {/if}
          <div class="th"><button class="btn" onclick={() => (teach = null)}>Cancel</button><button class="btn primary" onclick={teachSave}>Save letters</button></div>
        {:else}
          <div class="th"><b>{teach.tiles.length} tiles</b><span class="muted">Type the character each one shows (one tile can be ゛ or ゜ on its own).</span></div>
          <div class="tiles">
            {#each teach.tiles as t (t.key)}
              <div class="tile" class:known={teach.edits[t.key] != null}>
                <img src={t.image} alt="" />
                <input class="input" maxlength="2" value={teach.edits[t.key]?.trim() ?? ""} placeholder={teach.edits[t.key] === " " ? "blank" : teach.edits[t.key] === "" ? "not text" : ""}
                  oninput={(e) => (teach.edits[t.key] = e.currentTarget.value || null)} />
                <select class="input" value="" onchange={(e) => { teach.edits[t.key] = e.currentTarget.value === "-" ? "" : e.currentTarget.value; e.currentTarget.value = ""; }} aria-label="Special">
                  <option value="">…</option>{#each TEACH_KEYS as [v, n]}<option value={v || "-"}>{n}</option>{/each}
                </select>
              </div>
            {/each}
          </div>
          <div class="th"><button class="btn" onclick={() => (teach.rect = null)}>Pick again</button><button class="btn" onclick={() => (teach = null)}>Cancel</button><button class="btn primary" onclick={teachSave}>Save letters</button></div>
        {/if}
      </div>
    {/if}
  {/if}
  {#if linkMode && started}
    {#if linkSide}
      <div class="seam" aria-hidden="true" style:height={`${box.h}px`} style:left={`${box.x != null ? box.x + box.w / 2 : vw / 2}px`}
        style:top={`${box.x != null ? box.y : (vh - box.h) / 2}px`}></div>
    {:else if linkView === "corner"}
      <LinkScreen module={emu.gameManager.Module} machine={1 - mySlot} green={linkSystems[1 - mySlot] === "gb"} size={LINK_SCREEN} style={cornerStyle} />
    {/if}
  {/if}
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
        {#if cfg?.desktop && DESKTOP_AVAILABLE}<a class="btn" href="/desktop" target="_top">Get the desktop app</a>{/if}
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
      <ControllerGuide systemName={cfg.system.short} systemId={cfg.system.id} input={prefs.input} sysControls={ctl} style={guideStyle} gameNames={gameButtons} />
      <div class="hold muted">
        {#if padCount > 0}
          <span class="ring" style:--p={guideHold}><PadButton btn={menuKeys(padStyle).back} style={padStyle} /></span> Hold to go back to Controls
        {:else}Esc to go back to Controls{/if}
      </div>
    </div>
  {:else if menu}
    <div class="menu-wrap" role="presentation">
      <div class="menu" data-nav-scope data-nav-cycle role="dialog" aria-label="Game menu" bind:offsetHeight={menuH}>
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
            {#if !watchMode}<button class:on={cfg.game.fav} onclick={toggleFavorite}><Icon name="star" /> {cfg.game.fav ? "Favorite" : "Add to favorites"}
              {#if cfg.game.fav}<span class="v">press to remove</span>{/if}</button>{/if}
            {#if relayMode}
              <button onclick={() => relayPass("pass")}><Icon name="users" /> {relayManual ? "Hand off the controller" : "Pass the controller"}
                <span class="v">{relay?.next_rule === "grab" ? "to whoever wants it" : relay?.next ? `to ${relay.next}` : "end my turn"}{relayLeft !== null && !relayManual ? ` · ${fmtClock(relayLeft)} left` : ""}</span></button>
            {/if}
            <div class="sep"></div>
            {#if !syncMode && !watchMode && !relayMode}
              <button onclick={() => (panel = "save")}><Icon name="save" /> Save state</button>
              <button onclick={() => (panel = "load")} disabled={!states.length}><Icon name="folder" /> Load state</button>
            {/if}
            {#if discs.count > 1 && !watchMode}<button onclick={() => (panel = "disc")}><Icon name="disc" /> {cfg.system.id === "fds" ? "Flip disk" : "Swap disc"} <span class="v">{cfg.system.id === "fds" ? discName(discs.current) : `Disc ${discs.current + 1} of ${discs.count}`}</span></button>{/if}
            <div class="sep"></div>
            <!-- phones and tablets: the device's own volume buttons do this -->
            {#if !touchDevice}
            <label class="vol"><Icon name="volume" /> <span>Volume</span>
              <input type="range" min="0" max="1" step="0.05" value={prefs.audio.volume} oninput={(e) => setVolume(Number(e.currentTarget.value))} aria-label="Volume" />
              <span class="v">{Math.round(prefs.audio.volume * 100)}%</span></label>
            {/if}
            {#if linkMode}<button onclick={() => showLinkView()}><Icon name="link" /> Screens: {LINK_VIEWS.find((x) => x.id === linkView).name}
              <span class="v">F4{(prefs.input.ffKey || "none") !== "none" ? ` or ${ffKeyName(prefs.input.ffKey, padStyle, busyLR, combo)}` : ""}</span></button>{/if}
            <button onclick={() => (panel = "display")}><Icon name="monitor" /> Display</button>
            {#if !watchMode}<button onclick={() => { firstGuide = false; remapScope = sysPrefs.gameControls?.[gameId] ? "game" : "system"; panel = "controls"; }}><Icon name="pad" /> Controls</button>{/if}
            {#if coreOpts.length && !watchMode && !linkMode}<button onclick={() => (panel = "core")}><Icon name="settings" /> Core options</button>{/if}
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
                    <div class="sl"><b>{n ? `Slot ${n}` : "Auto save"}</b> <span class="muted">{s ? (oldCore(s) ? "Earlier emulator: can't load" : otherEngine(s) ? (s.engine === "native" ? "Made in the desktop app" : "Made in the browser") : fmtAgo(s.created_at)) : "Empty"}</span></div>
                  </button>
                {/if}
              {/each}
            </div>
          </div>
        {:else if panel === "display"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Display</button>
            <div class="opts ic">
              <div class="div">Picture <span class="dnote">every {cfg.system.short} game</span></div>
              <label class="o"><Icon name="crt" size={18} /><span>Shader</span>
                <select class="pick" value={curVideo.shader} onchange={(e) => setVideo("shader", e.currentTarget.value)}>
                  {#each SHADERS.filter((s) => (!s.gb || isGB) && (!s.systems || s.systems.includes(baseId(cfg.system.id)))) as s}<option value={s.id}>{s.name}</option>{/each}
                </select></label>
              <label class="o"><Icon name="aspect" size={18} /><span>Aspect ratio</span>
                <select class="pick" value={curVideo.aspect} onchange={(e) => setVideo("aspect", e.currentTarget.value)}>
                  {#each ASPECTS as a}<option value={a.id}>{a.name}</option>{/each}
                </select></label>
              {#if !watchMode && curVideo.aspect !== "full"}
                <label class="o"><Icon name="glow" size={18} /><span>Beside the picture</span>
                  <select class="pick" value={curVideo.ambient === false ? "" : "1"} onchange={(e) => setVideo("ambient", !!e.currentTarget.value)}>
                    <option value="1">Glow from the game</option><option value="">Black</option>
                  </select></label>
              {/if}
              {#if bySystem(SHELLS, cfg.system.id)}
                <button class="o" onclick={() => setVideo("border", !curVideo.border)}><Icon name="handheld" size={18} /><span>Console border <span class="key">F3</span></span>
                  <span class="v">{curVideo.border ? "On" : "Off"}</span></button>
              {/if}
              <button class="o" onclick={() => setVideo("integer", !curVideo.integer)}><Icon name="pixels" size={18} /><span>Integer scaling</span>
                <span class="v">{curVideo.integer ? "On" : "Off"}</span></button>

              {#if hasText}
                <div class="div">Translation <span class="dnote">beta · {regionUnknown && screenMode ? "this game (its region isn't known)" : `every ${cfg.system.short} game`}</span></div>
                <button class="o" class:hl={showText} onclick={toggleText}><Icon name="translate" size={18} /><span>Japanese to English <span class="key">F6</span></span><span class="v">{textOn ? "On" : "Off"}</span></button>
                {#if textOn}
                  <!-- (a button that switches, as the other options: the menu's controller focus skips a select) -->
                  <button class="o" onclick={() => setTextStyle((sysPrefs.textStyle || "replace") === "replace" ? "subtitles" : "replace")}><Icon name="subtitles" size={18} /><span>Style</span><span class="v">{(sysPrefs.textStyle || "replace") === "subtitles" ? "Subtitles" : "Replace the Japanese"}</span></button>
                  {#if showText}
                    <button class="o" onclick={() => { closeMenu(); reportText(); }}><Icon name="flag" size={18} /><span>Report a problem</span><span class="v muted-v">sends this screen</span></button>
                  {/if}
                {/if}
                {#if showText && !screenMode && textInfo?.can_teach}
                  <button class="o" onclick={teachStart}><Icon name="pencil" size={18} /><span>Teach the letters</span><span class="v">{Object.keys(textInfo.table?.tiles || {}).length} known</span></button>
                {/if}
              {/if}

              {#if has3d}
                <div class="div">3D view <span class="dnote">alpha</span></div>
                <button class="o" class:hl={show3d} onclick={toggle3d}><Icon name="cube" size={18} /><span>3D view <span class="key">F4</span></span><span class="v">{show3d ? "On" : "Off"}</span></button>
                {#if show3d}
                  <label class="o"><Icon name="camera" size={18} /><span>Camera</span>
                    <select class="pick" value={sysPrefs.camera3d || "diorama"} onchange={(e) => set3d("camera3d", e.currentTarget.value)}>
                      {#each CAMERAS as c}<option value={c.id}>{c.name}</option>{/each}
                    </select></label>
                  <button class="o" onclick={() => set3d("sway3d", sysPrefs.sway3d === false)}><Icon name="sway" size={18} /><span>Camera sway</span><span class="v">{sysPrefs.sway3d === false ? "Off" : "On"}</span></button>
                  <label class="o"><Icon name="ground" size={18} /><span>Ground <span class="dnote">this game</span></span>
                    <select class="pick" value={sysPrefs.ground3d?.[gameId] || "auto"} onchange={(e) => set3d("ground3d", { ...(sysPrefs.ground3d || {}), [gameId]: e.currentTarget.value })}>
                      <option value="auto">Automatic</option>
                      <option value="floor">Floor reaching back</option>
                      <option value="overhead">Overhead (3/4 view)</option>
                      <option value="upright">Upright</option>
                    </select></label>
                  {#if !syncMode}
                    <button class="o" onclick={() => set3d("far3d", sysPrefs.far3d === false)}><Icon name="road" size={18} /><span>Draw distance</span><span class="v">{sysPrefs.far3d === false ? "Screen only" : "Far"}</span></button>
                  {/if}
                {/if}
              {/if}

              <div class="div">Screen</div>
              <button class="o" onclick={() => post("rcade:fullscreen")}><Icon name="fullscreen" size={18} /><span>Fullscreen</span><span class="v">Toggle</span></button>
              <button class="o" onclick={toggleStats}><Icon name="chart" size={18} /><span>Performance stats <span class="key">F2</span></span><span class="v">{stats ? "On" : "Off"}</span></button>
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
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> Controls</button>
            <div class="seg" role="radiogroup" aria-label="Which games these buttons are for">
              <button role="radio" aria-checked={remapScope === "system"} class:on={remapScope === "system"} onclick={() => (remapScope = "system")}>All {cfg.system.short} games</button>
              <button role="radio" aria-checked={remapScope === "game"} class:on={remapScope === "game"} onclick={() => (remapScope = "game")}>Just this game</button>
            </div>
            <div class="row">
              {#if padCount > 1 || remapPlayer > 0}
                {#each [0, 1, 2, 3] as p}
                  <button class="btn small" class:primary={remapPlayer === p} onclick={() => (remapPlayer = p)}>P{p + 1}</button>
                {/each}
              {/if}
              <span class="grow"></span>
              <button class="btn small" onclick={() => (panel = "guide")}><Icon name="pad" /> Test buttons</button>
              <button class="btn small" onclick={resetRemap} title={remapScope === "game" ? "Back to the buttons every game uses" : "Back to the standard buttons"}>Reset</button>
            </div>
            <div class="scroll">
              <p class="muted small hintline">Select a row, then press the {STYLES[playerStyles[remapPlayer] || padStyle].name} button for it; + adds a second one.
                {remapScope === "game" ? `Changes here are for ${cfg.game.title} only.` : `Changes here are for every ${cfg.system.short} game.`}</p>
              {#if touchDevice}
                <div class="row touch-opts">
                  <button class="btn small" class:primary={prefs.input.touchPad !== "off"} onclick={() => { prefs.input.touchPad = prefs.input.touchPad === "off" ? "auto" : "off"; api.put("/api/me/prefs", $state.snapshot(prefs)).catch(() => {}); }}>
                    On-screen controls: {prefs.input.touchPad === "off" ? "Off" : "On"}</button>
                  {#if TOUCH_LAYOUTS[touchLayoutId]?.alt}
                    <button class="btn small" onclick={() => { sysPrefs.touchAlt = !sysPrefs.touchAlt; saveSysPrefs(); }}>
                      {sysPrefs.touchAlt ? TOUCH_LAYOUTS[touchLayoutId].alt.name : "3-button pad"}</button>
                  {/if}
                </div>
              {/if}
              <RemapGrid compact heading={`${cfg.system.short} button`} buttons={namedButtons}
                mapping={playerMapping(prefs.input, ctl, remapPlayer, playerStyles[remapPlayer], cfg.system.id)}
                marked={remapScope === "game" ? gameMarked(remapPlayer) : null}
                style={playerStyles[remapPlayer] || padStyle} onassign={remap}
                shortcuts={syncMode ? [] : [
                  { id: "ff", name: "Fast forward", icon: "ff", value: prefs.input.ffKey, label: hkSpecial(prefs.input.ffKey) ? ffKeyName(prefs.input.ffKey, padStyle, busyLR, combo) : "", onassign: (v) => setInputPref("ffKey", v) },
                  ...(rewindAllowed() ? [{ id: "rw", name: "Rewind", note: "hold", icon: "rewind", value: prefs.input.rwKey || "none", label: hkSpecial(prefs.input.rwKey) ? ffKeyName(prefs.input.rwKey, padStyle, busyLR) : "", onassign: (v) => setInputPref("rwKey", v) }] : []),
                ]} />

              {#if !syncMode}
                {#if !combo.includes(prefs.input.ffKey) && hotkeyClash(prefs.input.ffKey)}<p class="warn small"><Icon name="info" /> Fast forward's {ffKeyName(prefs.input.ffKey, padStyle, busyLR, combo)} is also {hotkeyClash(prefs.input.ffKey)} in {cfg.system.short} games.</p>{/if}
                {#if rewindAllowed()}
                  {#if prefs.input.rwKey && prefs.input.rwKey !== "none" && prefs.input.rwKey === prefs.input.ffKey}<p class="warn small"><Icon name="info" /> Fast forward and rewind are on the same button.</p>
                  {:else if hotkeyClash(prefs.input.rwKey)}<p class="warn small"><Icon name="info" /> Rewind's {ffKeyName(prefs.input.rwKey, padStyle, busyLR)} is also {hotkeyClash(prefs.input.rwKey)} in {cfg.system.short} games.</p>{/if}
                  {#if prefs.input.rwKey && prefs.input.rwKey !== "none" && !rewindOn}<p class="muted small">Rewind starts working the next time you start a game.</p>{/if}
                {/if}
                <div class="opts ic">
                  {#if touchDevice || prefs.input.ffKey === "none"}
                    <button class="o hl" onclick={toggleFF}><Icon name="ff" size={18} /><span>Fast forward now</span><span class="v">{ff ? "On" : "Off"}</span></button>
                  {/if}
                  <button class="o" onclick={() => setInputPref("ffMode", prefs.input.ffMode === "hold" ? "toggle" : "hold")}><Icon name="toggle" size={18} /><span>Fast forward button</span>
                    <span class="v">{prefs.input.ffMode === "hold" ? "Hold to speed up" : "Press to toggle"}</span></button>
                  <label class="o"><Icon name="gauge" size={18} /><span>Fast forward speed</span>
                    <select class="pick" value={prefs.input.ffSpeed} onchange={(e) => setInputPref("ffSpeed", e.currentTarget.value)}>
                      {#each FF_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
                    </select></label>
                  {#if rewindAllowed()}
                    <label class="o"><Icon name="gauge" size={18} /><span>Rewind speed</span>
                      <select class="pick" value={prefs.input.rwSpeed || "2"} onchange={(e) => setInputPref("rwSpeed", e.currentTarget.value)}>
                        {#each RW_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
                      </select></label>
                  {/if}
                </div>
                {#if !rewindAllowed()}<p class="muted small">No rewind for {cfg.system.short}: its save states are too big to keep a rewind history without slowing the game.</p>{/if}
                <p class="muted small">On a keyboard: <span class="key">Space</span> fast forward{#if rewindOn}, hold <span class="key">Backspace</span> to rewind{/if}.</p>
              {/if}
            </div>
          </div>
        {:else if panel === "disc"}
          <div class="sub">
            <button class="back" onclick={() => (panel = "main")}><Icon name="back" /> {cfg.system.id === "fds" ? "Flip disk" : "Swap disc"}</button>
            <div class="items">
              {#each Array(discs.count) as _, i}
                <button onclick={() => setDisc(i)}><Icon name="disc" /> {discName(i)} {#if i === discs.current}<span class="v">Inserted</span>{/if}</button>
              {/each}
            </div>
          </div>
        {/if}
        <div class="hint muted">
          <span><PadButton btn={menuKeys(padStyle).back} style={padStyle} /> Back</span>
          <span>{#each menuKeys(padStyle).ok as k}<PadButton btn={k} style={padStyle} />{/each} Select</span>
          <span>←→ Change values</span>
          <span>Esc Close</span>
        </div>
      </div>
      {#if panel === "main" && vw >= 1280 && !watchMode}
        <aside class="guide-side" aria-label="Your controls" style:height={menuH ? `${menuH}px` : null}>
          <div class="gs-h">Your controls for {cfg.system.short}</div>
          <ControllerGuide systemName={cfg.system.short} fill live={false} systemId={cfg.system.id} input={prefs.input} sysControls={ctl} style={guideStyle} gameNames={gameButtons} />
          <div class="muted small gs-f">Open <b>Controls</b> to change or test your buttons.</div>
        </aside>
      {/if}
    </div>
  {/if}

  {#if firstGuide && started && !menu}
    <div class="guide-first" role="status">
      <div class="gs-h">How to play {cfg.system.name}</div>
      <ControllerGuide systemName={cfg.system.short} compact live={false} systemId={cfg.system.id} input={prefs.input} sysControls={ctl} style={guideStyle} gameNames={gameButtons} />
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
    <div class="busy"><div class="spinner"></div>{syncStatus.phase === "host-left" ? "The host left the game" : isLobbyHost ? "Waiting for the other players to load…" : "Connecting to the host…"}
      {#if syncSlow}<div class="slow">Playing two accounts on one computer? Keep both game windows on screen, side by side: a browser pauses a game whose window is minimized or covered.</div>{/if}</div>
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
    {:else if crtCapable}
      <!-- a TV-era system: on the CRT (the watch page's TV) or the plain picture, bottom right -->
      <div class="volbar shellbar" class:shown={volShown} role="group" aria-label="Screen"
        onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
        <button class="wide" tabindex="-1" onclick={(e) => { post("rcade:crt-view"); e.currentTarget.blur(); }} title="Play on a CRT TV">
          <Icon name="crt" size={20} /><span>CRT TV</span>
        </button>
      </div>
    {:else if linkMode || hasShell}
      <!-- link cable: whose screens to show. handhelds: console border on/off, bottom right, shown with the volume bar on mouse movement -->
      <div class="volbar shellbar" class:shown={volShown} role="group" aria-label="Console border"
        onpointerenter={() => { volHover = true; pokeVol(); }} onpointerleave={() => { volHover = false; pokeVol(); }}>
        {#if linkMode}<button class="wide" tabindex="-1" onclick={(e) => { showLinkView(); e.currentTarget.blur(); }} title="Next view: my screen, side by side, other screen in the corner (F4)">
          <Icon name="link" size={20} /><span>{LINK_VIEWS.find((x) => x.id === linkView).name}</span>
        </button>{/if}
        {#if hasShell && !linkSide}<button class="wide" tabindex="-1" onclick={(e) => { toggleBorder(); e.currentTarget.blur(); }} title={curVideo.border ? "Full screen: hide the console (F3)" : "Show the console around the game (F3)"}>
          <Icon name={curVideo.border ? "expand" : "shrink"} size={20} />
          <span>{curVideo.border ? "Full screen" : "Console view"}</span>
        </button>{/if}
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
  {#if diskAsk && !menu}
    {@const times = diskSteps > 1 ? (diskSteps === 2 ? " twice" : ` ${diskSteps} times`) : ""}
    <button class="diskask" onclick={() => turnDisk(diskSteps)} title={diskSteps > 1 ? "Change the disk" : "Turn the disk over"}>
      <Icon name="disc" />
      <span>The game wants {diskWant >= 0 ? discName(diskWant).replace(/^./, (c) => c.toLowerCase()) : discs.count > 2 ? "another disk or side" : `side ${"AB"[discs.current ^ 1]}`}.
        {#if !touchDevice && turnKey?.pad}Press <PadButton btn={turnKey.pad} style={padStyle} />{times}, or click here
        {:else if !touchDevice && turnKey?.key}Press <kbd>{turnKey.key}</kbd>{times}, or click here
        {:else}Tap here to put it in{/if}</span>
    </button>
  {/if}
  {#if flashMsg}<div class="flash">{flashMsg}</div>{/if}
</div>

<style>
  .stage { position: fixed; inset: 0; display: grid; place-items: center; background: #000; }
  /* a console border sits on the theme's backdrop (as the watch page's TV does), not on black */
  .stage.shelled { background: var(--backdrop, #000); }
  .ambient { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0.55; pointer-events: none; }
  .box { position: relative; }
  .box.placed { position: fixed; }
  /* console shell: drawn over the game (its screen is a hole), clicks pass through */
  .shell { position: fixed; z-index: 1; pointer-events: none; max-width: none; user-select: none; }
  .lcd { position: fixed; }
  #game { width: 100%; height: 100%; }
  .seam { position: fixed; z-index: 1; width: 4px; margin-left: -2px; background: #000; pointer-events: none; }
  .view3d { position: fixed; display: block; touch-action: none; cursor: grab; }
  .view3d:active { cursor: grabbing; }
  .viewtext { position: fixed; display: block; image-rendering: pixelated; pointer-events: none; }
  .viewtext.teaching { pointer-events: auto; cursor: crosshair; touch-action: none; }
  .teachbox { position: fixed; border: 2px solid var(--accent, #2dd4bf); background: color-mix(in srgb, var(--accent, #2dd4bf) 15%, transparent); pointer-events: none; z-index: 6; }
  .untaught { position: fixed; z-index: 4; padding: 0.25rem 0.6rem; border: 0; border-radius: 999px; font-size: 0.78rem; color: #fff; background: rgba(5, 4, 18, 0.75); cursor: pointer; }
  /* the English that didn't fit its box, and crawling text: big enough to read from the couch */
  .textcaption { position: fixed; padding: 0.5rem 1rem; background: rgba(5, 4, 18, 0.85); color: #fff; font-size: clamp(1.15rem, 2.4vw, 1.9rem);
    font-weight: 600; line-height: 1.35; text-align: center; white-space: pre-line; transform: translateY(-100%); z-index: 4; }
  .teach { position: fixed; right: 1rem; top: 1rem; width: min(440px, calc(100vw - 2rem)); max-height: calc(100vh - 2rem); overflow: auto; z-index: 7;
    display: grid; gap: 0.6rem; padding: 0.9rem; border-radius: 12px; background: rgba(12, 10, 30, 0.96); box-shadow: 0 20px 50px -10px #000; }
  .teach .th { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
  .teach .th b { margin-right: auto; }
  .teach .st.learned { outline: 1px dashed #f5c542; outline-offset: -1px; }
  .teach p { margin: 0; }
  .teach .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap: 0.4rem; }
  .teach .tile { display: grid; grid-template-columns: 32px 1fr; grid-template-rows: auto auto; gap: 0.2rem 0.35rem; padding: 0.3rem; border-radius: 8px; background: rgba(255, 255, 255, 0.05); }
  .teach .tile.known { background: rgba(45, 212, 191, 0.12); }
  .teach .sheet { display: grid; grid-template-columns: repeat(auto-fill, minmax(30px, 1fr)); gap: 3px; max-height: 50vh; overflow: auto; }
  .teach .st { display: grid; justify-items: center; gap: 1px; padding: 2px; border: 1px solid transparent; border-radius: 4px; background: rgba(255, 255, 255, 0.04); color: #fff; cursor: pointer; }
  .teach .st img { width: 24px; height: 24px; image-rendering: pixelated; }
  .teach .st span { font-size: 0.75rem; min-height: 1em; line-height: 1; }
  .teach .st.known { background: rgba(45, 212, 191, 0.14); }
  .teach .st.sel { border-color: var(--accent, #2dd4bf); }
  .teach .grow { flex: 1; min-width: 0; }
  .teach .tile img { width: 32px; height: 32px; image-rendering: pixelated; grid-row: span 2; }
  .teach .tile .input { padding: 0.15rem 0.3rem; font-size: 0.9rem; min-width: 0; }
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
  .menu { flex: none; width: min(480px, 94vw); max-height: 88vh; padding: 1.5rem 1.4rem 1.1rem; display: flex; flex-direction: column; gap: 0.9rem; overflow-y: auto;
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
  .items button.on :global(svg) { color: var(--gold, #f5c542); fill: currentColor; }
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
  .o.hl > span:first-of-type { font-weight: 600; }
  .div { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); padding: 0.8rem 1rem 0.2rem; }
  /* Display and Controls rows: icon, name, value, every row the same shape */
  .opts.ic { gap: 2px; }
  .opts.ic .div { padding: 0.9rem 1rem 0.25rem; display: flex; align-items: baseline; gap: 0.5rem; }
  .opts.ic .div:first-child { padding-top: 0.1rem; }
  .dnote { text-transform: none; letter-spacing: 0; font-size: 0.75rem; opacity: 0.75; font-weight: 400; }
  .opts.ic .o { display: grid; grid-template-columns: 1.2rem 1fr auto; gap: 0.8rem; align-items: center; padding: 0.6rem 1rem; }
  .opts.ic .o > :global(svg) { color: var(--muted); }
  .opts.ic .o.hl > :global(svg), .opts.ic .o:focus > :global(svg), .opts.ic .o:focus-within > :global(svg) { color: var(--sky); }
  .opts.ic .o .v { margin: 0; }
  .muted-v { color: var(--muted) !important; font-weight: 400 !important; font-size: 0.82rem !important; }
  label.o:hover { background: var(--surface); }
  label.o:focus-within { background: var(--grad-soft); border-color: color-mix(in srgb, var(--accent) 50%, transparent); }
  /* a choice that reads like the On/Off values beside it, not a form field */
  .pick { appearance: none; -webkit-appearance: none; border: 0; outline: none; background: transparent; color: var(--sky); font: inherit; font-size: 0.9rem; font-weight: 600;
    text-align: right; text-align-last: right; cursor: pointer; max-width: 15rem; padding: 0.1rem 1.1rem 0.1rem 0.2rem;
    background-image: linear-gradient(45deg, transparent 50%, currentColor 50%), linear-gradient(135deg, currentColor 50%, transparent 50%);
    background-position: right 0.45rem center, right 0.15rem center; background-size: 0.3rem 0.3rem; background-repeat: no-repeat; }
  .pick option { color: var(--text); background: var(--surface-solid); }
  .seg { display: grid; grid-template-columns: 1fr 1fr; padding: 3px; border-radius: 12px; background: color-mix(in srgb, var(--surface) 70%, transparent); border: 1px solid var(--line); }
  .seg button { all: unset; box-sizing: border-box; cursor: pointer; text-align: center; padding: 0.5rem 0.6rem; border-radius: 9px; font-size: 0.9rem; font-weight: 600; color: var(--muted); }
  .seg button.on { background: var(--grad-soft); color: var(--text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent); }
  .seg button:focus-visible, :global(.pad-mode) .seg button:focus { outline: 2px solid var(--sky); outline-offset: -2px; }
  .hintline { margin: 0 0 0.5rem; }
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
  .shellbar { gap: 0.2rem; position: fixed; right: 1rem; bottom: 1rem; z-index: 16; padding: 0.35rem; }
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
  .busy { top: 45%; flex-wrap: wrap; justify-content: center; max-width: min(34rem, 92vw); }
  .busy .slow { flex-basis: 100%; margin-top: 0.2rem; font-weight: 400; font-size: 0.85rem; opacity: 0.75; text-align: center; }
  .guide-side { flex: 0 1 1300px; min-width: 0; display: flex; flex-direction: column; padding: 1rem 1.1rem 0.8rem; border-radius: 22px; background: rgba(14, 12, 34, 0.92); border: 1px solid var(--line);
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
  .diskask { position: fixed; z-index: 30; left: 50%; top: 1.2rem; transform: translateX(-50%); padding: 0.7rem 1.1rem; border-radius: 12px;
    background: rgba(10, 8, 30, 0.92); border: 1px solid var(--accent, var(--line)); color: var(--text); display: flex; gap: 0.7rem; align-items: center;
    font: inherit; font-weight: 500; cursor: pointer; max-width: min(92vw, 560px); text-align: left; animation: fade 0.2s; }
  .diskask kbd { padding: 0.05rem 0.4rem; border: 1px solid var(--line); border-radius: 5px; background: var(--surface-2); font: inherit; font-size: 0.8rem; }
  .flash { bottom: 2rem; animation: fade 0.2s; max-width: min(90vw, 560px); text-align: center; }
  .hosting.newer-tag { right: auto; left: 1rem; }
  .newer { display: flex; gap: 0.5rem; align-items: center; padding: 0.6rem 0.8rem; margin-bottom: 0.3rem; border-radius: 10px; font-size: 0.88rem;
    background: color-mix(in srgb, var(--warn) 14%, transparent); color: var(--warn); }
</style>
