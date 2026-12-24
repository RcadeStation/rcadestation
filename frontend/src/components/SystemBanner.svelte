<script>
  // The header of a system's library: the hardware's photo, its name, how many games and how
  // complete, and a line of facts; its history and full specs open under "About".
  import { SYSTEM_INFO } from "../lib/systemInfo.js";
  import { artId } from "../lib/japanese.js";
  import LibraryProgress from "./LibraryProgress.svelte";
  let { system, count = null, shelved = false } = $props();
  let info = $derived(SYSTEM_INFO[system.id] || {});
  let photo = $derived(system.id === "arcade");
  let imgOk = $state(true);
  // the history and all the facts: shown, but folded on phones so the games come sooner
  let more = $state(!(typeof matchMedia === "function" && matchMedia("(max-width: 860px), (max-height: 500px) and (pointer: coarse)").matches));
  let certOpen = $state(false);
  // at a glance: a few facts on one line (the rest under "About")
  let quick = $derived([info.generation, info.media, info.sold && `${info.sold} sold`].filter(Boolean));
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
      <span class="ico" style:--icon={`url(/sys-icons/${artId(system.id)}.png)`}></span>
      {system.maker} · {system.year}
    </div>
    <h1>{system.name}
      {#if system.certified}
        <button class="cert" class:open={certOpen} onclick={() => (certOpen = !certOpen)} aria-expanded={certOpen}
          title="RcadeStation Certified: lag-free online multiplayer, watch mode, and RetroAchievements-ready with hardcore-safe settings">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z" /></svg>
          <span>Certified</span>
        </button>
      {:else if system.lockstep}
        <button class="cert lockstep" class:open={certOpen} onclick={() => (certOpen = !certOpen)} aria-expanded={certOpen}
          title="RcadeStation Lockstep Certified: online multiplayer in the desktop app">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z" /></svg>
          <span>Lockstep Certified</span>
        </button>
      {/if}
    </h1>
    {#if certOpen && system.certified}<p class="cert-note">Tested and tuned by RcadeStation: lag-free online multiplayer, watch mode, and RetroAchievements-ready with hardcore-safe settings.</p>
    {:else if certOpen}<p class="cert-note">Tested by RcadeStation for online multiplayer in the desktop app: every player runs the game and only controller inputs travel. Lag-free on a home network; over the internet the controls answer a few frames late, as these consoles are too big for rollback.</p>{/if}
    <div class="line">
      {#if count !== null}<span class="count">{count.toLocaleString()} {count === 1 ? "game" : "games"}</span>{/if}
      {#if !shelved}<LibraryProgress systemId={system.id} compact />{/if}
    </div>
    {#if quick.length && !more}<div class="quick">{quick.join(" · ")}</div>{/if}
    {#if info.history || facts(info).length}
      <button class="more-btn" aria-expanded={more} onclick={() => (more = !more)}>About the {system.name}
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg></button>
    {/if}
    {#if more}
      <div class="about">
        {#if info.history}<p class="history">{info.history}</p>{/if}
        <dl class="facts">
          {#each facts(info) as [k, v]}
            <div><dt>{k}</dt><dd>{v}</dd></div>
          {/each}
        </dl>
      </div>
    {/if}
  </div>

  {#if !photo && imgOk}
    <img class="hw" class:big={more} src={`/systems/${artId(system.id)}.webp`} alt={system.name} onerror={() => (imgOk = false)} />
  {/if}
</section>

<style>
  .banner {
    position: relative; overflow: hidden; border-radius: 22px; margin-bottom: 1.2rem;
    display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center;
    border: 1px solid var(--line);
    background: linear-gradient(120deg, color-mix(in srgb, var(--bg-2) 92%, transparent), color-mix(in srgb, var(--surface-solid) 85%, transparent));
  }
  .glow {
    position: absolute; inset: 0; pointer-events: none;
    background:
      radial-gradient(420px 260px at 85% 55%, color-mix(in srgb, var(--accent) 30%, transparent), transparent 70%),
      repeating-linear-gradient(0deg, transparent 0 38px, color-mix(in srgb, var(--text) 4%, transparent) 38px 39px),
      repeating-linear-gradient(90deg, transparent 0 38px, color-mix(in srgb, var(--text) 4%, transparent) 38px 39px);
    mask-image: linear-gradient(90deg, transparent 30%, #000 80%);
  }
  .photo .bg { position: absolute; inset: 0; background-size: cover; background-position: center 40%; }
  .photo .bg::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(90deg, var(--bg) 10%, color-mix(in srgb, var(--bg) 75%, transparent) 50%, color-mix(in srgb, var(--bg) 10%, transparent) 90%);
  }
  .text { position: relative; z-index: 1; padding: 1.4rem 1rem 1.4rem 1.8rem; min-width: 0; }
  .eyebrow { display: flex; align-items: center; gap: 0.5rem; font-size: 0.72rem; letter-spacing: 0.16em; text-transform: uppercase; color: var(--accent-2); font-weight: 600; }
  .ico { width: 24px; height: 24px; background: currentColor; -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat; }
  h1 { margin: 0.25rem 0 0.35rem; font-size: clamp(1.7rem, 3vw, 2.4rem); line-height: 1.05; letter-spacing: -0.01em;
    display: flex; align-items: center; gap: 0.7rem; flex-wrap: wrap; }
  .cert { all: unset; cursor: pointer; display: inline-flex; align-items: center; gap: 0.3rem; padding: 0.2rem 0.6rem 0.2rem 0.4rem;
    border-radius: 999px; font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: var(--gold, #ffc940);
    border: 1px solid color-mix(in srgb, var(--gold, #ffc940) 45%, transparent);
    background: color-mix(in srgb, var(--gold, #ffc940) 10%, transparent); }
  .cert:hover, .cert:focus-visible, .cert.open { background: color-mix(in srgb, var(--gold, #ffc940) 20%, transparent); }
  .cert svg { width: 16px; height: 16px; fill: currentColor; }
  .cert.lockstep { color: #7fd8ff; background: color-mix(in srgb, #7fd8ff 12%, transparent); }
  .cert.lockstep:hover, .cert.lockstep:focus-visible, .cert.lockstep.open { background: color-mix(in srgb, #7fd8ff 22%, transparent); }
  .cert.lockstep svg { fill: none; stroke: currentColor; stroke-width: 2; stroke-linejoin: round; }
  .cert-note { margin: 0 0 0.5rem; max-width: 56ch; font-size: 0.85rem; color: var(--muted); }
  .line { display: flex; align-items: center; gap: 0.6rem 1rem; flex-wrap: wrap; }
  .count { color: var(--sky); font-weight: 600; font-size: 0.95rem; }
  .quick { margin-top: 0.45rem; font-size: 0.85rem; color: var(--muted); }
  .history { margin: 0.8rem 0 1rem; max-width: 70ch; line-height: 1.6; color: color-mix(in srgb, var(--text) 82%, transparent); font-size: 0.95rem; }
  .facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 0.55rem 1.4rem; margin: 0; }
  .facts div { border-left: 2px solid color-mix(in srgb, var(--accent) 55%, transparent); padding-left: 0.7rem; }
  dt { font-size: 0.68rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }
  dd { margin: 0.1rem 0 0; font-size: 0.88rem; font-weight: 500; }
  .hw {
    position: relative; z-index: 1; align-self: start; margin: 1rem 1.8rem 1rem 0; width: auto; max-width: 260px; max-height: 150px; object-fit: contain;
    filter: drop-shadow(0 18px 24px rgba(0, 0, 0, 0.55)) drop-shadow(0 0 40px color-mix(in srgb, var(--accent) 28%, transparent));
  }
  /* the history and specs open: a taller banner, a bigger console in it */
  .hw.big { align-self: center; max-width: min(340px, 30vw); max-height: 260px; margin: 1.4rem 2rem 1.4rem 0.5rem; }
  .more-btn { all: unset; display: inline-flex; align-items: center; gap: 0.25rem; margin-top: 0.5rem; font-size: 0.85rem; font-weight: 600;
    color: var(--accent-2); cursor: pointer; padding: 0.2rem 0; }
  .more-btn:hover, .more-btn:focus-visible { text-decoration: underline; }
  .more-btn svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; transition: transform 0.2s; }
  .more-btn[aria-expanded="true"] svg { transform: rotate(180deg); }
  @media (max-width: 860px), (max-height: 500px) and (pointer: coarse) {
    .banner { border-radius: 18px; }
    .text { padding: 1rem 0.6rem 1rem 1.1rem; }
    .hw, .hw.big { max-width: 120px; max-height: 80px; margin: 0.8rem 0.9rem 0.8rem 0; align-self: start; }
  }
</style>
