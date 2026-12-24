import { api } from "./api.js";
import { app, toast } from "./state.svelte.js";
import { playNative } from "./desktop.js";

// native: hand the game to the desktop app (desktop-only systems always; in the
// app, the other systems too unless a browser save state is being loaded)
export function launch(id, { slot = null, fresh = false, native = false } = {}) {
  app.sheet = null;
  if (native) {
    playNative(id, { slot, fresh }).catch((e) => toast(e?.message || String(e), "error"));
    return;
  }
  app.playing = { id, slot, fresh };
}

export async function toggleFav(game) {
  const on = !game.fav;
  game.fav = on;
  try {
    await (on ? api.post(`/api/games/${game.id}/favorite`) : api.del(`/api/games/${game.id}/favorite`));
    toast(on ? `★ Added ${game.title} to favorites` : `Removed ${game.title} from favorites`);
    window.dispatchEvent(new CustomEvent("rcade:fav", { detail: { id: game.id, fav: on } }));
  } catch (e) {
    game.fav = !on;
    toast(e.message, "error");
  }
}

// Gamepad shortcuts on a focused game card: Start = play, Y = favorite.
export function focusedGameId() {
  const el = document.activeElement?.closest?.("[data-game-id]");
  return el ? Number(el.dataset.gameId) : null;
}
