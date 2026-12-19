<script>
  // Home: what RcadeStation does, what just landed, and what's coming.
  import Icon from "./Icon.svelte";
  import { featuresFor } from "../lib/features.js";
  import { app } from "../lib/state.svelte.js";
  // Only what this server has: its released version (a testbed also shows what's in testing),
  // its systems with games, and translation if a service is set.
  let F = $derived(featuresFor(app.status, app.systems));
  const STATUS = { now: "In progress", next: "Up next", later: "Planned" };
  const fmt = (d) => new Date(d + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
</script>

<section class="glance" aria-label="RcadeStation at a glance">
  <div class="col">
    <h3>Highlights</h3>
    {#each F.highlights as f}
      <div class="item"><span class="ic"><Icon name={f.icon} size={18} /></span><div><b>{f.title}</b><p>{f.text}</p></div></div>
    {/each}
  </div>
  <div class="col">
    <h3>Just added</h3>
    {#each F.recent as f}
      <div class="item">{#if f.testing}<span class="tag now">Testing</span>{:else}<span class="date">{fmt(f.date)}</span>{/if}<div><b>{f.title}</b><p>{f.text}</p></div></div>
    {/each}
  </div>
  <div class="col">
    <h3>Coming up</h3>
    {#each F.upcoming as f}
      <div class="item"><span class="tag {f.status}">{STATUS[f.status]}</span><div><b>{f.title}</b><p>{f.text}</p></div></div>
    {/each}
  </div>
</section>

<style>
  .glance { margin-top: 1.6rem; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
  @container (max-width: 760px) { .glance { grid-template-columns: 1fr; } }
  .col { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 1rem 1.1rem; display: grid; gap: 0.75rem; align-content: start; }
  h3 { margin: 0 0 0.1rem; font-size: 0.78rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); }
  .item { display: grid; grid-template-columns: auto 1fr; gap: 0.7rem; align-items: start; }
  b { font-size: 0.92rem; }
  p { margin: 0.1rem 0 0; font-size: 0.82rem; color: var(--muted); line-height: 1.35; }
  .ic { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 9px; background: color-mix(in srgb, var(--accent) 18%, transparent); color: var(--accent); }
  .date { font-size: 0.72rem; font-weight: 700; color: var(--sky); min-width: 3.4rem; padding-top: 0.15rem; }
  .tag { font-size: 0.66rem; font-weight: 800; padding: 0.15rem 0.45rem; border-radius: 6px; white-space: nowrap; margin-top: 0.1rem; }
  .tag.now { background: color-mix(in srgb, var(--ok, #3ddc84) 22%, transparent); color: var(--ok, #3ddc84); }
  .tag.next { background: color-mix(in srgb, var(--accent) 22%, transparent); color: #9fb2ff; }
  .tag.later { background: rgba(255,255,255,0.08); color: var(--muted); }
</style>
