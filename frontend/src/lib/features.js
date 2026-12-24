// The home page's "RcadeStation at a glance" panel. Update it when a feature
// ships or the roadmap (ROADMAP.md) changes.
//
// recent: `version` is the release an entry ships in. A server only lists entries
// of its own version or older, so the demo and self-hosted servers show what they
// really have; a testbed (RCADE_TESTBED=1) lists newer ones too, tagged "Testing".
// Optional on any entry: `systems` (shown only if one of them has games on this
// server) and `needs: "translation"` (shown only when a translation service is set).
export const FEATURES = {
  highlights: [
    { icon: "pad", title: "Plug in and play", text: "Any controller, a guide that shows what each button does, and touch controls on phones." },
    { icon: "users", title: "Online multiplayer", text: "Host a lobby and play together, with rollback netcode on certified systems." },
    { icon: "link", title: "Link cable over the internet", text: "Trade Pokémon or battle a friend in another browser.", systems: ["gb", "gbc", "gba", "gg", "ngp", "ngpc", "ws", "wsc"] },
    { icon: "eye", title: "Watch friends live", text: "Spectate on a glossy CRT that reflects the game, and chat while they play." },
    { icon: "monitor", title: "CRT & LCD looks", text: "CRT – Hyllian, Easymode and more, plus authentic handheld screens." },
    { icon: "save", title: "Saves you can't lose", text: "Every save backed up as you play, with a history to restore from." },
  ],
  recent: [
    { version: "0.5.0", date: "2026-12-19", title: "A glow beside the picture", text: "The bars beside the game fill with a soft glow of its own colors instead of black. Display › Beside the picture." },
    { version: "0.5.0", date: "2026-12-19", title: "Live translation (beta)", text: "Press F6 in a Japanese game and its text appears in English, in the game's own text box.", needs: "translation" },
    { version: "0.5.0", date: "2026-12-19", title: "Japan's own consoles", text: "Famicom, Super Famicom, Mark III, Mega Drive and Mega-CD as systems of their own.", systems: ["famicom", "sfc", "mark3", "megadrive", "megacd"] },
    { version: "0.5.0", date: "2026-12-19", title: "More systems online with rollback", text: "Lynx, WonderSwan, 32X, Sega CD, PC-FX, 3DO and Jaguar, and arcade games are certified.", systems: ["lynx", "ws", "wsc", "32x", "segacd", "megacd", "pcfx", "3do", "jaguar", "arcade"] },
    { version: "0.5.0", date: "2026-12-19", title: "Faster on phones and tablets", text: "Install RcadeStation as an app, and the heaviest systems run much faster on older devices." },
    { version: "0.4.0", date: "2026-12-14", title: "Link cable over the internet", text: "Trade and battle in Pokémon or play head-to-head Tetris with a friend in another browser.", systems: ["gb", "gbc", "gba", "gg", "ngp", "ngpc"] },
    { version: "0.4.0", date: "2026-12-14", title: "All of Neo Geo plays in sync", text: "436 more arcade games play online with rollback instead of streaming.", systems: ["arcade"] },
    { version: "0.4.0", date: "2026-12-14", title: "3D view for NES games (alpha)", text: "Press F4 to see a NES game as a diorama you can turn.", systems: ["nes", "famicom", "fds"] },
    { version: "0.3.1", date: "2026-12-12", title: "Rewind & a tidier menu", text: "Hold a button to rewind on cartridge and handheld games, and find everything in a shorter game menu." },
    { version: "0.3.0", date: "2026-12-08", title: "Couch Mode", text: "Couch gaming like in the 80s and 90s: take turns on the same game while everyone else watches." },
    { version: "0.3.0", date: "2026-12-08", title: "Controller guide", text: "See the original controller with your own buttons on it, lighting up as you press them." },
  ],
  upcoming: [
    { status: "now", title: "Phones and tablets", text: "Polishing the phone layout and touch controls on real devices." },
    { status: "now", title: "Core health", text: "Frame rate, sound and crash reports per system, so speed work goes where it matters." },
    { status: "next", title: "Faster heavy systems", text: "Recompilers for Saturn, N64 and DS, so older tablets keep up." },
    { status: "next", title: "What each button does", text: "The controller guide shows each game's own moves, like \"Light Punch\" or \"Jump\"." },
    { status: "next", title: "Discord & friends", text: "Discord Rich Presence, lobby posts to Discord, follow friends, share clips." },
    { status: "later", title: "Desktop app", text: "Play on your own PC at native speed, with PlayStation 2, GameCube and PlayStation 3." },
    { status: "later", title: "RetroAchievements", text: "Hardcore achievements, planned for mid-2027." },
  ],
};

// Numeric compare of "0.5.0" and "0.4.0-beta" style versions.
function cmp(a, b) {
  const pa = String(a).split(/[.-]/).map((n) => parseInt(n) || 0);
  const pb = String(b).split(/[.-]/).map((n) => parseInt(n) || 0);
  for (let i = 0; i < 3; i++) if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  return 0;
}

// What this server can show: `status` is /api/status, `systems` the playable systems.
export function featuresFor(status, systems, maxRecent = 7) {
  const has = new Set((systems || []).filter((s) => s.games).map((s) => s.id));
  const fits = (f) =>
    (!f.systems || f.systems.some((id) => has.has(id))) &&
    (f.needs !== "translation" || status?.translation);
  const released = (f) => cmp(f.version, status?.version || "0") <= 0;
  return {
    highlights: FEATURES.highlights.filter(fits),
    recent: FEATURES.recent
      .filter((f) => fits(f) && (released(f) || status?.testbed))
      .map((f) => ({ ...f, testing: !released(f) }))
      .slice(0, maxRecent),
    upcoming: FEATURES.upcoming,
  };
}
