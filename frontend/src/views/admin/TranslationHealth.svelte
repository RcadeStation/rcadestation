<script>
  // Translation health: each night a few Japanese games are played with Translate on by the
  // boot test browser, and what was read, translated and missed is kept. See text_games()
  // in backend/app/boottest.py and the reports in backend/app/textlog.py.
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { toast } from "../../lib/state.svelte.js";
  import Icon from "../../components/Icon.svelte";

  let d = $state(null);
  let shot = $state(null);
  async function load() {
    try { d = await api.get("/api/admin/boottest/text?days=30"); } catch (e) { toast(e.message, "error"); }
  }
  onMount(load);

  async function save(k, v) {
    try { await api.put("/api/admin/boottest/settings", { [k]: typeof v === "string" && k.startsWith("test_") ? v : Number(v) }); await load(); }
    catch (e) { toast(e.message, "error"); }
  }
  let counts = $derived([0, 3, 6, 10, 15, 20, 25, 30, 40].filter((n) => n <= (d?.settings.max_translate ?? 15)));
  async function runNow() {
    try { await api.post("/api/admin/boottest/run", { text: true }); toast("The test browser starts the translation trials within a minute"); } catch (e) { toast(e.message, "error"); }
  }
  const pct = (a, b) => (b ? Math.round((a / b) * 100) : null);
  const when = (t) => new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  let trials = $derived(d?.trials || []);
  let total = $derived(trials.reduce((n, t) => ({ asked: n.asked + t.asked, translated: n.translated + t.translated, missed: n.missed + t.missed }),
    { asked: 0, translated: 0, missed: 0 }));
</script>

<section class="stack">
  <div class="row"><h3>Translation</h3><span class="grow"></span>
    {#if trials.length}<span class="chip">{trials.length} games tried</span>
      <span class="chip">{pct(total.translated, total.asked) ?? "–"}% of texts translated</span>
      {#if total.missed}<span class="chip warn"><Icon name="info" size={14} /> {total.missed} times text was left in Japanese</span>{/if}{/if}
  </div>
  <p class="muted small">Each night the test browser plays a few Japanese games with Translate on, RPGs and adventures first, pressing through their menus and text. Every time Japanese stays on screen untranslated, the game sends a report with its picture, kept in the server's textlog folder for fixing the translator.</p>
  {#if d}
    <div class="row">
      <label class="row small">Games a night
        <select class="input" style="width:auto" value={d.settings.translate} onchange={(e) => save("translate", e.currentTarget.value)}>
          {#each counts as n}<option value={n}>{n === 0 ? "Off" : n}</option>{/each}
        </select></label>
      <label class="row small">Each played for
        <select class="input" style="width:auto" value={d.settings.translate_secs} onchange={(e) => save("translate_secs", e.currentTarget.value)}>
          {#each [120, 180, 300, 480] as n}<option value={n}>{n / 60} min</option>{/each}
        </select></label>
      <span class="grow"></span>
      <button class="btn small" onclick={runNow}><Icon name="play" /> Run now</button>
    </div>
    <div class="row">
      <label class="row small grow">Local model for the trials' English
        <input class="input" style="flex:1" value={d.settings.test_llm_url} placeholder="Address, e.g. http://my-pc.local:11434/v1"
          onchange={(e) => save("test_llm_url", e.currentTarget.value)} /></label>
      <input class="input" style="width:200px" value={d.settings.test_llm_model} placeholder="Model, e.g. qwen3:30b-instruct"
        onchange={(e) => save("test_llm_model", e.currentTarget.value)} />
    </div>
    <p class="muted small">{d.settings.test_llm_url && d.settings.test_llm_model
      ? "The trials translate with this model, up to 40 games a night: the site's translator and its free allowance are left to players, and the trials' English is kept apart from theirs."
      : "Empty: the trials use the site's translator, 400 lines a night at most, 15 games."}</p>
    {#if trials.length}
      <div class="scroll"><table>
        <thead><tr><th>Night</th><th>Game</th><th>System</th><th>Screens read</th><th>Japanese lines</th><th>Translated</th><th>Left in Japanese</th><th>Read time</th><th></th></tr></thead>
        <tbody>
          {#each trials as t (t.id)}
            <tr class:bad={t.error || (t.asked && pct(t.translated, t.asked) < 50)}>
              <td>{when(t.at)}</td><td class="title" title={t.title}>{t.title}</td><td class="muted">{t.system_id}</td>
              <td>{t.reads}</td><td>{t.lines || "–"}</td>
              <td>{t.translated} of {t.asked}</td><td>{t.missed || "–"}</td>
              <td>{t.read_ms != null ? `${t.read_ms} ms` : "–"}</td>
              <td>{#if t.error}<span class="chip bad" title={t.error}>Error</span>{/if}
                {#if t.shot}<button class="btn small" onclick={() => (shot = t)}>Picture</button>{/if}</td>
            </tr>
          {/each}
        </tbody>
      </table></div>
    {:else}
      <p class="muted small">No trials yet: the first ones run tonight after the boot tests, or press Run now.</p>
    {/if}
  {/if}
</section>

{#if shot}
  <div class="veil" role="presentation" onclick={() => (shot = null)}>
    <figure class="card inner"><img src={`/api/admin/boottest/textshot/${shot.run_id}/${shot.game_id}.png`} alt={`${shot.title} at the end of its trial`} />
      <figcaption class="muted small">{shot.title}: the last picture of its trial</figcaption></figure>
  </div>
{/if}

<style>
  .row { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
  h3 { margin: 0; }
  .small { font-size: 0.85rem; }
  p { max-width: 980px; margin: 0; }
  .scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 0.45rem 0.6rem; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { color: var(--muted); font-weight: 500; }
  td.title { max-width: 280px; overflow: hidden; text-overflow: ellipsis; }
  tr.bad td:first-child { box-shadow: inset 3px 0 0 var(--bad, #e5484d); }
  .veil { position: fixed; inset: 0; background: rgb(0 0 0 / 0.7); display: grid; place-items: center; z-index: 50; }
  figure { margin: 0; max-width: min(90vw, 900px); }
  figure img { width: 100%; image-rendering: pixelated; }
</style>
