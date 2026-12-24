<script>
  import { SUPPORT_URL } from "../lib/support.js";
  // "How to play": a quick guide for new players. Button icons follow the
  // controller that's plugged in.
  import { app, navigate } from "../lib/state.svelte.js";
  import { STYLES, menuKeys } from "../lib/padstyle.js";
  import PadButton from "../components/PadButton.svelte";
  import Icon from "../components/Icon.svelte";
  import { DESKTOP_AVAILABLE } from "../lib/desktop.js";

  let st = $derived(app.padStyle);
  let S = $derived(STYLES[st]);
  const go = (e, to) => { e.preventDefault(); navigate(to); };
</script>

<div class="page help">
  <h1>How to play</h1>
  <p class="lead muted">Everything you need to get going, with a controller or a keyboard and mouse.
    {#if app.gamepads}<br />Showing buttons for your <b>{S.name}</b> controller.{/if}</p>

  <section class="card">
    <h2><Icon name="play" /> 1. Pick a game</h2>
    <ul>
      <li>Choose a system on the left, or use <b>Search</b> to look across every system.</li>
      <li>Select a game to see its details, then press <b>Play</b>. If you played it before, <b>Resume</b> starts where you left off.</li>
      <li>Your favorites, play time and saves belong to your account and follow you to any device.</li>
    </ul>
  </section>

  <section class="card">
    <h2><Icon name="pad" /> 2. Getting around with a controller</h2>
    <div class="keys">
      <div><span class="k">D-Pad / Left stick</span> Move around</div>
      <div><span class="k">{#each menuKeys(st).ok as k}<PadButton btn={k} style={st} />{/each}</span> Select</div>
      <div><span class="k"><PadButton btn={menuKeys(st).back} style={st} /></span> Back (press a few times to get back to Home)</div>
      <div><span class="k"><PadButton btn="north" style={st} /></span> Add or remove a favorite</div>
      <div><span class="k"><PadButton btn="west" style={st} /></span> Search</div>
      <div><span class="k"><PadButton btn="start" style={st} /></span> Play the highlighted game right away</div>
      <div><span class="k"><PadButton btn="lb" style={st} /><PadButton btn="rb" style={st} /></span> Previous / next system</div>
    </div>
    <p class="muted small">If your controller does nothing, press any button on it once: browsers only show a controller to a page after it's been pressed.</p>
  </section>

  <section class="card">
    <h2><Icon name="settings" /> 3. The in-game menu</h2>
    <div class="keys">
      <div><span class="k"><PadButton btn="home" style={st} /></span> Open the menu ({S.home} button)</div>
      <div><span class="k"><PadButton btn="select" style={st} /> + <PadButton btn="start" style={st} /></span> Also opens it (hold both)</div>
      <div><span class="k">Esc</span> On a keyboard</div>
    </div>
    <p>From the menu you can <b>save and load states</b> (with screenshots), change the <b>shader</b> (CRT scanlines, smoothing), the <b>aspect ratio</b>,
      <b>core options</b> (for example the NES overclock that removes slowdown), <b>swap discs</b>, change the <b>volume</b>, open
      <b>Controls</b> to remap or test your buttons (for every game of a system, or just this one: a game with its buttons the wrong way round)
      and set fast forward and rewind like any other button, reset, or <b>exit</b>. The game pauses while the menu is open.</p>
  </section>

  <section class="card">
    <h2><Icon name="save" /> 4. Saving</h2>
    <ul>
      <li><b>In-game saves</b> (the ones the game makes itself) are kept on the server automatically.</li>
      <li><b>Save states</b> snapshot the exact moment: 9 slots per game, from the in-game menu.</li>
      <li>When you <b>exit</b>, your place is saved, and <b>Resume</b> picks it up next time. You can turn this off in Settings → Gameplay.</li>
    </ul>
  </section>

  <section class="card">
    <h2><Icon name="bolt" /> 5. Fast forward and rewind</h2>
    <p>Fast forward is on <span class="inline"><PadButton btn="select" style={st} /> + <PadButton btn="rb" style={st} /></span> to start with,
      and <b>Space</b> on a keyboard. Bind it like any other button: select its row and press a button, or hold Select and press one
      (a lone trigger works well in a long RPG). Pick the speed, and whether it toggles or only runs
      while held, in the in-game menu under <b>Controls</b> or in Settings → Controllers.</p>
    <p><b>Rewind</b> is off until you give it a button there; then hold it (or <b>Backspace</b>) to go back a few seconds. It works on
      cartridge and handheld systems when you play alone, and starts the next time you open a game.</p>
  </section>

  <section class="card">
    <h2><Icon name="trophy" /> 6. RetroAchievements</h2>
    <p>Link your <a class="link" href="https://retroachievements.org" target="_blank" rel="noopener">RetroAchievements</a> account in
      <a class="link" href="/settings/achievements" onclick={(e) => go(e, "/settings/achievements")}>Settings → RetroAchievements</a>
      to see each game's achievements and your progress on its page.</p>
  </section>

  <section class="card">
    <h2><Icon name="help" /> Something not working?</h2>
    <ul>
      <li><b>No sound:</b> click the page or press a key once. Browsers block game audio until you've used a mouse or keyboard, and a controller press doesn't count.</li>
      <li><b>Buttons feel wrong:</b> Settings → Controllers lets you remap them for every system or for one system. "Positional" puts confirm on the bottom face button, like RetroArch.</li>
      <li><b>A game won't start:</b> it may need a BIOS file your admin hasn't added yet; the game's page says which one.</li>
      <li><b>PSP games need a secure (https://) address.</b></li>
    </ul>
  </section>
  {#if !window.rcadeDesktop && DESKTOP_AVAILABLE}
    <section class="card support">
      <h2><Icon name="monitor" /> The desktop app</h2>
      <p>Play PlayStation 2, GameCube, Wii, Dreamcast and more on a Windows or Linux PC, and every other system at full native speed. Same account, same saves.</p>
      <a class="btn" href="/desktop" onclick={(e) => go(e, "/desktop")}><Icon name="download" size={16} /> Get the desktop app</a>
    </section>
  {/if}
  {#if app.status?.support_link !== false}
    <section class="card support">
      <h2><Icon name="star" /> Support RcadeStation</h2>
      <p>RcadeStation is free and open source, made in spare time. If you enjoy it, you can help keep it going.</p>
      <a class="btn primary" href={SUPPORT_URL} target="_blank" rel="noopener">♥ Support on Ko-fi</a>
    </section>
  {/if}
</div>

<style>
  .help { max-width: 900px; }
  .support .btn { display: inline-flex; margin-top: 0.8rem; text-decoration: none; }
  h1 { margin: 0.4rem 0 0.4rem; font-size: clamp(1.7rem, 3.5vw, 2.4rem); }
  .lead { margin: 0 0 1.5rem; line-height: 1.5; }
  section { margin-bottom: 1rem; line-height: 1.6; }
  h2 { display: flex; gap: 0.6rem; align-items: center; font-size: 1.15rem; margin: 0 0 0.8rem; }
  ul { margin: 0; padding-left: 1.2rem; display: grid; gap: 0.35rem; }
  p { margin: 0.6rem 0 0; }
  .keys { display: grid; gap: 0.55rem; }
  .keys > div { display: flex; align-items: center; gap: 0.8rem; }
  .k { display: inline-flex; gap: 0.3rem; align-items: center; min-width: 150px; color: var(--muted); font-size: 0.9rem; }
  .inline { display: inline-flex; gap: 0.3rem; align-items: center; vertical-align: middle; }
  .small { font-size: 0.85rem; }
  .link { color: var(--sky); text-decoration: underline; }
</style>
