<script>
  // "Get the desktop app": the right download for this PC, one button, and how to install it.
  import { onMount } from "svelte";
  import { api } from "../lib/api.js";
  import { toast } from "../lib/state.svelte.js";
  import { bridge, detectOS, linuxKind, DESKTOP_AVAILABLE } from "../lib/desktop.js";
  import Icon from "../components/Icon.svelte";

  const os = detectOS();
  const b = bridge();
  let dl = $state(null);
  let err = $state("");
  let linux = $state(linuxKind());
  const server = location.origin;

  onMount(async () => {
    if (!DESKTOP_AVAILABLE) return;
    try { dl = await api.get("/api/desktop/downloads"); } catch (e) { err = e.message; }
  });

  const file = (o, k) => dl?.files.find((f) => f.os === o && f.kind === k);
  let main = $derived(os === "windows" ? file("windows", "installer") : os === "linux" ? file("linux", linux) : null);
  const OS_NAME = { windows: "Windows", linux: "Linux", mac: "Mac", chromeos: "Chromebook", android: "Android", ios: "iPhone or iPad", unknown: "this device" };
  const KIND = {
    installer: "Windows installer", portable: "Windows, no install (zip)",
    appimage: "Linux AppImage (any distro)", deb: "Linux .deb (Ubuntu, Debian, Mint, Pop!_OS)", rpm: "Linux .rpm (Fedora, openSUSE)",
  };
  function size(n) {
    if (!n) return "";
    return n > 1e6 ? `${(n / 1e6).toFixed(n > 1e8 ? 0 : 1)} MB` : `${Math.round(n / 1e3)} KB`;
  }
  async function copyServer() {
    try { await navigator.clipboard.writeText(server); toast("Address copied"); } catch { toast(server); }
  }
</script>

<div class="page desk">
  {#if !DESKTOP_AVAILABLE}
    <h1><Icon name="monitor" /> RcadeStation for your PC</h1>
    <p class="lead muted">A desktop app for Windows and Linux is on its way. It will play PlayStation 2, GameCube, Wii, Dreamcast and more natively on your PC,
      with the same player, menus, account and saves as here. It isn't available to download yet: it'll appear here when it's ready.</p>
  {:else}
  <h1><Icon name="monitor" /> RcadeStation for your PC</h1>
  <p class="lead muted">The desktop app plays your library from this server natively on a Windows or Linux PC:
    PlayStation 2 and 3, GameCube, Wii, Wii U, Xbox, Dreamcast and more, and the rest of your library natively too. Your account, saves and play time stay the same.</p>
  <div class="card"><Icon name="info" /> This is an early test version. Please report anything odd in the RcadeStation Discord's bug reports channel.
    When a new version is out, the app tells you and updates itself in one click.</div>

  {#if b}
    <div class="card ok"><Icon name="check" /> You're using the desktop app already (version {b.version}).</div>
  {/if}

  {#if err}<div class="card err">{err}</div>{/if}

  {#if dl}
    {#if main}
      <section class="card hero">
        <div class="grow">
          <div class="muted small">Your computer: {OS_NAME[os]}</div>
          <a class="btn primary big" href={main.url} download={main.here ? (main.save_as || main.name) : undefined}>
            <Icon name="download" /> Download for {OS_NAME[os]}
          </a>
          <div class="muted small">{KIND[main.kind]}{main.version ? ` · version ${main.version}` : ""}{main.size ? ` · ${size(main.size)}` : ""}</div>
          {#if os === "linux"}
            <div class="seg" role="group" aria-label="Linux package">
              {#each ["appimage", "deb", "rpm"] as k}
                <button class:on={linux === k} onclick={() => (linux = k)}>{k === "appimage" ? "AppImage" : "." + k}</button>
              {/each}
            </div>
          {/if}
        </div>
      </section>

      <section class="card">
        <h2>Installing it</h2>
        {#if os === "windows"}
          <ol>
            <li>Open the file you just downloaded (<b>RcadeStation setup</b>, in your Downloads folder).</li>
            <li>If Windows shows <b>"Windows protected your PC"</b>, choose <b>More info</b>, then <b>Run anyway</b>. The app is open source and not signed by a company yet, which is why Windows asks.</li>
            <li>Follow the installer. It doesn't need an administrator password, and it adds RcadeStation to your Start menu.</li>
            <li>Open RcadeStation. When it asks for your server, enter the address below, then sign in as usual.</li>
          </ol>
        {:else if linux === "appimage"}
          <ol>
            <li>Right-click the downloaded <b>.AppImage</b> file, open <b>Properties</b> and turn on <b>Allow executing file as program</b> (or run <code>chmod +x</code> on it).</li>
            <li>Double-click it to start RcadeStation. You can keep the file anywhere, such as a folder called Applications in your home folder.</li>
            <li>When it asks for your server, enter the address below, then sign in as usual.</li>
          </ol>
        {:else if linux === "deb"}
          <ol>
            <li>Double-click the downloaded <b>.deb</b> file to open it in your software center, then choose <b>Install</b>.
              Or in a terminal: <code>sudo apt install ./{main.name}</code> from your Downloads folder.</li>
            <li>Open <b>RcadeStation</b> from your applications menu.</li>
            <li>When it asks for your server, enter the address below, then sign in as usual.</li>
          </ol>
        {:else}
          <ol>
            <li>Double-click the downloaded <b>.rpm</b> file to open it in your software center, then choose <b>Install</b>.
              Or in a terminal: <code>sudo dnf install ./{main.name}</code> from your Downloads folder.</li>
            <li>Open <b>RcadeStation</b> from your applications menu.</li>
            <li>When it asks for your server, enter the address below, then sign in as usual.</li>
          </ol>
        {/if}
        <div class="addr">
          <span class="muted">Server address</span>
          <code>{server}</code>
          <button class="btn small" onclick={copyServer}>Copy</button>
        </div>
        <p class="muted small">The first time you play a system, the app downloads its emulator for you. PlayStation 2 and Xbox also need your own console's BIOS, and PlayStation 3 the PS3 system software (PS3UPDAT.PUP), which your server admin adds.</p>
      </section>
    {:else}
      <section class="card">
        <h2>Not for {OS_NAME[os]} yet</h2>
        <p class="muted">The desktop app runs on Windows and Linux PCs. {os === "android" || os === "ios" ? "On this device, keep playing right here in the browser." : ""}
          Open this page on a Windows or Linux PC to get it: <code>{server}/desktop</code></p>
      </section>
    {/if}

    <section class="card">
      <h2>All downloads</h2>
      <div class="files">
        {#each dl.files as f}
          <a class="file" href={f.url} download={f.here ? (f.save_as || f.name) : undefined}>
            <Icon name="download" size={16} />
            <span class="grow">{KIND[f.kind]}</span>
            <span class="muted small">{f.version ? `v${f.version}` : ""} {size(f.size)}</span>
          </a>
        {/each}
      </div>
      {#if !dl.files.some((f) => f.here)}
        <p class="muted small">These download from the RcadeStation release on GitHub; just click, there's nothing else to set up.</p>
      {/if}
    </section>
  {:else if !err}
    <div class="spinner"></div>
  {/if}
  {/if}
</div>

<style>
  .desk { max-width: 820px; display: grid; gap: 1.2rem; }
  h1 { display: flex; gap: 0.6rem; align-items: center; margin: 0; }
  .lead { margin: 0; }
  h2 { margin: 0 0 0.8rem; font-size: 1.15rem; }
  .hero .grow { display: grid; gap: 0.7rem; justify-items: start; }
  .big { font-size: 1.15rem; padding: 0.9rem 1.6rem; gap: 0.6rem; }
  ol { margin: 0; padding-left: 1.3rem; display: grid; gap: 0.6rem; line-height: 1.5; }
  code { background: var(--surface-2); padding: 0.1em 0.45em; border-radius: 6px; overflow-wrap: anywhere; }
  .addr { display: flex; gap: 0.8rem; align-items: center; flex-wrap: wrap; margin-top: 1.2rem; padding: 0.8rem 1rem; border-radius: 12px; background: var(--surface); }
  .addr code { font-size: 1.05rem; }
  .files { display: grid; gap: 4px; }
  .file { display: flex; gap: 0.7rem; align-items: center; padding: 0.6rem 0.8rem; border-radius: 10px; color: inherit; text-decoration: none; background: var(--surface); }
  .file:hover, .file:focus-visible { background: var(--surface-2); color: var(--sky); }
  .seg { display: inline-flex; gap: 4px; padding: 4px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); }
  .seg button { border: 0; background: none; padding: 0.4rem 0.8rem; border-radius: 8px; cursor: pointer; color: var(--muted); font-weight: 500; }
  .seg button.on { background: var(--grad-soft); color: var(--text); }
  .ok { display: flex; gap: 0.6rem; align-items: center; color: var(--ok); }
  .err { color: var(--danger); }
  .small { font-size: 0.85rem; margin: 0; }
  p { margin: 0.8rem 0 0; }
</style>
