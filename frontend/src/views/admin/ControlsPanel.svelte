<script>
  import { app, savePrefs } from "../../lib/state.svelte.js";
  import { RETRO_BUTTONS, MENU_COMBOS, HOTKEYS, FF_SPEEDS, RW_SPEEDS, buttonsFor, playerMapping, remapKey } from "../../lib/prefs.js";
  import { STYLES, ffKeyName, styleForPlayer } from "../../lib/padstyle.js";
  import RemapGrid from "../../components/RemapGrid.svelte";
  import PadTester from "../../components/PadTester.svelte";

  let player = $state(0);
  let scope = $state(""); // "" = all systems, else a system id

  const input = app.prefs.input;
  let sysCtl = $derived(scope ? app.prefs.systems[scope]?.controls : null);
  // the player's own controller: some have their own defaults and remaps
  let style = $derived((app.gamepads, styleForPlayer(player, app.padStyle)));
  let mapping = $derived(playerMapping(input, sysCtl, player, style, scope));
  let buttons = $derived(scope ? buttonsFor(scope) : RETRO_BUTTONS);

  function assign(i, label) {
    const key = remapKey(player, style);
    if (scope) {
      const sp = (app.prefs.systems[scope] ||= {});
      sp.controls ||= {};
      (sp.controls[key] ||= {})[i] = label;
    } else {
      input.custom ||= {};
      (input.custom[key] ||= {})[i] = label;
    }
    savePrefs();
  }

  function resetPlayer() {
    const key = remapKey(player, style);
    if (scope) delete app.prefs.systems[scope]?.controls?.[key];
    else if (input.custom) delete input.custom[key];
    savePrefs();
  }

  function toggleCombo(id) {
    const set = new Set(input.menuCombo);
    set.has(id) ? set.delete(id) : set.add(id);
    if (!set.size) set.add("select+start");
    input.menuCombo = [...set];
    savePrefs();
  }
</script>

<div class="stack">
  <div class="opt">
    <div><b>Button layout</b><div class="muted">Positional matches RetroArch: the bottom face button is B on Nintendo pads.</div></div>
    <select class="input" bind:value={input.layout} onchange={savePrefs}>
      <option value="positional">Positional (RetroArch default)</option>
      <option value="labels">Match button labels</option>
    </select>
  </div>

  <div class="opt">
    <div><b>Open the in-game menu with</b><div class="muted">Esc or F1 on a keyboard always works too.</div></div>
    <div class="row">
      {#each MENU_COMBOS as c}
        <button class="btn small" class:primary={input.menuCombo.includes(c.id)} onclick={() => toggleCombo(c.id)}>{c.name}</button>
      {/each}
    </div>
  </div>

  <div class="opt">
    <div><b>Fast forward button</b><div class="muted">Space on a keyboard. Also in the in-game menu under Controls.</div></div>
    <div class="row">
      <select class="input" bind:value={input.ffKey} onchange={savePrefs}>
        {#each HOTKEYS as k}<option value={k}>{ffKeyName(k, app.padStyle)}</option>{/each}
      </select>
      <select class="input" bind:value={input.ffMode} onchange={savePrefs} disabled={input.ffKey === "none"}>
        <option value="toggle">Press to toggle</option>
        <option value="hold">Hold to speed up</option>
      </select>
      <select class="input" bind:value={input.ffSpeed} onchange={savePrefs}>
        {#each FF_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
      </select>
    </div>
  </div>

  <div class="opt">
    <div><b>Rewind button</b><div class="muted">Hold it to go back in time (Backspace on a keyboard). Cartridge and handheld systems only, playing alone.
      A lone button also reaches the game, so pick one it doesn't use.</div></div>
    <div class="row">
      <select class="input" bind:value={input.rwKey} onchange={savePrefs}>
        {#each HOTKEYS as k}<option value={k}>{k === "none" ? "Off" : ffKeyName(k, app.padStyle)}</option>{/each}
      </select>
      <select class="input" bind:value={input.rwSpeed} onchange={savePrefs} disabled={input.rwKey === "none"}>
        {#each RW_SPEEDS as sp}<option value={sp.id}>{sp.name}</option>{/each}
      </select>
    </div>
  </div>

  <div class="section-title">Remap buttons</div>
  <div class="row">
    <select class="input narrow" bind:value={scope} aria-label="Which systems">
      <option value="">All systems</option>
      {#each app.systems as s}<option value={s.id}>{s.name} only</option>{/each}
    </select>
    {#each [0, 1, 2, 3] as p}
      <button class="btn small" class:primary={player === p} onclick={() => (player = p)}>Player {p + 1}</button>
    {/each}
    <span class="grow"></span>
    <button class="btn small" onclick={resetPlayer}>Reset player {player + 1}</button>
  </div>
  <div class="muted">
    {#if app.gamepads}
      {app.gamepads} controller{app.gamepads > 1 ? "s" : ""} connected ({STYLES[app.padStyle].name} style). Controllers take player slots in the order they connect.
    {:else}
      Connect a controller and press any button so the browser can see it.
    {/if}
    {#if scope}<br />Changes here apply only to {app.systems.find((s) => s.id === scope)?.name} and override the all-systems layout.{/if}
  </div>

  <RemapGrid {buttons} {mapping} {style} onassign={assign} />

  <div class="section-title">Controller test</div>
  <p class="muted" style="margin:0">Press buttons and move sticks to see exactly what your browser reports. Anything that lights up here can be mapped above.</p>
  <PadTester />
</div>

<style>
  .opt { display: flex; justify-content: space-between; gap: 2rem; align-items: center; flex-wrap: wrap; }
  .opt .input { max-width: 280px; width: auto; }
  .opt .muted { font-size: 0.85rem; }
  .narrow { width: auto; max-width: 300px; }
</style>
