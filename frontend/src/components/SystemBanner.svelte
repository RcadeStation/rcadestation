<script>
  // Large "eye candy" header for a system's library: photo of the hardware plus
  // its facts and a short history.
  import { SYSTEM_INFO } from "../lib/systemInfo.js";
  import LibraryProgress from "./LibraryProgress.svelte";
  let { system, count = null, shelved = false } = $props();
  let info = $derived(SYSTEM_INFO[system.id] || {});
  let photo = $derived(system.id === "arcade");
  let imgOk = $state(true);
  const facts = (i) => [
    ["Released", i.released], ["Generation", i.generation], ["CPU", i.cpu], ["Memory", i.ram],
    ["Resolution", i.res], ["Colors", i.colors], ["Media", i.media], ["Units sold", i.sold], ["Games released", i.games],
  ].filter(([, v]) => v);
</script>

<section class="banner" class:photo>
  {#if photo}
    <div class="bg" style:background-image="url(/systems/arcade.webp)"></div>
  {:else}
    <div class="glow"></div>
  {/if}

  <div class="text">
    <div class="eyebrow">
      <span class="ico" style:--icon={`url(/sys-icons/${system.id}.png)`}></span>
      {system.maker} · {system.year}
    </div>
    <h1>{system.name}</h1>
    {#if count !== null}<div class="count">{count.toLocaleString()} {count === 1 ? "game" : "games"} in your library</div>{/if}
    {#if !shelved}<LibraryProgress systemId={system.id} />{/if}
    {#if system.certified}
      <div class="cert" title="This system runs on a core RcadeStation rebuilt and tested">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z" /></svg>
        <div><b>RcadeStation Certified</b><span>Tested and tuned: lag-free online multiplayer, watch mode, and RetroAchievements-ready with hardcore-safe settings.</span></div>
      </div>
    {/if}
    {#if info.history}<p class="history">{info.history}</p>{/if}
    <dl class="facts">
      {#each facts(info) as [k, v]}
        <div><dt>{k}</dt><dd>{v}</dd></div>
      {/each}
    </dl>
  </div>

  {#if !photo && imgOk}
    <img class="hw" src={`/systems/${system.id}.webp`} alt={system.name} onerror={() => (imgOk = false)} />
  {/if}
</section>

<style>
  .banner {
    position: relative; overflow: hidden; border-radius: 26px; min-height: 440px; margin-bottom: 1.8rem;
    display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); align-items: center;
    border: 1px solid var(--line);
    background: linear-gradient(120deg, color-mix(in srgb, var(--bg-2) 92%, transparent), color-mix(in srgb, var(--surface-solid) 85%, transparent));
  }
  .glow {
    position: absolute; inset: 0; pointer-events: none;
    background:
      radial-gradient(600px 420px at 78% 55%, color-mix(in srgb, var(--accent) 34%, transparent), transparent 70%),
      radial-gradient(500px 300px at 95% 10%, color-mix(in srgb, var(--accent-2) 22%, transparent), transparent 70%),
      repeating-linear-gradient(0deg, transparent 0 38px, color-mix(in srgb, var(--text) 4%, transparent) 38px 39px),
      repeating-linear-gradient(90deg, transparent 0 38px, color-mix(in srgb, var(--text) 4%, transparent) 38px 39px);
    mask-image: linear-gradient(90deg, transparent 15%, #000 65%);
  }
  .photo .bg { position: absolute; inset: 0; background-size: cover; background-position: center 40%; }
  .photo .bg::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(90deg, var(--bg) 8%, color-mix(in srgb, var(--bg) 75%, transparent) 45%, color-mix(in srgb, var(--bg) 10%, transparent) 85%),
      linear-gradient(0deg, color-mix(in srgb, var(--bg) 60%, transparent), transparent 40%);
  }
  .photo { grid-template-columns: minmax(0, 1fr) 0.6fr; }
  .text { position: relative; z-index: 1; padding: 2.4rem 1rem 2.4rem 2.6rem; }
  .eyebrow { display: flex; align-items: center; gap: 0.6rem; font-size: 0.78rem; letter-spacing: 0.16em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  .ico { width: 30px; height: 30px; background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  h1 { margin: 0.4rem 0 0.2rem; font-size: clamp(2rem, 4.4vw, 3.4rem); line-height: 1.02; letter-spacing: -0.01em; }
  .count { color: var(--sky); font-weight: 500; font-size: 0.95rem; }
  .cert {
    display: inline-flex; align-items: center; gap: 0.65rem; margin-top: 0.8rem; padding: 0.5rem 0.9rem 0.5rem 0.6rem;
    border-radius: 14px; border: 1px solid color-mix(in srgb, var(--gold, #ffc940) 45%, transparent);
    background: linear-gradient(120deg, color-mix(in srgb, var(--gold, #ffc940) 16%, transparent), color-mix(in srgb, var(--gold, #ffc940) 4%, transparent));
    max-width: 34rem;
  }
  .cert svg { width: 30px; height: 30px; flex: none; fill: var(--gold, #ffc940); filter: drop-shadow(0 0 6px color-mix(in srgb, var(--gold, #ffc940) 60%, transparent)); }
  .cert b { display: block; color: var(--gold, #ffc940); font-size: 0.85rem; letter-spacing: 0.08em; text-transform: uppercase; }
  .cert span { display: block; font-size: 0.82rem; color: var(--muted, var(--text)); opacity: 0.85; line-height: 1.35; }
  .history { margin: 1rem 0 1.3rem; max-width: 62ch; line-height: 1.6; color: color-mix(in srgb, var(--text) 82%, transparent); font-size: 0.97rem; }
  .facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 0.55rem 1.4rem; margin: 0; }
  .facts div { border-left: 2px solid color-mix(in srgb, var(--accent) 55%, transparent); padding-left: 0.7rem; }
  dt { font-size: 0.68rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }
  dd { margin: 0.1rem 0 0; font-size: 0.9rem; font-weight: 500; }
  .hw {
    position: relative; z-index: 1; justify-self: center; max-width: 92%; max-height: 380px; object-fit: contain;
    filter: drop-shadow(0 30px 40px rgba(0, 0, 0, 0.6)) drop-shadow(0 0 60px color-mix(in srgb, var(--accent) 30%, transparent));
    animation: float 7s ease-in-out infinite;
  }
  @keyframes float { 50% { transform: translateY(-8px) rotate(-0.6deg); } }
  @media (max-width: 1100px) {
    .banner, .photo { grid-template-columns: 1fr; }
    .hw { order: -1; max-height: 220px; margin-top: 1.5rem; }
    .text { padding: 1.6rem; }
  }
</style>
