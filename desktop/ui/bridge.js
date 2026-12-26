// Runs before every page in the app's window. On the server's pages it puts
// window.rcadeDesktop in place for the site (frontend/src/lib/desktop.js), and
// shows a small overlay while a game downloads and runs. (The window only ever
// shows the configured server, and only its origin is allowed the commands.)
(function () {
  if (!/^https?:$/.test(location.protocol) || location.hostname === "tauri.localhost") return;
  const SERVER = location.origin;
  const invoke = (cmd, args) => window.__TAURI_INTERNALS__.invoke(cmd, args || {});

  // WebRTC data channels on Linux. WebKitGTK as the distros build it has no
  // RTCPeerConnection; netplay, the link cable and watching need one. This
  // stand-in drives connections the app keeps itself (src-tauri/src/rtc.rs):
  // data channels only, as the site's peers use them.
  // (in this page, and in the player's frame when it asks: rcadeDesktop.installRtc(window))
  if (typeof window.RTCPeerConnection === "undefined" && /Linux/.test(navigator.userAgent)) installRtc(window);
  function installRtc(W) {
    if (typeof W.RTCPeerConnection !== "undefined") return;
    const I = window.__TAURI_INTERNALS__;
    // a Tauri channel, its messages handed on in the order they were sent
    const channel = (fn) => {
      let next = 0; const held = new Map();
      const id = I.transformCallback((r) => {
        if (!r || r.end) return;
        held.set(r.index, r.message);
        while (held.has(next)) { const m = held.get(next); held.delete(next); next++; try { fn(m); } catch (e) { console.error(e); } }
      });
      return `__CHANNEL__:${id}`;
    };
    const toB64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); };
    // (made with that window's own types: the page checks `instanceof ArrayBuffer`)
    const fromB64 = (b) => { const s = atob(b), u8 = new W.Uint8Array(s.length); for (let i = 0; i < s.length; i++) u8[i] = s.charCodeAt(i); return u8.buffer; };
    const fire = (t, type, props = {}) => { const e = new W.Event(type); Object.assign(e, props); t.dispatchEvent(e); t["on" + type]?.(e); };

    class RcadeDataChannel extends W.EventTarget {
      constructor(label, ordered, ready) {
        super();
        this.label = label; this.ordered = ordered; this.readyState = "connecting";
        this.binaryType = "arraybuffer"; this.bufferedAmount = 0; this.bufferedAmountLowThreshold = 0;
        this.ch = null; this.queue = []; this.sending = false;
        this.ready = ready.then((ch) => { this.ch = ch; return ch; });
      }
      ev(m) {
        if (m.t === "open") { this.readyState = "open"; fire(this, "open"); this.flush(); }
        else if (m.t === "close") { if (this.readyState !== "closed") { this.readyState = "closed"; fire(this, "close"); } }
        else if (m.t === "msg") fire(this, "message", { data: m.s !== undefined ? m.s : fromB64(m.b) });
      }
      send(data) {
        if (this.readyState !== "open") throw new W.DOMException("data channel is not open", "InvalidStateError");
        let msg, n;
        if (typeof data === "string") { msg = { s: data }; n = data.length; }
        else {
          // (isView, not instanceof: the data is made in the player's frame, another realm)
          const u8 = ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : new Uint8Array(data);
          msg = { b: toB64(u8) }; n = u8.length;
        }
        this.queue.push([msg, n]); this.bufferedAmount += n;
        this.flush();
      }
      async flush() {
        if (this.sending || !this.queue.length) return;
        this.sending = true;
        const ch = await this.ready;
        while (this.queue.length) {
          const batch = this.queue.splice(0, 64);
          try { await invoke("rtc_send", { ch, msgs: batch.map((b) => b[0]) }); } catch (e) { this.queue.length = 0; this.bufferedAmount = 0; break; }
          for (const b of batch) this.bufferedAmount -= b[1];
        }
        this.sending = false;
        if (this.bufferedAmount <= this.bufferedAmountLowThreshold) fire(this, "bufferedamountlow");
      }
      close() {
        if (this.readyState === "closed") return;
        this.readyState = "closed";
        this.ready.then((ch) => invoke("rtc_close_channel", { ch })).catch(() => {});
      }
    }

    class RcadePeerConnection extends W.EventTarget {
      constructor(cfg = {}) {
        super();
        this.connectionState = "new"; this.iceConnectionState = "new"; this.signalingState = "stable";
        this.localDescription = null; this.remoteDescription = null;
        this.channels = new Map();
        const ice = (cfg.iceServers || []).flatMap((s) => [].concat(s.urls || []));
        this.q = invoke("rtc_new", { ice, events: channel((m) => this.ev(m)) }).then((id) => { this.id = id; });
      }
      // every call in the order the page made it (like a browser's operation chain)
      op(fn) { const p = this.q.then(() => fn(this.id)); this.q = p.catch(() => {}); return p; }
      ev(m) {
        if (m.t === "ice") fire(this, "icecandidate", { candidate: { ...m.c, toJSON() { return m.c; } } });
        else if (m.t === "state") {
          if (this.connectionState === "closed") return;
          this.connectionState = m.s; this.iceConnectionState = m.s;
          fire(this, "connectionstatechange"); fire(this, "iceconnectionstatechange");
        } else if (m.t === "dc") {
          const dc = new RcadeDataChannel(m.label, m.ordered, Promise.resolve(m.ch));
          this.channels.set(m.ch, dc);
          fire(this, "datachannel", { channel: dc });
        } else this.channels.get(m.ch)?.ev(m);
      }
      createDataChannel(label, o = {}) {
        let dc;
        const ready = this.op((id) => invoke("rtc_channel", {
          pcId: id, label, ordered: o.ordered !== false, maxRetransmits: o.maxRetransmits ?? null,
          events: channel((m) => dc.ev(m)),
        }));
        dc = new RcadeDataChannel(label, o.ordered !== false, ready);
        ready.then((ch) => this.channels.set(ch, dc), () => {});
        return dc;
      }
      createOffer() { return this.op((id) => invoke("rtc_describe", { pcId: id, kind: "offer" })); }
      createAnswer() { return this.op((id) => invoke("rtc_describe", { pcId: id, kind: "answer" })); }
      // (the offer or answer was made here, and is already the local one)
      async setLocalDescription(d) { if (d) this.localDescription = { type: d.type, sdp: d.sdp, toJSON() { return { type: d.type, sdp: d.sdp }; } }; }
      setRemoteDescription(d) {
        this.remoteDescription = { type: d.type, sdp: d.sdp };
        const done = this.op((id) => invoke("rtc_remote", { pcId: id, kind: d.type, sdp: d.sdp }));
        // the other side's addresses that came before it (refused until it's set): added now
        const early = this.earlyIce || [];
        this.earlyIce = null;
        for (const c of early) this.addIceCandidate(c).catch(() => {});
        return done;
      }
      addIceCandidate(c) {
        if (!c || !c.candidate) return Promise.resolve();
        if (!this.remoteDescription) { (this.earlyIce ||= []).push(c); return Promise.resolve(); }
        return this.op((id) => invoke("rtc_candidate", { pcId: id, candidate: c.candidate, sdpMid: c.sdpMid ?? null, sdpMlineIndex: c.sdpMLineIndex ?? null }));
      }
      async getStats() {
        const rtt = await this.op((id) => invoke("rtc_rtt", { pcId: id })).catch(() => null);
        const m = new W.Map();
        if (rtt != null) m.set("pair", { id: "pair", type: "candidate-pair", nominated: true, state: "succeeded", currentRoundTripTime: rtt });
        return m;
      }
      getSenders() { return []; } getReceivers() { return []; } getTransceivers() { return []; }
      close() {
        if (this.connectionState === "closed") return;
        this.connectionState = "closed"; this.signalingState = "closed";
        for (const dc of this.channels.values()) dc.readyState = "closed";
        this.q.then(() => invoke("rtc_close", { pcId: this.id })).catch(() => {});
      }
    }
    W.RTCPeerConnection = RcadePeerConnection;
    W.RTCDataChannel = RcadeDataChannel;
  }

  // The app's own sign-in: a desktop token the site asks its server for (with
  // its cookie), once per server.
  let tokenAsked = null;
  async function ensureToken(fresh = false) {
    // (fresh: a new one even if the app has one, which the server just refused)
    if (!fresh && await invoke("has_token")) return;
    if (!tokenAsked) {
      tokenAsked = (async () => {
        const r = await fetch("/api/desktop/token", { method: "POST", credentials: "same-origin" });
        if (r.status === 401 || r.status === 403) throw new Error("Sign in first, then press Play again.");
        if (!r.ok) throw new Error("The server didn't give the app a sign-in (is it up to date?).");
        const j = await r.json();
        await invoke("set_token", { token: j.token, user: j.user });
      })().finally(() => { tokenAsked = null; });
    }
    return tokenAsked;
  }

  // ---------------------------------------------------------------- the built-in engine
  // (frontend/src/player/native.js: the player page drives it; bytes go raw)
  const bytes = (b) => new Uint8Array(b);        // (made in this page's realm: the player is in a frame)
  const engine = {
    // the engine runs lockstep netplay (engine/step.rs: ["lockstep"], online_save), 0.2.0-alpha.12+
    lockstep: true,
    // LAN Play: PSP wireless (adhoc.rs, alpha.13+) and DS local wireless (netpacket.rs, alpha.14+)
    lan: ["psp", "nds", "dc", "xbox", "gc", "ps2", "ps3", "wiiu", "switch"],   // (dc: online through DCNet, alpha.24+)   // (ps3, wiiu: online through RPCN/Pretendo, alpha.19+)   // (gc, ps2: network adapters, alpha.18+)   // (xbox: System Link through xemu, alpha.16+)   // (LAN Play systems: alpha.13 said true, PSP only)
    // (asks the server which cores it has: signed in first, like start)
    can: async (system, core) => {
      await ensureToken();
      try { return await invoke("engine_can", { system, core }); }
      catch (e) {
        if (String(e) !== "SIGN_IN_AGAIN") return false;
        await ensureToken();
        return invoke("engine_can", { system, core }).catch(() => false);
      }
    },
    start: async (req) => {
      await ensureToken();
      try { return await invoke("engine_start", { req }); }
      catch (e) {
        // the app's sign-in was refused (and dropped): get a new one, once
        if (String(e) !== "SIGN_IN_AGAIN") throw e;
        await ensureToken();
        return invoke("engine_start", { req });
      }
    },
    stop: () => invoke("engine_stop"),
    status: () => invoke("engine_status"),
    romTail: (n) => invoke("engine_rom_tail", { n }),
    input: (port, buttons, analog) => invoke("engine_input", { port, buttons, analog }),
    note: (text) => invoke("page_note", { text }),
    pads: (xbox, all) => invoke("engine_pads", { xbox, all }),
    key: (code, down, character, modifiers) => invoke("engine_key", { code, down, character, modifiers }),
    layout: (rect, ambient) => invoke("engine_layout", { rect, ambient: ambient ?? null }),
    pause: (on) => invoke("engine_pause", { on }),
    volume: (volume) => invoke("engine_volume", { volume }),
    speed: (speed) => invoke("engine_speed", { speed }),
    option: (key, value) => invoke("engine_option", { key, value }),
    shader: (preset, files, smooth) => invoke("engine_shader", { preset, files, smooth }),
    call: (what) => invoke("engine_call", { what }),
    loadState: (data) => window.__TAURI_INTERNALS__.invoke("engine_load_state", bytes(data)),
    // netplay's step mode: a batch of ops and the input ring (+ bytes the ops refer to)
    step: (ops, body) => window.__TAURI_INTERNALS__.invoke("engine_step", bytes(body), { headers: { "rcade-ops": JSON.stringify(ops) } }),
    screenshot: () => invoke("engine_screenshot"),
  };

  // ---------------------------------------------------------------- overlay
  let box = null, timer = null;
  const STAGES = { emulator: "Setting up", game: "Downloading", bios: "BIOS", save: "Your save", starting: "Starting", playing: "Playing on this PC", syncing: "Saving" };
  function fmt(n) {
    if (!n) return "0";
    const u = ["B", "KB", "MB", "GB"]; let i = 0;
    while (n >= 1024 && i < 3) { n /= 1024; i++; }
    return n.toFixed(i > 1 ? 1 : 0) + " " + u[i];
  }
  function ui() {
    if (box) return box;
    box = document.createElement("div");
    box.id = "rcade-desktop-overlay";
    box.setAttribute("role", "status");
    box.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:2147483647;width:340px;padding:14px 16px;border-radius:14px;" +
      "background:rgba(14,12,28,.94);color:#eee;font:14px/1.35 system-ui,sans-serif;box-shadow:0 12px 40px rgba(0,0,0,.5);" +
      "border:1px solid rgba(160,120,255,.35);backdrop-filter:blur(10px)";
    document.documentElement.appendChild(box);
    return box;
  }
  function hide() { if (box) { box.remove(); box = null; } }
  function render(s) {
    const b = ui();
    const pct = s.total ? Math.min(100, Math.round((s.done / s.total) * 100)) : null;
    const err = s.stage === "error";
    b.innerHTML = "";
    const h = document.createElement("div");
    h.style.cssText = "font-weight:600;margin-bottom:4px;" + (err ? "color:#ff8a8a" : "");
    h.textContent = err ? "Couldn't play " + (s.title || "the game") : (STAGES[s.stage] || "Getting ready") + (s.title ? ": " + s.title : "");
    const d = document.createElement("div");
    d.style.cssText = "opacity:.8;font-size:13px";
    d.textContent = err ? s.error : s.detail + (s.total ? ` (${fmt(s.done)} of ${fmt(s.total)})` : "");
    b.append(h, d);
    if (pct !== null && !err) {
      const bar = document.createElement("div");
      bar.style.cssText = "margin-top:8px;height:6px;border-radius:3px;background:rgba(255,255,255,.12);overflow:hidden";
      const fill = document.createElement("div");
      fill.style.cssText = `height:100%;width:${pct}%;background:linear-gradient(90deg,#ff4fd8,#7a5cff,#33d1ff)`;
      bar.append(fill);
      b.append(bar);
    }
    if (err) {
      const x = document.createElement("button");
      x.textContent = "OK";
      x.style.cssText = "margin-top:10px;padding:6px 14px;border-radius:8px;border:0;background:#7a5cff;color:#fff;cursor:pointer";
      x.onclick = hide;
      b.append(x);
      x.focus();
    }
  }
  let lastPlay = null, playRetried = false;   // (the last Play, tried again once after a refused sign-in)
  function watch() {
    clearInterval(timer);
    timer = setInterval(async () => {
      let s;
      try { s = await invoke("play_status"); } catch { return; }
      if (s.stage === "done" && !s.busy) { clearInterval(timer); hide(); return; }
      if (s.stage === "error") {
        clearInterval(timer);
        // the server refused the app's sign-in (the app dropped it): a new one, and Play again, once
        if (s.error === "SIGN_IN_AGAIN" && lastPlay && !playRetried) {
          play(lastPlay, true).catch((e) => render({ stage: "error", error: e.message || String(e) }));
          return;
        }
        render(s);
        return;
      }
      if (s.busy) render(s);
    }, 400);
  }

  async function play({ gameId, slot = null, fresh = false, lobby = null, lan = null, ice = [] } = {}, retry = false) {
    lastPlay = { gameId, slot, fresh, lobby, lan, ice };
    playRetried = retry;
    await ensureToken(retry);
    // (lobby: this PC hosts it, streaming the emulator program's window to the guests)
    await invoke("play", { req: { gameId: Number(gameId), server: SERVER, slot, fresh, lobby, lan, ice: (ice || []).flatMap((s) => s?.urls ? [].concat(s.urls) : typeof s === "string" ? [s] : []) } });
    watch();
  }

  // Controllers on Linux: the app reads them itself (src-tauri/src/pad.rs, PadSnap) and the
  // site's pages read them from here, not from the web view, whose reading of an Xbox pad froze
  // now and then with a button left held (dialogs ignored the player's presses). Shaped as
  // navigator.getGamepads() gives them; lib/padfix.js puts them in its place.
  let padList = null;
  if (/Linux/.test(navigator.userAgent)) {
    const I = window.__TAURI_INTERNALS__;
    let newest = -1;
    const id = I.transformCallback((r) => {
      // (each reading replaces the last: one that comes after a newer one is dropped)
      if (!r || r.end) return;
      const snaps = r.message !== undefined ? r.message : r;
      if (typeof r.index === "number") { if (r.index <= newest) return; newest = r.index; }
      if (!Array.isArray(snaps)) { padList = null; return; }
      const t = performance.now();
      padList = snaps.map((s) => ({
        id: s.id, index: s.index, connected: true, mapping: "standard", timestamp: t,
        axes: s.axes.slice(),
        buttons: s.buttons.map((v) => ({ value: v, pressed: v > 0.5, touched: v > 0 })),
        vibrationActuator: null,
      }));
    });
    invoke("pad_feed", { on: `__CHANNEL__:${id}` }).catch(() => { padList = null; });
  }

  window.rcadeDesktop = {
    // (null until the app's first reading: then the web view's own)
    nativePads: () => padList,
    engine,
    version: __VERSION__,
    platform: __PLATFORM__,
    winHost: true,   // (Windows hosts streams, alpha.17+)
    systems: __SYSTEMS__,
    native: __NATIVE__,   // (settings update it)
    play,
    settings: () => invoke("open_settings"),
    toggleFullscreen: () => invoke("toggle_fullscreen"),
    isFullscreen: () => invoke("is_fullscreen"),
    quit: () => invoke("quit_app"),
    openInBrowser: (url) => invoke("open_in_browser", { url }),
    changeServer: () => invoke("change_server"),
    // the WebRTC stand-in for the player's frame (Linux; see installRtc)
    installRtc: (w) => { if (/Linux/.test(navigator.userAgent)) installRtc(w); },
    _watch: watch,
  };

  // ---- updates: the server offers a newer app → a box with one button
  let upBox = null;
  function upUi() {
    if (upBox) return upBox;
    upBox = document.createElement("div");
    upBox.id = "rcade-desktop-update";
    upBox.setAttribute("role", "status");
    upBox.style.cssText = "position:fixed;left:18px;bottom:18px;z-index:2147483646;width:330px;padding:14px 16px;border-radius:14px;" +
      "background:rgba(14,12,28,.94);color:#eee;font:14px/1.35 system-ui,sans-serif;box-shadow:0 12px 40px rgba(0,0,0,.5);" +
      "border:1px solid rgba(160,120,255,.35);backdrop-filter:blur(10px)";
    document.documentElement.appendChild(upBox);
    return upBox;
  }
  function upHide() { if (upBox) { upBox.remove(); upBox = null; } }
  function upButton(label, primary, onclick) {
    const b = document.createElement("button");
    b.textContent = label;
    b.style.cssText = "margin:10px 8px 0 0;padding:6px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;" +
      (primary ? "background:#7a5cff" : "background:rgba(255,255,255,.12)");
    b.onclick = onclick;
    return b;
  }
  function upRender(o, { busy = null, error = null } = {}) {
    const b = upUi();
    b.replaceChildren();
    const h = document.createElement("div");
    h.style.cssText = "font-weight:600;margin-bottom:4px;" + (error ? "color:#ff8a8a" : "");
    h.textContent = error ? "The update didn't work" : busy ? "Updating RcadeStation" : "An update for the app is ready";
    const d = document.createElement("div");
    d.style.cssText = "opacity:.8;font-size:13px";
    d.textContent = error || (busy ? busy.text : `Version ${o.version} (you have ${o.current}). It takes a moment, and the app starts again by itself.`);
    b.append(h, d);
    if (busy && busy.pct !== null) {
      const bar = document.createElement("div");
      bar.style.cssText = "margin-top:8px;height:6px;border-radius:3px;background:rgba(255,255,255,.12);overflow:hidden";
      const fill = document.createElement("div");
      fill.style.cssText = `height:100%;width:${busy.pct}%;background:linear-gradient(90deg,#ff4fd8,#7a5cff,#33d1ff)`;
      bar.append(fill);
      b.append(bar);
    }
    if (!busy) {
      b.append(upButton(error ? "Try again" : "Update now", true, () => upInstall(o)));
      b.append(upButton(error ? "Close" : "Later", false, () => { sessionStorage.setItem("rcadeUpdateLater", o.version); upHide(); }));
    }
  }
  async function upInstall(o) {
    upRender(o, { busy: { text: o.auto ? `Version ${o.version} is out: downloading…` : "Downloading…", pct: 0 } });
    const t = setInterval(async () => {
      try {
        const s = await invoke("update_status");
        if (s.stage === "download") upRender(o, { busy: { text: `Downloading… ${fmt(s.done)} of ${fmt(s.total)}`, pct: s.total ? Math.round(100 * s.done / s.total) : 0 } });
        if (s.stage === "install") upRender(o, { busy: { text: "Installing… the app closes and starts again by itself.", pct: null } });
      } catch {}
    }, 400);
    try {
      await invoke("update_install");
    } catch (e) {
      clearInterval(t);
      const msg = e?.message || String(e);
      // (a game started meanwhile: the next check, once it's over)
      if (o.auto && /Close the game/.test(msg)) { upHide(); return; }
      upRender(o, { error: msg });
    }
  }
  // a game is up (the site's player, or an emulator the app started): no update over it
  async function upPlaying() {
    if (document.querySelector('iframe[src*="/player/"]')) return true;
    try { return !!(await invoke("play_status"))?.busy; } catch { return false; }
  }
  async function upCheck() {
    // (not over a game, and not in a frame)
    if (window.top !== window || location.pathname.startsWith("/player")) return;
    if (upBox) return;
    let o = null;
    // (the app's own sign-in first: before any game was played it has none, and the check needs it;
    // not signed in yet, no check)
    try { await ensureToken(); o = await invoke("update_check"); } catch { return; }
    if (!o) return;
    // a new version installs by itself and the app starts again (not over a game: then at a
    // later check, every 10 minutes); the Linux packages ask for the password, so they ask first
    if (o.auto) {
      if (await upPlaying()) return;
      upInstall(o);
      return;
    }
    if (sessionStorage.getItem("rcadeUpdateLater") === o.version) return;
    upRender(o);
  }
  addEventListener("DOMContentLoaded", () => {
    setTimeout(upCheck, 4000);
    setInterval(upCheck, 10 * 60 * 1000);
  });

  // Alt+Enter / F11: the app's window full screen or not. The keys pressed in the site's own
  // frames (the player) don't reach this page: each frame gets the same listener as it loads.
  function fsKey(e) {
    if ((e.altKey && e.key === "Enter") || (e.key === "F11" && !e.altKey && !e.ctrlKey)) {
      e.preventDefault();
      if (!e.repeat) invoke("toggle_fullscreen").catch(() => {});
    }
  }
  document.addEventListener("load", (e) => {
    if (e.target?.tagName !== "IFRAME") return;
    try {
      const w = e.target.contentWindow;
      if (w && !w.__rcadeFsKey) { w.__rcadeFsKey = 1; w.addEventListener("keydown", fsKey); }
    } catch { /* another site's frame */ }
  }, true);
  // Ctrl+, opens the app's settings
  addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === ",") { e.preventDefault(); invoke("open_settings"); }
    fsKey(e);
  });
  // a game is already running (the page reloaded), or an rcadestation:// link waits for the sign-in
  addEventListener("DOMContentLoaded", async () => {
    try { if ((await invoke("play_status")).busy) watch(); } catch {}
    try {
      const info = await invoke("app_info");
      if (info.pending) play({ gameId: info.pending }).catch((e) => render({ stage: "error", error: e.message || String(e) }));
    } catch {}
  });
})();
