// Pass the controller: relay playthroughs (see backend/app/relay.py).
// The site's live connection (lobby.svelte.js) passes on "relays" (something
// changed: refresh) and "relay-turn" (it's your turn) messages.
import { api } from "./api.js";
import { app, toast } from "./state.svelte.js";
import { chime } from "./chime.js";

export const relays = $state({
  list: [],
  loaded: false,
  detail: {},     // id -> full view (with history), for the relay page
  offers: [],     // "your turn" / "take the controller" cards: {relay, turn, grab, expires_in, at}
  chat: {},       // relay id -> messages (loaded by the relay page; live lines arrive over the socket)
  version: 0,     // bumps on every change, so open pages refetch
});

export const TURN_MINUTES = [5, 10, 15, 20, 30, 45, 60];
export const GAME_MODES = [
  { id: "multiplayer", icon: "users", title: "Multiplayer", text: "Play together at the same time on one game, up to 4 players: co-op, versus or party games, like sharing one console from anywhere." },
  { id: "link", icon: "link", title: "Link cable", text: "Two Game Boys, Game Boy Advances, Game Gears or Neo Geo Pockets joined by a cable: each player picks their own game, then battle or trade.", link: true },
  { id: "lan", icon: "wifi", title: "LAN Play", text: "Everyone on their own console and screen, linked like a LAN party: PSP, DS, Xbox, GameCube, PS2, PS3, Wii U and Switch, in the desktop app.", lan: true },
  { id: "relay", icon: "pad", title: "Couch Mode", text: "The couch with friends, beating a game together: one plays while the rest cheer or make sandwiches, then pass the controller." },
  { id: "ghost", icon: "bolt", title: "Ghost race", text: "Race a friend's recorded run side by side.", soon: true },
];
export const WINDOWS = [
  { min: 15, label: "15 minutes (live)" },
  { min: 60, label: "1 hour" },
  { min: 360, label: "6 hours" },
  { min: 1440, label: "1 day" },
  { min: 4320, label: "3 days" },
];

export async function loadRelays() {
  try {
    relays.list = await api.get("/api/relays");
    relays.loaded = true;
    // a "your turn" card for every turn waiting on you (after a reload, or a missed message)
    const live = new Map();
    for (const r of relays.list) {
      const c = r.current;
      if (!c) continue;
      if (c.status === "offered" && c.user.id === app.user?.id) live.set(c.id, false);
      if (c.status === "open" && r.member && c.from?.id !== app.user?.id) live.set(c.id, true);
      if (live.has(c.id) && !relays.offers.some((o) => o.turn === c.id && o.grab === live.get(c.id))) {
        relays.offers = [...relays.offers.filter((o) => o.turn !== c.id),
          { relay: { id: r.id, title: r.title, game: r.game, turn_min: r.turn_min, mode: r.mode }, turn: c.id, grab: live.get(c.id), expires_in: c.expires_in, at: Date.now() }];
      }
    }
    // drop cards for turns that are gone (or someone else grabbed)
    relays.offers = relays.offers.filter((o) => live.get(o.turn) === o.grab);
  } catch {}
}

export async function loadRelay(id) {
  const r = await api.get(`/api/relays/${id}`);
  relays.detail = { ...relays.detail, [id]: r };
  return r;
}

export function onRelayMessage(m) {
  if (m.t === "relays") {
    relays.version++;
    loadRelays();
    if (m.id && relays.detail[m.id]) loadRelay(m.id).catch(() => {});
  } else if (m.t === "relay-turn") {
    relays.offers = [...relays.offers.filter((o) => o.turn !== m.turn), { relay: m.relay, turn: m.turn, grab: !!m.grab, expires_in: m.expires_in, at: Date.now() }];
    chime();
  } else if (m.t === "relay-chat") {
    if (relays.chat[m.relay]) relays.chat = { ...relays.chat, [m.relay]: [...relays.chat[m.relay], m.msg].slice(-300) };
    // the player whose turn it is sees it in their game
    if (app.playing?.relay === m.relay && m.msg.user && m.msg.user.id !== app.user?.id) {
      window.dispatchEvent(new CustomEvent("rcade:chat", { detail: m.msg }));
      chime();
    }
  } else if (m.t === "relay-request") {
    if (app.playing?.relay === m.relay) window.dispatchEvent(new CustomEvent("rcade:relay-request", { detail: { name: m.name } }));
    else toast(`${m.name} would like a turn`);
  }
}

export async function loadChat(id) {
  try { relays.chat = { ...relays.chat, [id]: await api.get(`/api/relays/${id}/chat`) }; } catch {}
}

export async function sayRelay(id, text) {
  try { await api.post(`/api/relays/${id}/chat`, { text }); } catch (e) { toast(e.message, "error"); }
}

export function dismissOffer(turn) {
  relays.offers = relays.offers.map((o) => (o.turn === turn ? { ...o, hidden: true } : o));
}

/** Take your turn: opens the game with the relay's progress. */
export async function playRelay(id) {
  const go = async () => {
    try {
      const t = await api.post(`/api/relays/${id}/start`);
      relays.offers = relays.offers.filter((o) => o.relay.id !== id);
      app.sheet = null;
      app.playing = { id: t.game_id, slot: null, fresh: true, relay: id };
    } catch (e) {
      toast(e.message, "error");
      loadRelays();
    }
  };
  if (app.playing) {
    // finish the current game properly (saves your place), then start the turn
    window.dispatchEvent(new CustomEvent("rcade:request-exit"));
    const wait = setInterval(() => { if (!app.playing) { clearInterval(wait); go(); } }, 200);
    setTimeout(() => clearInterval(wait), 15000);
  } else {
    await go();
  }
}

export const fmtLeft = (sec) => {
  sec = Math.max(0, Math.round(sec || 0));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h}h ${m % 60 ? `${m % 60}m` : ""}`.trim();
  return `${Math.floor(h / 24)} days`;
};
