import { registerGbShader } from "./gbShader.js";
import { PACK_EXT, unpackSaves } from "./memstick.js";
import * as romCache from "./romCache.js";
import * as discStream from "./discStream.js";
import { readLabel } from "../lib/padfix.js";
import { baseId } from "../lib/japanese.js";
// Bridge between RcadeStation and EmulatorJS.
//
// EmulatorJS is configured through window.EJS_* globals and then driven
// through its public objects (EJS_emulator / gameManager). Its own menus and
// buttons are all hidden: RcadeStation draws the UI. Nothing here can modify
// game memory; there is no cheat or memory-editing path.

const EJS_DATA = "/ejs/data/";
const LINK_ROM = "/rcade_link_game.gb";

const HIDDEN_BUTTONS = [
  "playPause", "play", "pause", "restart", "mute", "unmute", "settings", "fullscreen", "enterFullscreen",
  "exitFullscreen", "saveState", "loadState", "screenRecord", "gamepad", "cheat", "volume", "volumeSlider",
  "saveSavFiles", "loadSavFiles", "quickSave", "quickLoad", "screenshot", "cacheManager", "exitEmulation",
  "netplay", "diskButton", "contextMenu",
];

/** Extra lines for RetroArch's config: aspect is handled by sizing the canvas,
 *  so RetroArch always fills it. */
/** Measure the display's refresh rate (Hz) from animation frames. */
export function measureRefresh(ms = 600) {
  // Browsers pause animation frames for hidden or background tabs, so never wait
  // on them for long: fall back to a standard 60 Hz display.
  return new Promise((resolve) => {
    const t = [];
    let done = false;
    const finish = (hz) => { if (!done) { done = true; resolve(hz); } };
    const step = (now) => {
      if (done) return;
      t.push(now);
      if (now - t[0] < ms) requestAnimationFrame(step);
      else {
        const d = t.slice(1).map((v, i) => v - t[i]).sort((a, b) => a - b);
        const mid = d[Math.floor(d.length / 2)] || 16.67;
        finish(Math.round(1000 / mid));
      }
    };
    requestAnimationFrame(step);
    setTimeout(() => finish(t.length > 10 ? Math.round(1000 / ((t[t.length - 1] - t[0]) / (t.length - 1))) : 60), ms + 500);
  });
}

/** How RetroArch should pace frames on this display. Browsers drive the
 *  emulator at the monitor's rate, so on 120/180/240 Hz screens we run one
 *  game frame every 2/3/4 refreshes (smooth scrolling); on refresh rates that
 *  aren't a multiple of 60 (e.g. 144) we pace by timer instead of vsync. */
export function pacingFor(hz) {
  if (!hz || hz < 75) return { swap: 1, vsync: true, hz };
  const n = Math.round(hz / 60);
  if (Math.abs(hz / n - 60) <= 3) return { swap: n, vsync: true, hz };
  return { swap: 1, vsync: false, hz };
}

// A bigger audio buffer for heavy systems: a slow frame (a busy scene, a disc
// read) no longer runs the sound dry. Sound only: the emulation is unchanged.
const AUDIO_LATENCY = { psx: 128, psp: 128, nds: 128, saturn: 128 };
// Sync games (multiplayer, link cable, pass the controller) write sound without
// waiting, and a late refresh on a busy page runs a small buffer dry: room for
// the 80 ms cushion sync.js keeps (audioCushion), and the same again.
const SYNC_AUDIO_LATENCY = 160;

function retroarchExtra(video, pacing = { swap: 1, vsync: true }, systemId = "", sync = false) {
  const latency = sync ? Math.max(SYNC_AUDIO_LATENCY, AUDIO_LATENCY[systemId] || 0) : AUDIO_LATENCY[systemId];
  return [
    ...(latency ? [`audio_latency = "${latency}"`] : []),
    `video_vsync = "${pacing.vsync ? "true" : "false"}"`,
    `video_swap_interval = "${pacing.swap}"`,
    `video_smooth = "${video.smooth ? "true" : "false"}"`,
    `video_aspect_ratio_auto = "false"`,
    `aspect_ratio_index = "24"`, // ASPECT_RATIO_FULL: fill the canvas we size ourselves
    `video_scale_integer = "false"`,
    `savestate_auto_save = "false"`,
    `savestate_auto_load = "false"`,
    `menu_driver = "null"`, // never show RetroArch's own menu, even if a game fails to load
    `netplay_ping_show = "false"`, // RetroArch netplay is unused (ours is input-sync); hide its stale counter
  ].join("\n") + "\n" + (window.RCADE_EXTRA_RA_CFG || "");
}

function patchGameManager(extraCfg) {
  // Wrap the GameManager class as soon as EmulatorJS defines it, to append our
  // RetroArch settings to the generated retroarch.cfg.
  let GM;
  Object.defineProperty(window, "EJS_GameManager", {
    configurable: true,
    get: () => GM,
    set: (cls) => {
      GM = cls;
      // EmulatorJS bug: externalFiles arrive as ArrayBuffers, which its
      // filesystem writes as empty files. Hand it bytes instead.
      const origWrite = cls.prototype.writeFile;
      cls.prototype.writeFile = function (path, data) {
        const st = discStream.streamOf(data);   // another disc of a streamed game
        if (st) {
          const r = origWrite.call(this, path, new Uint8Array(data));
          discStream.attach(this.FS, path, st);
          return r;
        }
        return origWrite.call(this, path, data instanceof ArrayBuffer ? new Uint8Array(data) : data);
      };
      const orig = cls.prototype.getRetroArchCfg;
      cls.prototype.getRetroArchCfg = function () {
        let cfg = orig.call(this);
        // drop keys we redefine, then append ours
        const keys = extraCfg.split("\n").map((l) => l.split("=")[0].trim()).filter(Boolean);
        cfg = cfg.split("\n").filter((l) => !keys.includes(l.split("=")[0].trim())).join("\n");
        return cfg + "\n" + extraCfg;
      };
    },
  });
}

function patchMultiDisc() {
  // Our multi-disc bundles put a playlist (.m3u) first in the zip. EmulatorJS
  // would otherwise boot the first .chd it sees and lose disc switching, so we
  // write the disc images ourselves and only report the playlist to it.
  let Cls;
  Object.defineProperty(window, "EmulatorJS", {
    configurable: true,
    get: () => Cls,
    set: (cls) => {
      Cls = cls;
      // run our hooks for internal events that fire before EJS_ready
      const origCall = cls.prototype.callEvent;
      cls.prototype.callEvent = function (event, data) {
        try { window.__rcadeHooks?.[event]?.(data, this); } catch (e) { console.warn(e); }
        return origCall.call(this, event, data);
      };
      // EmulatorJS bug: its disc menu (multi-disc games) can run before its
      // settings store exists. Make sure it's there.
      const origOpt = cls.prototype.menuOptionChanged;
      cls.prototype.menuOptionChanged = function (option, value) {
        this.allSettings ||= {};
        this.settings ||= {};
        return origOpt.call(this, option, value);
      };
      // Game files come from our on-device cache when we have them (see
      // romCache.js), and are stored after downloading. Extra discs also get a
      // progress readout, which EmulatorJS doesn't give them.
      const origDl = cls.prototype.downloadFile;
      cls.prototype.downloadFile = function (path, progressCB, notWithPath, opts = {}) {
        if (!(notWithPath && opts.method === "GET" && opts.responseType === "arraybuffer" && romCache.cacheable(path)))
          return origDl.call(this, path, progressCB, notWithPath, opts);
        return (async () => {
          const hit = await romCache.get(path);
          if (hit) return { data: hit.data, headers: { "content-length": String(hit.size) } };
          // a disc game not on this device yet: stream it (see discStream.js).
          // Threaded cores read from worker threads, where a read waiting on
          // the page can stall it: only our PSP core, which streams by itself.
          const coreFed = window.EJS_threads && path === this.config.gameUrl && discStream.coreStreams(this.Module) && discStream.coreCanFetch();
          if ((coreFed || !window.EJS_threads) && (path === this.config.gameUrl || Object.values(this.config.externalFiles || {}).includes(path))) {
            const tag = await romCache.tagOf(path).catch(() => null);
            if (tag && discStream.streamable(path, tag.size)) {
              const st = coreFed ? new discStream.CoreFeed(path, tag.size) : new discStream.DiscStream(path, tag.size);
              if (path === this.config.gameUrl) this.rcadeStream = st;
              (this.rcadeStreams ||= []).push(st);
              return { data: discStream.placeholder(st), headers: { "content-length": "16" } };
            }
          }
          const label = this.localization?.("Download Game Data") || "Downloading";
          const progress = progressCB || ((pct) => { if (this.textElem) this.textElem.innerText = label + pct; });
          const res = await origDl.call(this, path, progress, notWithPath, opts);
          if (res !== -1 && res?.data instanceof ArrayBuffer) romCache.put(path, res.data);
          return res;
        })();
      };
      // Several controller buttons on one console button: EmulatorJS only
      // knows one per slot (value2), so a slot with `extra` buttons is set
      // after each of its events to "any of them held" (see buildControls).
      const origPad = cls.prototype.gamepadEvent;
      cls.prototype.gamepadEvent = function (e) {
        const r = origPad.call(this, e);
        try { multiBind(this, e); } catch (err) { console.warn(err); }
        return r;
      };
      // DOS games go to DOSBox Pure as the file from the URL, still
      // percent-encoded ("Doom%20%28Shareware%29.zip"): its start menu shows
      // that name and its saves are named after it. Decode it.
      const origBase = cls.prototype.getBaseFileName;
      cls.prototype.getBaseFileName = function (force) {
        const name = origBase.call(this, force);
        if (!force || typeof name !== "string" || this.getCore(true) !== "dos") return name;
        try { return decodeURIComponent(name).replace(/[\/\\]/g, "_"); } catch { return name; }
      };
      // surface EmulatorJS's own start-up errors (download failed, bad file…)
      const origErr = cls.prototype.startGameError;
      cls.prototype.startGameError = function (message) {
        try { window.__rcadeHooks?.error?.(message); } catch {}
        return origErr.call(this, message);
      };
      const orig = cls.prototype.checkCompression;
      cls.prototype.checkCompression = function (data, msg, cb) {
        if (typeof cb !== "function") return orig.call(this, data, msg, cb);
        // a streamed disc: let EmulatorJS write its stand-in, then make that file lazy
        const st = discStream.streamOf(data);
        if (st instanceof discStream.CoreFeed) {
          // the core reads the stand-in file itself; feed it the rest
          st.start(() => this.gameManager?.Module || this.Module);
          cb("!!notCompressedData", new Uint8Array(data));   // as bytes: an ArrayBuffer would be written empty
          return Promise.resolve();
        }
        if (st) {
          const FS = this.gameManager.FS;
          const write = FS.writeFile;
          let at = null;
          FS.writeFile = function (p, d, o) { if (discStream.streamOf(d)) at = p; return write.call(this, p, d, o); };
          try { cb("!!notCompressedData", data); } finally { FS.writeFile = write; }
          if (at) discStream.attach(FS, at, st);
          return Promise.resolve();
        }
        let m3u = null;
        const vic20 = this.getCore?.() === "vice_xvic";
        const wrapped = (name, fileData) => {
          if (vic20 && name !== "!!notCompressedData") {
            for (const [n, d] of vicCartridge(name, fileData)) cb(n, d);
            return;
          }
          if (m3u === null) m3u = /\.m3u$/i.test(name);
          if (m3u && !/\.m3u$/i.test(name) && !name.endsWith("/") && name !== "!!notCompressedData") {
            this.gameManager.FS.writeFile(`/${name}`, fileData);
            return;
          }
          cb(name, fileData);
        };
        const second = window.__rcadeLinkRom;
        if (!second) return orig.call(this, data, msg, wrapped);
        // the other machine's cartridge, unpacked the same way (it may be zipped too)
        window.__rcadeLinkRom = null;
        const FS = this.gameManager.FS;
        let at = 0;
        return Promise.resolve(orig.call(this, data, msg, wrapped)).then((r) =>
          Promise.resolve(orig.call(this, new Uint8Array(second), msg, (name, d) => {
            if (name.endsWith("/") || (name !== "!!notCompressedData" && !/\.(gbc?|dmg|gba|agb|gg|ngp|ngc|ngpc|npc|lnx|lyx|o|ws|wsc|pc2)$/i.test(name)) || at++) return;
            FS.writeFile(LINK_ROM, d instanceof ArrayBuffer ? new Uint8Array(d) : d);
          })).then(() => r));
      };
    },
  });
}

// VIC-20 cartridge dumps are named after the address they sit at (.20, .40,
// .60, .70, .b0). VICE refuses the plain ones ("could not determine type of
// cartridge") unless the file starts with that address, as a PRG does. A
// cartridge in two places ("Game $2000.20" + "Game $A000.a0", or a 16 KB .20,
// which is $2000 and $A000 in one file) only works when its parts carry TOSEC
// names: "Game [2000].crt" + "Game [A000].crt". Returns the files to write.
function vicCartridge(name, data) {
  const m = /^(.*)\.(20|40|60|70|a0|b0)$/i.exec(name || "");
  if (!m || !data?.byteLength || data.byteLength % 2048) return [[name, data]];     // not a cartridge, or it has its address
  const src = data instanceof ArrayBuffer ? new Uint8Array(data) : data;
  const at = (page, part) => { const out = new Uint8Array(part.length + 2); out[1] = page; out.set(part, 2); return out; };
  const page = parseInt(m[2], 16), part = /\$(2000|4000|6000|A000)/i;
  if (part.test(m[1])) return [[`${m[1].replace(part, (_, p) => `[${p.toUpperCase()}]`)}.crt`, at(page, src)]];
  if (page === 0xa0) return [[name, data]];
  // cartridges that start by themselves say "A0CBM" at $A004
  const boots = src.length === 0x4000 && [0x41, 0x30, 0xc3, 0xc2, 0xcd].every((v, i) => src[0x2004 + i] === v);
  if (page === 0x20 && boots) {
    const base = m[1].replace(/^.*\//, "");
    return [[`${base} [2000].crt`, at(0x20, src.subarray(0, 0x2000))], [`${base} [A000].crt`, at(0xa0, src.subarray(0x2000))]];
  }
  return [[name, at(page, src)]];
}

function multiBind(emu, e) {
  if (!emu.started || emu.settingsMenu?.style.display !== "none" || emu.isPopupOpen?.()) return;
  const gp = emu.gamepad.gamepads[e.gamepadIndex];
  const player = gp ? emu.gamepadSelection.indexOf(gp.id + "_" + gp.index) : -1;
  if (player < 0) return;
  const pad = Array.from(navigator.getGamepads?.() || []).find((p) => p && p.index === gp.index);
  if (!pad) return;
  const ctl = emu.controls[player] || {};
  for (let j = 0; j < 16; j++) {
    const c = ctl[j];
    if (!c?.extra?.length) continue;
    const labels = [c.value2, ...c.extra];
    const hit = labels.some((l) => typeof l === "string" && (l === e.label || l.split(":")[0] === e.axis));
    if (!hit) continue;
    emu.gameManager.simulateInput(player, j, labels.some((l) => readLabel(pad, l) > 0.5) ? 1 : 0);
  }
}

// EmulatorJS picks a control scheme by looking the core up in its system
// table, and keeps only the buttons that scheme lists. genesis_plus_gx and
// picodrive are listed first under Master System, so without this every Sega
// system got the Master System pad (1, 2, D-pad): no Start, A, X, Y, Z or Mode.
const CONTROL_SCHEME = { md: "segaMD", segacd: "segaCD", "32x": "sega32x", gg: "segaGG", sms: "segaMS", sg1000: "segaMS" };

/** A game file outside the emulator's own loading (the other Game Boy's), through the same cache. */
export async function fetchRom(url) {
  const hit = await romCache.get(url);
  if (hit) return hit.data;
  const r = await fetch(url, { credentials: "same-origin" });
  if (!r.ok) throw new Error("Couldn't download the other player's game from the server.");
  const data = await r.arrayBuffer();
  romCache.put(url, data);
  return data;
}

export function loadEmulator({ cfg, element, controls, options, volume, color, threads, saveBytes, saveName, saveRtc = 0, hooks = {}, pacing, netplay = false, link = null }) {
  patchGameManager(retroarchExtra(cfg.prefs_video, pacing, baseId(cfg.system?.id), netplay));
  patchMultiDisc();
  romCache.dropOldEjsCache();

  // link cable: the second Game Boy's game, unpacked next to the first (see checkCompression)
  window.__rcadeLinkRom = link?.rom || null;

  const buttons = Object.fromEntries(HIDDEN_BUTTONS.map((b) => [b, false]));

  Object.assign(window, {
    EJS_player: element,
    EJS_core: cfg.core,
    EJS_controlScheme: CONTROL_SCHEME[baseId(cfg.system?.id)] || "",     // (the Mega Drive: the Genesis pad)
    EJS_gameUrl: cfg.rom_url,
    EJS_gameName: cfg.rom_name.replace(/\.[^.]+$/, ""),
    EJS_gameID: cfg.game.id,
    EJS_biosUrl: cfg.bios_url || "",
    // bins of a cue sheet / discs of a playlist, placed next to the main file
    EJS_externalFiles: cfg.external_files || {},
    // EmulatorJS writes a CD cue sheet for an unzipped game whenever the core lists .cue or
    // .m3u, and boots that instead of the game. Only disc systems want it: the Amstrad CPC
    // (cap32 takes .m3u disk lists) got a cue it can't read and sat at BASIC's "Ready".
    EJS_disableCue: cfg.system?.disc ? undefined : true,
    EJS_pathtodata: cfg.ejs_path || EJS_DATA,
    EJS_startOnLoaded: true,
    EJS_threads: !!threads,
    EJS_defaultControls: controls,
    EJS_defaultOptions: options,
    EJS_disableLocalStorage: true,
    EJS_CacheLimit: 0,   // game files are cached by romCache.js instead
    EJS_Buttons: buttons,
    EJS_volume: volume,
    EJS_color: color,
    EJS_backgroundColor: "#000000",
    EJS_noAutoFocus: false,
    EJS_disableAutoLang: false,
    EJS_language: "en-US",
    EJS_DEBUG_XX: window.RCADE_DEBUG === true,   // set window.RCADE_DEBUG = true to see RetroArch's log
  });

  return new Promise((resolve, reject) => {
    window.__rcadeHooks = {
      // battery save from the server goes in before the core boots
      saveDatabaseLoaded: (FS) => {
        // a sync game: patched cores that read their own clock or files at
        // boot (arcade clock chips, random seeds, high-score tables) use fixed
        // values instead, so every player's machine starts out identical
        if (netplay) try { FS.writeFile("/rcade_netplay", "1"); } catch (e) { console.warn(e); }
        // two machines on a cable: what the core reads to set up the second one (cores/patches/gambatte.py, mgba.py, genesis_plus_gx.py, mednafen_ngp.py, handy.py, mednafen_wswan.py)
        if (link) FS.writeFile("/rcade_link", `${LINK_ROM}\n${Math.floor(Date.now() / 1000)}\n`);
        if (!saveBytes || !saveName) return;
        if (saveName.endsWith(PACK_EXT)) {   // PSP: the game's memory-stick folders
          try { unpackSaves(FS, saveBytes); } catch (e) { console.warn("could not pre-load save", e); }
          return;
        }
        try {
          let cur = "";
          for (const part of `/data/saves/${saveName}`.split("/").slice(1, -1)) {
            cur += "/" + part;
            try { FS.mkdir(cur); } catch {}
          }
          FS.writeFile(`/data/saves/${saveName}`, saveBytes);
          writeRtc(FS, `/data/saves/${saveName}`, saveRtc);
        } catch (e) { console.warn("could not pre-load save", e); }
      },
      ...hooks,
    };
    window.EJS_ready = () => resolve(window.EJS_emulator);
    const s = document.createElement("script");
    s.src = (cfg.ejs_path || EJS_DATA) + "loader.js";
    s.onerror = () => reject(new Error("Could not load the emulator"));
    document.body.appendChild(s);
  });
}

/** A Game Boy cartridge's clock goes in a file beside its save, which the core reads with it:
 *  the moment the clock stood at zero, in unix seconds (8 bytes). */
export function writeRtc(FS, savePath, rtc) {
  if (!rtc) return;
  const d = new DataView(new ArrayBuffer(8));
  d.setUint32(0, rtc >>> 0, true);
  d.setUint32(4, Math.floor(rtc / 4294967296), true);
  FS.writeFile(savePath.replace(/\.[^./]+$/, "") + ".rtc", new Uint8Array(d.buffer));
}

/** Set it in the running core (the frontend reloads only the save memory from files). */
export function setRtc(M, rtc) {
  if (!rtc || M._rcade_memory_size?.(1) !== 8) return;
  if (M.rcadeNative) {      // the desktop app's engine
    const d = new DataView(new ArrayBuffer(8));
    d.setUint32(0, rtc >>> 0, true);
    d.setUint32(4, Math.floor(rtc / 4294967296), true);
    M.rcadeMemSet(1, 0, new Uint8Array(d.buffer));
    return;
  }
  const d = new DataView(M.HEAPU8.buffer, M._rcade_memory_ptr(1), 8);
  d.setUint32(0, rtc >>> 0, true);
  d.setUint32(4, Math.floor(rtc / 4294967296), true);
}

/** That moment as the running core has it; 0 when the cartridge has no clock.
 *  (A promise in the desktop app, whose engine answers asynchronously.) */
export function readRtc(M) {
  if (M._rcade_memory_size?.(1) !== 8) return 0;
  if (M.rcadeNative) return M.rcadeMem(1).then((b) => {
    if (b?.length !== 8) return 0;
    const d = new DataView(b.buffer, b.byteOffset, 8);
    return d.getUint32(4, true) * 4294967296 + d.getUint32(0, true);
  });
  const d = new DataView(M.HEAPU8.buffer, M._rcade_memory_ptr(1), 8);
  return d.getUint32(4, true) * 4294967296 + d.getUint32(0, true);
}

/** Parse EmulatorJS's core option dump: "key|default; v1|v2|v3" per line. */
export function parseCoreOptions(text) {
  if (!text) return [];
  const out = [];
  for (const line of text.split("\n")) {
    const [head, vals] = line.split("; ");
    if (!vals) continue;
    const [key, def] = head.split("|");
    const values = vals.split("|").map((v) => v.replace("(Default) ", ""));
    if (values.length < 2) continue;
    out.push({ key, def: def ?? values[0], values });
  }
  return out;
}

// Core options never shown or applied: cheat devices, menu-only toggles that
// just reveal other options, and the settings RetroAchievements forbids in
// hardcore (rcheevos rc_libretro): hiding SNES layers, clipping or
// transparency (see-through walls), forcing a region (changes game speed)
// and Genesis lock-on cartridges (Game Genie, Action Replay).
// RcadeStation exposes no way to alter game memory.
// Also thread counts for cores built without threads: DeSmuME's "CPU cores"
// above 1 froze the page for good (it waits on worker threads that can't exist).
export const BLOCKED_OPTION = /(^desmume_num_cores$|game_?genie|_genie$|cheat|show_adv|advanced_options|show_.*options|^snes9x_layer_|^snes9x_gfx_(clip|transp)$|^snes9x_region$|^fceumm_region$|^genesis_plus_gx(_wide)?_(lock_on|region_detect)$|^fbneo-neogeo-mode$|^fbneo-allow-patched-romsets$)/i;

/** Options fixed while a game is played in sync (rollback multiplayer): settings whose effects
 *  aren't all in the save state, so a rollback can't replay them exactly and the players' states
 *  drift apart (each drift check then re-sends the whole state). FCEUmm's High/Very High sound
 *  keeps a 160 KB sample buffer out of its states: in a native rollback test, Contra's states
 *  differed in 2,738 of 3,000 frames with it, none on Low. Hidden from the game menu meanwhile. */
// (lockstep netplay in the desktop app, engine/step.rs: Flycast's threaded rendering and
// Dolphin's dual core make each run of a game a little different, so neither stays in step)
export const SYNC_OPTIONS = { fceumm_sndquality: "Low", reicast_threaded_rendering: "disabled", dolphin_main_cpu_thread: "disabled",
  // (Saturn in lockstep: yabause's auto frame skip goes by the clock, so each machine would skip
  // different frames)
  yabause_frameskip: "disabled" };

/** Drop blocked keys from a set of core options (saved prefs, or a host's). */
export const allowedOptions = (opts) => Object.fromEntries(Object.entries(opts || {}).filter(([k]) => !BLOCKED_OPTION.test(k)));

// Highlights shown first in the in-game menu (if the running core has them).
export const HIGHLIGHTS = {
  fceumm_overclocking: "Overclock (removes slowdown)",
  fceumm_nospritelimit: "No sprite limit (less flicker)",
  fceumm_palette: "Color palette",
  nestopia_overclock: "Overclock (removes slowdown)",
  nestopia_nospritelimit: "No sprite limit (less flicker)",
  snes9x_overclock_cycles: "CPU overclock (less slowdown)",
  snes9x_overclock_superfx: "SuperFX overclock",
  snes9x_reduce_sprite_flicker: "Reduce sprite flicker",
  snes9x_blargg: "NTSC filter",
  genesis_plus_gx_overclock: "CPU overclock (less slowdown)",
  genesis_plus_gx_no_sprite_limit: "No sprite limit (less flicker)",
  genesis_plus_gx_blargg_ntsc_filter: "NTSC filter",
  genesis_plus_gx_lcd_filter: "LCD ghosting",
  picodrive_overclk68k: "68K overclock",
  picodrive_sprlim: "No sprite limit",
  pce_nospritelimit: "No sprite limit (less flicker)",
  pce_ocmultiplier: "CPU overclock",
  mgba_color_correction: "Color correction",
  mgba_interframe_blending: "LCD ghosting",
  gambatte_gb_colorization: "Game Boy colorization",
  gambatte_gb_internal_palette: "Game Boy palette",
  gambatte_mix_frames: "LCD ghosting",
  pcsx_rearmed_psxclock: "CPU clock (higher = less slowdown)",
  pcsx_rearmed_dithering: "Dithering",
  pcsx_rearmed_frameskip_type: "Frame skip",
  "mupen64plus-43screensize": "Internal resolution",
  "mupen64plus-aspect": "Aspect (widescreen hack)",
  "mupen64plus-CountPerOp": "CPU speed (CountPerOp, lower = faster)",
  "mupen64plus-Framerate": "Framerate",
  "fbneo-cpu-speed-adjust": "CPU overclock",
  "fbneo-frameskip": "Frame skip",
  melonds_screen_layout: "Screen layout",
  melonds_swapscreen_mode: "Swap screens",
  desmume_screens_layout: "Screen layout",
  desmume_frameskip: "Frame skip",
  opera_cpu_overclock: "CPU overclock",
  yabause_frameskip: "Frame skip",
  ppsspp_internal_resolution: "Internal resolution",
  ppsspp_frameskip: "Frame skip",
  handy_rot: "Screen rotation",
  vice_autoloadwarp: "Fast loading (disabled = real tape and disk speed)",
};

export function optionLabel(key) {
  if (HIGHLIGHTS[key]) return HIGHLIGHTS[key];
  const k = key.replace(/^[a-z0-9]+(_plus_gx|64plus|_rearmed|_next)?[-_]/i, "");
  return k.replace(/[_-]/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** Cheap content hash (no WebCrypto: it isn't available over plain http). */
export function fnv(bytes) {
  let h = 0x811c9dc5;
  for (let i = 0; i < bytes.length; i++) {
    h ^= bytes[i];
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16) + ":" + bytes.length;
}
