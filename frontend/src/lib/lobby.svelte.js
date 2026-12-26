// Multiplayer lobby client: one WebSocket for the whole site, reconnecting
// automatically. The game itself connects separately (see player/netplay.js).
import { app, navigate, toast, route } from "./state.svelte.js";
import { chime } from "./chime.js";
import { onRelayMessage, loadRelays } from "./relay.svelte.js";

export const lobby = $state({
  connected: false,
  lobbies: [],
  current: null, // lobby we're in
  chat: [],
  wchat: [], // chat between a player and their spectators (watch TV)
  users: [], // everyone registered, with online status and what they're playing
  invites: [], // invitations waiting for an answer
  invited: {}, // user id -> time we invited them (for the "Invited" label)
});

export function acceptInvite(inv) {
  lobby.invites = lobby.invites.filter((i) => i.id !== inv.id);
  if (app.playing) {
    // finish the current game properly (saves your place), then join
    window.dispatchEvent(new CustomEvent("rcade:request-exit"));
    const wait = setInterval(() => {
      if (!app.playing) { clearInterval(wait); send("join", { id: inv.lobby.id }); }
    }, 200);
    setTimeout(() => clearInterval(wait), 15000);
  } else {
    send("join", { id: inv.lobby.id });
  }
}

export function declineInvite(inv) {
  lobby.invites = lobby.invites.filter((i) => i.id !== inv.id);
  send("invite-decline", { from: inv.from.id });
}

let ws = null;
// one id per browser tab, so the same account open elsewhere isn't pulled into games
export const TAB = sessionStorage.rcadeTab || (sessionStorage.rcadeTab = Math.random().toString(36).slice(2, 12));
let retry = 0;
let wanted = false;

export function connectLobby() {
  wanted = true;
  if (ws && ws.readyState <= 1) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/api/ws`);
  // (app: the RcadeStation desktop app, whose engine some games can't mix with the browser's)
  ws.onopen = () => { lobby.connected = true; retry = 0; ws.send(JSON.stringify({ t: "hello", tab: TAB, app: !!window.rcadeDesktop?.engine, lockstep: !!window.rcadeDesktop?.engine?.lockstep, lan: window.rcadeDesktop?.engine?.lan || false })); };
  ws.onclose = () => {
    lobby.connected = false;
    ws = null;
    if (wanted && app.user) setTimeout(connectLobby, Math.min(8000, 500 * 2 ** retry++));
  };
  ws.onmessage = (e) => handle(JSON.parse(e.data));
}

export function disconnectLobby() {
  wanted = false;
  ws?.close();
}

/** Systems whose games can be joined by a link cable (on this server's cores); with
 *  a system, only those whose games plug into its games (Game Boy Advance, Game Gear and Neo Geo Pocket games link
 *  only with each other). */
export const linkSystems = (withSystem = null) => {
  const cable = withSystem && app.systems.find((s) => s.id === withSystem)?.link;
  return app.systems.filter((s) => s.link && (!cable || s.link === cable)).map((s) => s.id);
};

/** Systems that play LAN Play (lobby.py LAN_SYSTEMS): their own console each, linked wirelessly. */
export const LAN_SYSTEMS = ["psp", "nds", "dc", "xbox", "gc", "ps2", "ps3", "wiiu", "switch"];
const engineLan = () => { const l = window.rcadeDesktop?.engine?.lan; return Array.isArray(l) ? l : l ? ["psp"] : []; };
export const lanSystems = () => app.systems.filter((s) => LAN_SYSTEMS.includes(s.variant_of || s.id) && engineLan().includes(s.variant_of || s.id)).map((s) => s.id);
/** This app plays LAN Play games (the desktop app 0.2.0-alpha.13+). */
export const canLan = () => !!window.rcadeDesktop?.engine?.lan;

/** Watch what another user is playing (input sync: no video stream). */
export function watchUser(userId) {
  send("watch", { user_id: userId });
}

export function send(t, data = {}) {
  if (ws?.readyState === 1) ws.send(JSON.stringify({ t, ...data }));
  else toast("Reconnecting to the multiplayer server…", "error");
}

function handle(m) {
  switch (m.t) {
    case "me":
      lobby.current = m.lobby;
      lobby.chat = m.chat || [];
      loadRelays();   // turns waiting on you (after a reload or reconnect)
      break;
    case "relays":
    case "relay-turn":
    case "relay-chat":
    case "relay-request":
      onRelayMessage(m);
      break;
    case "invite":
      lobby.invites = [...lobby.invites.filter((i) => i.lobby.id !== m.lobby.id), m];
      setTimeout(() => (lobby.invites = lobby.invites.filter((i) => i.id !== m.id)), Math.max(5000, m.expires * 1000 - Date.now()));
      break;
    case "invited":
      lobby.invited = { ...lobby.invited, [m.user_id]: Date.now() };
      toast("Invite sent");
      setTimeout(() => { const { [m.user_id]: _, ...rest } = lobby.invited; lobby.invited = rest; }, 15000);
      break;
    case "info":
      toast(m.msg);
      break;
    case "presence":
      lobby.users = m.users;
      break;
    case "lobbies":
      lobby.lobbies = m.lobbies;
      break;
    case "lobby": {
      const fresh = !lobby.current || lobby.current.id !== m.lobby.id;
      lobby.current = m.lobby;
      if (m.chat) lobby.chat = m.chat;
      if (fresh) navigate(`/multiplayer/${m.lobby.id}`);
      break;
    }
    case "chat":
      if (lobby.current?.id === m.lobby) {
        lobby.chat = [...lobby.chat, m.msg].slice(-150);
        if (app.playing?.netplay) window.dispatchEvent(new CustomEvent("rcade:chat", { detail: m.msg }));
      }
      break;
    case "wchat-history":
      lobby.wchat = m.chat || [];
      break;
    case "wchat":
      lobby.wchat = [...lobby.wchat, m.msg].slice(-60);
      // a soft chime: watchers hear every message, the player those of others
      if (app.playing && m.msg?.user && (app.playing.watch || m.msg.user.id !== app.user?.id)) chime();
      // a player being watched sees it in their game; spectators see it beside the TV
      if (app.playing && !app.playing.watch && !app.playing.netplay) window.dispatchEvent(new CustomEvent("rcade:chat", { detail: m.msg }));
      break;
    case "left":
      if (lobby.current?.id === m.lobby) {
        lobby.current = null;
        lobby.chat = [];
        if (m.reason && m.reason !== "left") toast(m.reason === "kicked" ? "The host removed you from the lobby" : m.reason);
        if (app.playing?.netplay) window.dispatchEvent(new CustomEvent("rcade:netplay-end"));
        if (route.path.startsWith("/multiplayer/")) navigate("/multiplayer", { replace: true });
      }
      break;
    case "watch-start": {
      const who = lobby.users.find((u) => u.id === m.target);
      app.sheet = null;
      app.playing = { id: m.game_id, slot: null, fresh: true,
        watch: { source: m.source, target: m.target, name: who?.name || "", lobby: m.lobby, native: !!m.native } };
      break;
    }
    case "start":
      app.sheet = null;
      app.playing = { id: m.game_id, slot: null, fresh: true,
        netplay: { lobby: m.lobby, role: m.role, slot: m.slot, host: m.host_id, sync: !!m.sync, lockstep: !!m.lockstep, lan: !!m.lan, stream: !!m.stream, name: m.name || "", slots: m.slots || [], link: m.link || null, run: m.run || null } };
      break;
    case "end":
      if (app.playing?.netplay && app.playing.netplay.role !== "host") {
        window.dispatchEvent(new CustomEvent("rcade:netplay-end"));
        toast("The host ended the game");
      }
      break;
    case "error":
      toast(m.msg, "error");
      break;
  }
}
