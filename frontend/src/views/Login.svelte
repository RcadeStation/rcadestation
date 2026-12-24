<script>
  import { api } from "../lib/api.js";
  import Logo from "../components/Logo.svelte";
  import { connectLobby } from "../lib/lobby.svelte.js";
  import { app, navigate, refreshStatus, loadSystems } from "../lib/state.svelte.js";
  import { bridge } from "../lib/desktop.js";

  const desk = bridge();   // in the desktop app: which server this is, and a way to pick another

  let mode = $state("login");
  let username = $state("");
  let password = $state("");
  let password2 = $state("");
  let email = $state("");
  let err = $state("");
  let busy = $state(false);

  let signup = $derived(app.status?.registration_open ? "open" : "closed");

  async function submit(e) {
    e.preventDefault();
    err = "";
    if (mode === "register" && password !== password2) return (err = "Passwords don't match");
    busy = true;
    try {
      const body = { username, password, ...(mode === "register" ? { email } : {}) };
      await api.post(mode === "login" ? "/api/auth/login" : "/api/auth/register", body, { quiet401: true });
      const st = await refreshStatus();
      await loadSystems();
      connectLobby();
      // an admin who left first-time setup unfinished goes back to it
      navigate(st.user?.is_admin && !st.setup_complete ? "/setup" : "/", { replace: true });
    } catch (e) { err = e.message; } finally { busy = false; }
  }

  function switchTo(m) { mode = m; err = ""; }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit}>
    <div class="logo"><Logo height={130} /></div>

    {#if signup !== "closed"}
      <div class="tabs" role="tablist">
        <button type="button" role="tab" class:on={mode === "login"} onclick={() => switchTo("login")}>Sign in</button>
        <button type="button" role="tab" class:on={mode === "register"} onclick={() => switchTo("register")}>Create account</button>
      </div>
    {:else}
      <p class="muted">Sign in to play</p>
    {/if}

    <label class="field"><span>{mode === "login" ? "Username or email" : "Username"}</span>
      <input class="input" bind:value={username} autocomplete="username" required minlength="2" maxlength={mode === "login" ? 254 : 32} /></label>
    {#if mode === "register"}
      <label class="field"><span>Email</span>
        <input class="input" type="email" bind:value={email} autocomplete="email" required maxlength="254" /></label>
    {/if}
    <label class="field"><span>Password</span>
      <input class="input" type="password" bind:value={password} autocomplete={mode === "login" ? "current-password" : "new-password"} required /></label>
    {#if mode === "register"}
      <label class="field"><span>Confirm password</span>
        <input class="input" type="password" bind:value={password2} autocomplete="new-password" required /></label>
      <p class="hint muted">2–32 letters or numbers for your username, and at least 6 characters for your password.</p>
    {/if}

    {#if err}<div class="err">{err}</div>{/if}
    <button class="btn primary" disabled={busy}>{mode === "login" ? "Sign in" : "Create account"}</button>
    {#if signup === "closed"}
      <p class="hint muted">Need an account? Ask the admin of this RcadeStation.</p>
    {/if}
  </form>
  {#if desk}
    <p class="desk muted">
      Desktop app · connected to <b>{location.host}</b> ·
      {#if desk.changeServer}<button type="button" class="link" onclick={() => desk.changeServer()}>Change server</button> ·{/if}
      <button type="button" class="link" onclick={() => desk.settings()}>App settings</button>
    </p>
  {/if}
</div>

<style>
  .wrap { min-height: 100vh; display: grid; place-items: center; align-content: center; gap: 1rem; padding: 1rem; }
  .desk { font-size: 0.85rem; text-align: center; }
  .link { border: 0; background: none; padding: 0; color: var(--accent); cursor: pointer; font: inherit; text-decoration: underline; }
  form { width: min(420px, 100%); display: grid; gap: 1rem; padding: 2.2rem; text-align: center; }
  .logo { display: flex; justify-content: center; margin-bottom: 0.2rem; }
  p { margin: 0; }
  label { text-align: left; }
  .tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px; border-radius: 14px; background: var(--surface); border: 1px solid var(--line); }
  .tabs button { border: 0; background: none; padding: 0.6rem; border-radius: 10px; cursor: pointer; color: var(--muted); font-weight: 600; }
  .tabs button.on { background: var(--grad-soft); color: var(--text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent); }
  .hint { font-size: 0.82rem; text-align: left; }
  .err { color: var(--danger); font-size: 0.9rem; }
</style>
