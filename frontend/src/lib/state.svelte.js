import { api } from "./api.js";
import { DEFAULT_PREFS, mergePrefs } from "./prefs.js";

// ------------------------------------------------------------------ router
function parse() {
  const path = location.pathname.replace(/\/+$/, "") || "/";
  return { path, query: new URLSearchParams(location.search) };
}

export const route = $state(parse());

export function navigate(to, { replace = false } = {}) {
  if (to === location.pathname + location.search) return;
  history[replace ? "replaceState" : "pushState"]({}, "", to);
  app.drawer = null;
  Object.assign(route, parse());
  window.scrollTo({ top: 0 });
}

window.addEventListener("popstate", () => Object.assign(route, parse()));

export function match(pattern, path = route.path) {
  const p = pattern.split("/"), a = path.split("/");
  if (p.length !== a.length) return null;
  const out = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i].startsWith(":")) out[p[i].slice(1)] = decodeURIComponent(a[i]);
    else if (p[i] !== a[i]) return null;
  }
  return out;
}

// ------------------------------------------------------------------ session
export const app = $state({
  ready: false,
  status: null,
  user: null,
  prefs: structuredClone(DEFAULT_PREFS),
  systems: [],
  shelved: [],
  gamepads: 0,
  padStyle: "xbox", // xbox | ps | nintendo: follows the controller in use
  toast: null,
  sheet: null, // game id shown in the detail sheet
  playing: null, // game id running in the player
  drawer: null,  // phones and narrow windows: "systems" | "users" slid in over the page
});

export async function refreshStatus() {
  const s = await api.get("/api/status");
  app.status = s;
  app.user = s.user;
  if (s.user) {
    try {
      app.prefs = mergePrefs(await api.get("/api/me/prefs"));
    } catch {}
    applyTheme();
  }
  app.ready = true;
  return s;
}

export async function loadSystems() {
  const all = await api.get("/api/systems");
  app.systems = all.filter((s) => !s.shelved);    // playable systems: everything that picks a game uses these
  app.shelved = all.filter((s) => s.shelved);     // listed greyed out in the sidebar, never playable
  return app.systems;
}

let saveTimer;
export function savePrefs() {
  applyTheme();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => api.put("/api/me/prefs", $state.snapshot(app.prefs)).catch(() => {}), 400);
}

export function applyTheme() {
  document.documentElement.dataset.theme = app.prefs.ui.theme || "sunset";
  // TV mode: everything larger and simpler, for a couch and a controller
  const tv = !!app.prefs.ui.tvMode;
  document.documentElement.classList.toggle("tv-mode", tv);
  const card = app.prefs.ui.cardSize || 170;
  document.documentElement.style.setProperty("--card-w", `${tv ? Math.max(card, 200) : card}px`);
}

let toastTimer;
export function toast(msg, kind = "info") {
  if (!msg) msg = kind === "error" ? "Something went wrong. Please try again." : "Done";
  app.toast = { msg, kind, id: Math.random() };
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (app.toast = null), 3200);
}

window.addEventListener("rcade:unauthorized", () => {
  if (app.user) {
    app.user = null;
    navigate("/login");
  }
});
