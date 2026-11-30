// Rank names and colours, as the site's admins set them (Settings > Site).
import { app } from "./state.svelte.js";

export const DEFAULT_RANKS = {
  admin: { name: "Admin", plural: "Admins", color: "#ff6b8b" },
  curator: { name: "Curator", plural: "Curators", color: "#f5c542" },
  contributor: { name: "Contributor", plural: "Contributors", color: "#5cc8ff" },
  member: { name: "Player", plural: "Players", color: "" },
};

/** { name, plural, color } for "admin", "curator", "contributor" or "" (a plain member). */
export function rank(id) {
  const k = id || "member";
  return { ...DEFAULT_RANKS[k], ...(app.status?.ranks?.[k] || {}) };
}
