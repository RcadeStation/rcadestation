<script module>
  // Selections: a genre category id, "legend:" (all Arcade Legends),
  // "legend:1980" (legends of a decade), "decade:1980", or "series:<name>".
  import { CATEGORIES, categoryOf } from "../lib/genres.js";

  const decadeOf = (g) => { const y = parseInt(String(g.year || "").slice(0, 4), 10); return y ? Math.floor(y / 10) * 10 : null; };
  export function matchesCategory(g, sel) {
    if (sel.startsWith("series:")) return g.series === sel.slice(7);
    if (sel.startsWith("legend:")) return !!g.famous && (!sel.slice(7) || decadeOf(g) === +sel.slice(7));
    if (sel.startsWith("decade:")) return decadeOf(g) === +sel.slice(7);
    return categoryOf(g.genre) === sel;
  }
  const decadeName = (d) => (d >= 2000 ? `${d}s` : `${String(d).slice(2)}s`);
  export function categoryLabel(sel) {
    if (sel === "legend:") return "Arcade Legends";
    if (sel.startsWith("legend:")) return `Legends of the ${decadeName(+sel.slice(7))}`;
    if (sel.startsWith("decade:")) return `The ${decadeName(+sel.slice(7))}`;
    if (sel.startsWith("series:")) return sel.slice(7);
    return CATEGORIES.find((c) => c.id === sel)?.name || "";
  }
  export { decadeOf, decadeName };
</script>

<script>
  // Category bubbles under a system's banner. "All Games" first, then each
  // genre present in this library, A-Z. Arcade also gets Popular (Arcade
  // Legends, by decade), Series and Decade rows. Picking one filters the library below.
  // select: one dropdown (the library's toolbar) instead of rows of bubbles
  let { games, selected = "", onpick, select = false } = $props();

  let chips = $derived.by(() => {
    const n = new Map();
    for (const g of games) {
      const c = categoryOf(g.genre);
      if (c) n.set(c, (n.get(c) || 0) + 1);
    }
    return CATEGORIES.filter((c) => n.get(c.id)).map((c) => ({ ...c, total: n.get(c.id) })).sort((a, b) => a.name.localeCompare(b.name));
  });
  // the famous ones first: all Arcade Legends, then legends by decade
  let legends = $derived.by(() => {
    const fam = games.filter((g) => g.famous);
    if (fam.length < 3) return [];
    const n = new Map();
    for (const g of fam) { const d = decadeOf(g); if (d) n.set(d, (n.get(d) || 0) + 1); }
    return [{ id: "legend:", name: "★ Arcade Legends", total: fam.length, star: true },
      ...[...n.entries()].filter(([, c]) => c >= 3).sort((a, b) => a[0] - b[0]).map(([d, c]) => ({ id: `legend:${d}`, name: `${decadeName(d)} Legends`, total: c }))];
  });
  let decades = $derived.by(() => {
    if (!legends.length) return [];   // arcade only, for now
    const n = new Map();
    for (const g of games) { const d = decadeOf(g); if (d) n.set(d, (n.get(d) || 0) + 1); }
    return [...n.entries()].sort((a, b) => a[0] - b[0]).map(([d, c]) => ({ id: `decade:${d}`, name: d >= 2000 ? `${d}s` : `19${String(d).slice(2)}s`, total: c }));
  });
  let series = $derived.by(() => {
    const n = new Map();
    for (const g of games) if (g.series) n.set(g.series, (n.get(g.series) || 0) + 1);
    return [...n.entries()].filter(([, c]) => c >= 2).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([sname, c]) => ({ id: `series:${sname}`, name: sname, total: c }));
  });
  let labeled = $derived(legends.length > 0 || series.length > 0);
</script>

{#if select && (chips.length || legends.length)}
  <select class="input genre" aria-label="Genre" value={selected} onchange={(e) => onpick?.(e.currentTarget.value)}>
    <option value="">All genres ({games.length.toLocaleString()})</option>
    {#if legends.length}
      <optgroup label="Popular">{#each legends as c (c.id)}<option value={c.id}>{c.name} ({c.total})</option>{/each}</optgroup>
    {/if}
    {#if chips.length}
      <optgroup label="Genre">{#each chips as c (c.id)}<option value={c.id}>{c.name} ({c.total})</option>{/each}</optgroup>
    {/if}
    {#if series.length}
      <optgroup label="Series">{#each series as c (c.id)}<option value={c.id}>{c.name} ({c.total})</option>{/each}</optgroup>
    {/if}
    {#if decades.length > 1}
      <optgroup label="Decade">{#each decades as c (c.id)}<option value={c.id}>{c.name} ({c.total})</option>{/each}</optgroup>
    {/if}
  </select>
{:else if chips.length || legends.length}
  <div class="rows" class:labeled>
    {#if chips.length}
      <div class="crow">
        {#if labeled}<span class="lab">Genre</span>{/if}
        <div class="chips">
          <button class="chip-btn" class:on={!selected} onclick={() => onpick?.("")}>All Games <span>{games.length}</span></button>
          {#each chips as c (c.id)}
            <button class="chip-btn" class:on={selected === c.id} onclick={() => onpick?.(c.id)}>{c.name} <span>{c.total}</span></button>
          {/each}
        </div>
      </div>
    {/if}
    {#if legends.length}
      <div class="crow">
        <span class="lab">Popular</span>
        <div class="chips">
          {#each legends as c (c.id)}
            <button class="chip-btn" class:legend={c.star} class:on={selected === c.id} onclick={() => onpick?.(selected === c.id ? "" : c.id)}>{c.name} <span>{c.total}</span></button>
          {/each}
        </div>
      </div>
    {/if}
    {#if series.length}
      <div class="crow">
        <span class="lab">Series</span>
        <div class="chips">
          {#each series as c (c.id)}
            <button class="chip-btn" class:on={selected === c.id} onclick={() => onpick?.(selected === c.id ? "" : c.id)}>{c.name} <span>{c.total}</span></button>
          {/each}
        </div>
      </div>
    {/if}
    {#if decades.length > 1}
      <div class="crow">
        <span class="lab">Decade</span>
        <div class="chips">
          {#each decades as c (c.id)}
            <button class="chip-btn" class:on={selected === c.id} onclick={() => onpick?.(selected === c.id ? "" : c.id)}>{c.name} <span>{c.total}</span></button>
          {/each}
        </div>
      </div>
    {/if}
  </div>
{/if}

<style>
  .genre { width: auto; min-width: 0; max-width: 165px; }
  .rows { display: grid; gap: 0.55rem; margin-bottom: 1.4rem; }
  .crow { display: flex; gap: 0.8rem; align-items: baseline; }
  .crow .chips { flex: 1; min-width: 0; }
  .lab { flex: none; width: 5.2rem; font-size: 0.68rem; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); }
  .chips { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .chip-btn { border: 1px solid var(--line); background: var(--surface); color: var(--text); padding: 0.4rem 0.8rem; border-radius: 99px; cursor: pointer; font-size: 0.85rem; font-weight: 600; transition: background 0.15s, border-color 0.15s; }
  .chip-btn span { color: var(--muted); font-weight: 500; margin-left: 0.2rem; }
  /* Arcade Legends stands out: it's where most people start */
  .chip-btn.legend { border-color: color-mix(in srgb, #f5c542 60%, var(--line)); background: color-mix(in srgb, #f5c542 12%, var(--surface)); }
  .chip-btn:hover, .chip-btn:focus-visible, :global(.pad-mode) .chip-btn:focus { border-color: var(--accent); background: var(--grad-soft); outline: none; }
  .chip-btn.on { border-color: var(--accent); background: var(--grad-soft); box-shadow: inset 0 0 0 1px var(--accent); }
  .chip-btn.on span { color: var(--text); }
  @media (max-width: 700px) { .crow { flex-direction: column; gap: 0.35rem; } }
</style>
