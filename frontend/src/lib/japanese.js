// Japanese games, and Japan's own machines. Where Japan had a machine of its own name (the
// Super Famicom, not the Super Nintendo) it is a system of its own, with its own ROM folders
// (backend/app/systems.py, variant_of): the western system's core underneath, and its
// buttons, touch layout, pictures and other per-system settings unless it has its own.
// The one list of them in the frontend: look things up with baseId().
export const VARIANTS = {
  famicom: { of: "nes", name: "Famicom" },
  sfc: { of: "snes", name: "Super Famicom" },
  mark3: { of: "sms", name: "Sega Mark III" },
  megadrive: { of: "md", name: "Mega Drive" },
  megacd: { of: "segacd", name: "Mega-CD" },
};
const BY_PARENT = Object.fromEntries(Object.entries(VARIANTS).map(([id, r]) => [r.of, { id, ...r }]));

/** The western system a Japanese one is a version of ("sfc" -> "snes"); any other id as it is. */
export const baseId = (sid) => VARIANTS[sid]?.of || sid;
/** A table's entry for a system, else its western system's. */
export const bySystem = (table, sid) => table[sid] ?? table[baseId(sid)];
// Japan's machines with a picture of their own in public/sys-icons and public/systems
// (an icon, a photo, a thumbnail): the others show their western system's.
const OWN_ART = new Set([]);
/** The id a system's pictures are filed under. */
export const artId = (sid) => (OWN_ART.has(sid) ? sid : baseId(sid));

/** Japan's own machine's name, for a western system's Japanese games ("Super Famicom" for the SNES). */
export const jpName = (sid) => BY_PARENT[sid]?.name || null;
