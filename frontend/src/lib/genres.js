// Friendly game categories built from the raw genre names in the metadata.
export const CATEGORIES = [
  { id: "rpg", name: "RPG", match: /role|rpg/i },
  { id: "platform", name: "Platformer / Side-scroller", match: /platform|side.?scroll/i },
  { id: "shmup", name: "Shoot 'em Up", match: /shoot.?em.?up|shmup/i },
  { id: "beat", name: "Beat 'em Up", match: /beat.?em.?up|brawler/i },
  { id: "fighting", name: "Fighting", match: /fight/i },
  { id: "rungun", name: "Run & Gun", match: /run.?(and|&|n'?).?gun/i },
  { id: "shooter", name: "Shooter", match: /shooter|gun/i },
  { id: "racing", name: "Racing", match: /racing|driving/i },
  { id: "sports", name: "Sports", match: /sport|hunting|fishing|golf|soccer|baseball|football|hockey|tennis|wrestl|boxing/i },
  { id: "puzzle", name: "Puzzle & Quiz", match: /puzzle|board|card|quiz|casual|gambling|pinball/i },
  { id: "action", name: "Action", match: /^action$|action[ -]?adventure|maze/i },
  { id: "adventure", name: "Adventure", match: /adventure|point/i },
  { id: "strategy", name: "Strategy", match: /strategy|tactic|war/i },
  { id: "sim", name: "Simulation", match: /simulat|flight/i },
  { id: "music", name: "Music & Party", match: /music|danc|party|rhythm/i },
  { id: "edu", name: "Educational", match: /educat/i },
];

export function categoryOf(genre) {
  if (!genre) return null;
  for (const c of CATEGORIES) if (c.match.test(genre)) return c.id;
  return null;
}
