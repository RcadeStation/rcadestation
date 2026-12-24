// Multiplayer transport. The host's player runs the emulator and streams the
// canvas + game audio to each guest over WebRTC; guests send their controller
// state back over a data channel. The site server only relays signaling.

import { addIce, remoteSet } from "./iceQueue.js";

const ICE = [{ urls: "stun:stun.l.google.com:19302" }, { urls: "stun:stun1.l.google.com:19302" }];

// ------------------------------------------------------------------ signaling
export function signaling(lobbyId, onSignal) {
  let ws, closed = false, queue = [];
  let handler = onSignal;
  const open = () => {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`);
    ws.onopen = () => {
      ws.send(JSON.stringify({ t: "attach", lobby: lobbyId, tab: sessionStorage.rcadeTab || "" }));
      for (const m of queue.splice(0)) ws.send(m);
    };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.t === "signal") handler?.(m.from, m.data);
    };
    ws.onclose = () => { if (!closed) setTimeout(open, 1500); };
  };
  open();
  const raw = (obj) => {
    const s = JSON.stringify(obj);
    if (ws?.readyState === 1) ws.send(s); else queue.push(s);
  };
  return {
    signal: (to, data) => raw({ t: "signal", to, data }),
    send: (t, data = {}) => raw({ t, ...data }),
    close: () => { closed = true; ws?.close(); },
    setHandler: (fn) => { handler = fn; },
    state: () => ({ ready: ws?.readyState, queued: queue.length }),
  };
}

// ------------------------------------------------------------------ audio tap
/** Call before the emulator creates its AudioContext: mirrors everything that
 *  plays to the speakers into a MediaStream we can send to guests. */
export function tapAudio() {
  if (window.__rcadeAudioTap) return;
  window.__rcadeAudioTap = { stream: null };
  const orig = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (dest, ...rest) {
    const r = orig.call(this, dest, ...rest);
    try {
      if (dest instanceof AudioDestinationNode) {
        const ctx = dest.context;
        if (!ctx.__rcadeTap) {
          ctx.__rcadeTap = ctx.createMediaStreamDestination();
          window.__rcadeAudioTap.stream = ctx.__rcadeTap.stream;
        }
        orig.call(this, ctx.__rcadeTap);
      }
    } catch {}
    return r;
  };
}

// ------------------------------------------------------------------ codec choice
let h264hw = null;
async function h264Hardware() {
  if (h264hw !== null) return h264hw;
  try {
    const r = await navigator.mediaCapabilities.encodingInfo({
      type: "webrtc",
      video: { contentType: "video/H264", width: 640, height: 480, bitrate: 4_000_000, framerate: 60 },
    });
    h264hw = !!(r.supported && r.powerEfficient);
  } catch { h264hw = false; }
  return h264hw;
}

// ------------------------------------------------------------------ host
export function host({ lobbyId, canvas, onInput, onGuests, ice }) {
  const iceServers = ice?.length ? ice : ICE;
  const peers = new Map(); // userId -> {pc, dc, slot}
  const video = canvas.captureStream(60);

  const sig = signaling(lobbyId, async (from, data) => {
    const peer = peers.get(from);
    if (data.hello) {
      const slot = Math.max(1, Math.min(3, Number(data.slot) || 1));
      // an attempt is already under way (or working): let it finish
      if (peer && peer.pc.connectionState !== "failed" && peer.pc.connectionState !== "closed" &&
          (peer.pc.connectionState === "connected" || Date.now() - peer.started < 15000)) return;
      if (peer) drop(from);
      await connect(from, slot, data.name);
    } else if (data.sid && peer?.sid !== data.sid) {
      return; // belongs to an older attempt
    } else if (data.answer) {
      try { await peer?.pc.setRemoteDescription(data.answer); await remoteSet(peer?.pc); } catch (e) { console.warn("answer", e); }
    } else if (data.candidate) {
      await addIce(peer?.pc, data.candidate);
    } else if (data.bye) {
      drop(from);
    }
  });

  async function connect(uid, slot, name) {
    const pc = new RTCPeerConnection({ iceServers });
    const sid = Math.random().toString(36).slice(2, 10);
    const peer = { pc, dc: null, slot, name, sid, started: Date.now() };
    peers.set(uid, peer);
    for (const t of video.getVideoTracks()) { t.contentHint = "motion"; pc.addTrack(t, video); }
    // the game's sound (tapAudio); lost by mistake in 92aa1b2, so guests heard
    // nothing. A guest can knock before the game has made any sound (no track
    // yet): the slot is there from the start and gets the track when it comes.
    const audioSender = pc.addTransceiver("audio", { direction: "sendonly", streams: [video] }).sender;
    const giveSound = () => {
      const t = window.__rcadeAudioTap?.stream?.getAudioTracks()[0];
      if (t) { audioSender.replaceTrack(t).catch(() => {}); return true; }
      return false;
    };
    if (!giveSound()) {
      const wait = setInterval(() => { if (giveSound() || pc.connectionState === "closed") clearInterval(wait); }, 500);
    }
    // Use H.264 only where the browser can hardware-encode it ("power efficient");
    // otherwise keep the default (VP8), which is the faster software encoder.
    if (await h264Hardware()) {
      try {
        const caps = RTCRtpSender.getCapabilities?.("video")?.codecs || [];
        const pref = [...caps].sort((a, b) => (/h264/i.test(b.mimeType) ? 1 : 0) - (/h264/i.test(a.mimeType) ? 1 : 0));
        for (const tr of pc.getTransceivers()) if (tr.sender.track?.kind === "video") tr.setCodecPreferences(pref);
      } catch {}
    }
    // prefer low latency over quality
    for (const s of pc.getSenders()) {
      if (s.track?.kind === "video") {
        const p = s.getParameters();
        p.degradationPreference = "maintain-framerate";
        // 480p is 2x a NES/SNES/Genesis screen: no visible loss for retro games,
        // and far less encoding work, so a steadier 60 fps with less lag
        const down = Math.max(1, (canvas.height || 480) / 480);
        p.encodings = [{ ...(p.encodings?.[0] || {}), maxBitrate: 6_000_000, maxFramerate: 60, scaleResolutionDownBy: down }];
        s.setParameters(p).catch(() => {});
      }
    }
    const dc = pc.createDataChannel("input", { ordered: true });
    peer.dc = dc;
    dc.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.s) for (const [i, v] of m.s) onInput(slot, i, v);   // full or partial state
    };
    pc.onicecandidate = (e) => e.candidate && sig.signal(uid, { candidate: e.candidate, sid });
    pc.onconnectionstatechange = () => {
      if (peers.get(uid)?.pc !== pc) return; // superseded
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) {
        releaseAll(slot);
        if (pc.connectionState !== "disconnected") drop(uid);
      }
      report();
    };
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    sig.signal(uid, { offer: pc.localDescription, sid });
    report();
  }

  function releaseAll(slot) { for (let i = 0; i < 24; i++) onInput(slot, i, 0); }
  function drop(uid) {
    const p = peers.get(uid);
    if (!p) return;
    releaseAll(p.slot);
    try { p.pc.close(); } catch {}
    peers.delete(uid);
    report();
  }
  function report() {
    onGuests?.([...peers.values()].map((p) => ({ slot: p.slot, name: p.name, state: p.pc.connectionState })));
  }

  async function stats() {
    const out = [];
    for (const p of peers.values()) {
      const row = { slot: p.slot };
      try {
        const rep = await p.pc.getStats();
        rep.forEach((r) => {
          if (r.type === "candidate-pair" && r.nominated && r.currentRoundTripTime != null) row.rtt = Math.round(r.currentRoundTripTime * 1000);
          if (r.type === "outbound-rtp" && r.kind === "video") {
            row.fps = r.framesPerSecond; row.w = r.frameWidth; row.h = r.frameHeight;
            row.encoder = r.encoderImplementation;
            if (r.qualityLimitationReason && r.qualityLimitationReason !== "none") row.limited = r.qualityLimitationReason;
          }
        });
      } catch {}
      out.push(row);
    }
    return out;
  }
  window.__rcadeHost = { peers, debug: () => [...peers.entries()].map(([u, p]) => ({ u, slot: p.slot, pc: p.pc.connectionState, dc: p.dc?.readyState })) };
  return {
    stats,
    end() {
      for (const uid of [...peers.keys()]) { sig.signal(uid, { bye: true }); drop(uid); }
      sig.send("end");
      setTimeout(() => sig.close(), 300);
    },
  };
}

// ------------------------------------------------------------------ guest
export function guest({ lobbyId, hostId, slot, name, onStream, onState, ice }) {
  const iceServers = ice?.length ? ice : ICE;
  let pc = null, dc = null, hello, sid = null;

  const sig = signaling(lobbyId, async (from, data) => {
    if (from !== hostId) return;
    if (data.offer) {
      pc?.close();
      dc = null;
      sid = data.sid;
      pc = new RTCPeerConnection({ iceServers });
      const mine = pc;
      const stream = new MediaStream();
      pc.ontrack = (e) => {
        // play frames as soon as they arrive instead of buffering for smoothness
        try { e.receiver.jitterBufferTarget = 0; } catch {}
        try { e.receiver.playoutDelayHint = 0; } catch {}
        stream.addTrack(e.track);
        onStream(stream);
      };
      pc.ondatachannel = (e) => { dc = e.channel; dc.onopen = () => onState("connected"); };
      pc.onicecandidate = (e) => e.candidate && sig.signal(hostId, { candidate: e.candidate, sid: data.sid });
      pc.onconnectionstatechange = () => {
        if (pc !== mine) return; // an older attempt
        onState(pc.connectionState);
        if (pc.connectionState === "failed") startHello();
      };
      await pc.setRemoteDescription(data.offer);
      await remoteSet(pc);
      const ans = await pc.createAnswer();
      await pc.setLocalDescription(ans);
      sig.signal(hostId, { answer: pc.localDescription, sid: data.sid });
      stopHello();
    } else if (data.sid && data.sid !== sid) {
      return; // from an older attempt
    } else if (data.candidate) {
      await addIce(pc, data.candidate);
    } else if (data.bye) {
      onState("host-left");
    }
  });

  // keep knocking until the host (whose game may still be loading) answers
  function startHello() {
    stopHello();
    const knock = () => sig.signal(hostId, { hello: true, slot, name });
    knock();
    hello = setInterval(knock, 2000);
  }
  function stopHello() { clearInterval(hello); }
  startHello();

  const api = {
    debug: () => ({ pc: pc?.connectionState, dc: dc?.readyState }),
    async stats() {
      const row = {};
      try {
        const rep = await pc.getStats();
        rep.forEach((r) => {
          if (r.type === "candidate-pair" && r.nominated && r.currentRoundTripTime != null) row.rtt = Math.round(r.currentRoundTripTime * 1000);
          if (r.type === "inbound-rtp" && r.kind === "video") {
            row.fps = r.framesPerSecond; row.w = r.frameWidth; row.h = r.frameHeight; row.dropped = r.framesDropped;
            if (r.jitterBufferEmittedCount) row.buffer = Math.round((r.jitterBufferDelay / r.jitterBufferEmittedCount) * 1000);
          }
        });
      } catch {}
      return row;
    },
    sendState(pairs) { if (dc?.readyState === "open") dc.send(JSON.stringify({ s: pairs })); },
    leave() { stopHello(); sig.signal(hostId, { bye: true }); pc?.close(); setTimeout(() => sig.close(), 200); },
  };
  window.__rcadeGuest = api; // for troubleshooting from the console
  return api;
}
