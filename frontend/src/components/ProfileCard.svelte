<script>
  // A player's profile: totals, most played and recent history.
  import { onMount } from "svelte";
  import { api, media, fmtTime, fmtAgo } from "../lib/api.js";
  import { app, toast } from "../lib/state.svelte.js";
  import { rank as rankInfo } from "../lib/ranks.js";
  import { autoFocus } from "../lib/gamepad.js";
  import Avatar from "./Avatar.svelte";

  let { user, onclose } = $props(); // user: presence entry (id, name, avatar, online, playing, lobby)
  let prof = $state(null);
  let err = $state("");

  onMount(async () => {
    try { prof = await api.get(`/api/users/${user.id}/profile`); } catch (e) { err = e.message; }
    setTimeout(() => autoFocus(document.querySelector(".profile")), 30);
    const back = () => onclose?.();
    window.addEventListener("rcade:back", back);
    return () => window.removeEventListener("rcade:back", back);
  });

  function openGame(id) { onclose?.(); app.sheet = id; }

  // Rank: admins set any rank for anyone else; curators move ordinary players
  // between Player and Contributor (the server checks the same rules).
  const LADDER = ["", "contributor", "curator", "admin"];
  let pending = $state(null);   // just set here, until the live list catches up
  let cur = $derived(pending ?? (user.role || ""));
  let curator = $derived(!app.user?.is_admin && app.user?.rank === "curator");
  let allowed = $derived(
    !app.user || user.id === app.user.id || user.passive ? []
      : app.user.is_admin ? LADDER
      : curator && ["", "contributor"].includes(cur) ? ["", "contributor"] : []);
  let busy = $state(false);
  async function setRank(r) {
    if (r === cur || busy || !allowed.includes(r)) return;
    if ((r === "admin" || cur === "admin") && !confirm(r === "admin"
      ? `Make ${user.name} an admin? Admins can change every setting and every account.`
      : `Remove ${user.name}'s admin rights?`)) return;
    busy = true;
    try {
      await api.put(`/api/users/${user.id}/rank`, { rank: r });
      pending = r;
      setTimeout(() => (pending = null), 3000);
      toast(`${user.name} is now ${/^[aeiou]/i.test(rankInfo(r).name) ? "an" : "a"} ${rankInfo(r).name}`);
    } catch (e) { toast(e.message, "error"); }
    busy = false;
  }
  let step = $derived(allowed.indexOf(cur));
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose?.()} />

<div class="overlay" role="presentation" onclick={(e) => e.target === e.currentTarget && onclose?.()}>
  <div class="profile card" data-nav-scope role="dialog" aria-label={`${user.name}'s profile`}>
    <header>
      <Avatar avatar={user.avatar} name={user.name} size={64} ring={user.online} />
      <div class="grow">
        <div class="name">{user.name}{#if user.badge} <span class="badge">{user.badge}</span>{/if}</div>
        <div class="status" class:on={user.online}>
          {#if user.playing}Playing {user.playing.title} ({user.playing.system})
          {:else if user.lobby}In a lobby · {user.lobby.game}
          {:else if user.online}Online
          {:else}{user.last_seen ? `Last seen ${fmtAgo(user.last_seen)}` : "Hasn't been online yet"}{/if}
        </div>
      </div>
      <button class="btn small icon" onclick={() => onclose?.()} aria-label="Close" data-autofocus>✕</button>
    </header>

    {#if allowed.length}
      <div class="rank">
        <span class="rl">Rank</span>
        <button class="btn small icon" title="Demote" aria-label="Demote" disabled={busy || step <= 0} onclick={() => setRank(allowed[step - 1])}>▼</button>
        <div class="seg" role="radiogroup" aria-label={`${user.name}'s rank`}>
          {#each allowed as r}
            {@const info = rankInfo(r)}
            <button role="radio" aria-checked={r === cur} class:on={r === cur} disabled={busy}
              style:--rc={info.color || "var(--text)"} onclick={() => setRank(r)}>{info.name}</button>
          {/each}
        </div>
        <button class="btn small icon" title="Promote" aria-label="Promote" disabled={busy || step < 0 || step >= allowed.length - 1} onclick={() => setRank(allowed[step + 1])}>▲</button>
      </div>
    {/if}

    {#if err}
      <div class="muted">{err}</div>
    {:else if !prof}
      <div class="spinner" style="margin:2rem auto"></div>
    {:else}
      <div class="stats">
        <div><b>{fmtTime(prof.totals.seconds)}</b><span>played</span></div>
        <div><b>{prof.totals.games}</b><span>games</span></div>
        <div><b>{prof.totals.favorites}</b><span>favorites</span></div>
        <div><b>{new Date(prof.created_at * 1000).toLocaleDateString(undefined, { month: "short", year: "numeric" })}</b><span>member since</span></div>
      </div>
      {#if prof.top_systems.length}
        <div class="systems">Favourite systems: {#each prof.top_systems as s, i}<span class="chip">{s.short} · {fmtTime(s.seconds)}</span>{/each}</div>
      {/if}

      {#if prof.top.length}
        <div class="section-title">Most played</div>
        <div class="top">
          {#each prof.top as g (g.id)}
            <button class="tg" onclick={() => openGame(g.id)} title={g.title}>
              {#if g.cover}<img src={media(g.cover)} alt="" />{:else}<span class="ph">{g.system}</span>{/if}
              <span class="t">{g.title}</span>
              <span class="muted small">{fmtTime(g.seconds)}</span>
            </button>
          {/each}
        </div>
      {/if}

      <div class="section-title">Recently played</div>
      {#if prof.recent.length}
        <div class="hist">
          {#each prof.recent as g (g.id)}
            <button class="row-g" onclick={() => openGame(g.id)}>
              {#if g.cover}<img src={media(g.cover)} alt="" />{:else}<span class="ph sm"></span>{/if}
              <span class="grow"><span class="t">{g.title}</span><span class="muted small">{g.system} · {g.launches} session{g.launches === 1 ? "" : "s"}</span></span>
              <span class="right"><b>{fmtTime(g.seconds)}</b><span class="muted small">{fmtAgo(g.last_played)}</span></span>
            </button>
          {/each}
        </div>
      {:else}
        <div class="muted">No games played yet.</div>
      {/if}
    {/if}
  </div>
</div>

<style>
  .rank { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; padding: 0.6rem 0.7rem; margin-bottom: 0.9rem; border-radius: 12px; background: var(--surface); }
  .rl { font-size: 0.72rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); margin-right: 0.2rem; }
  .seg { display: flex; gap: 2px; padding: 2px; border-radius: 10px; background: var(--surface-2); flex: 1; }
  .seg button { all: unset; flex: 1; text-align: center; cursor: pointer; padding: 0.35rem 0.6rem; border-radius: 8px; font-size: 0.8rem; font-weight: 600; color: var(--muted); }
  .seg button:hover:not(:disabled), .seg button:focus-visible { color: var(--rc); box-shadow: inset 0 0 0 1px var(--rc); }
  .seg button.on { color: var(--bg); background: var(--rc); }
  .seg button:disabled { cursor: default; }
  .badge { font-size: 0.6rem; font-weight: 800; letter-spacing: 0.05em; padding: 0.05rem 0.32rem; border-radius: 4px; background: #5865f2; color: #fff; vertical-align: 3px; }
  .overlay { position: fixed; inset: 0; z-index: 120; display: grid; place-items: center; padding: 1.5rem; background: rgba(3, 2, 12, 0.55); backdrop-filter: blur(6px); animation: fade 0.15s; }
  @keyframes fade { from { opacity: 0; } }
  .profile { width: min(620px, 100%); max-height: 88vh; overflow-y: auto; background: var(--surface-solid); display: grid; gap: 0.8rem; animation: rise 0.22s cubic-bezier(.2,.8,.3,1); }
  @keyframes rise { from { transform: translateY(14px); opacity: 0; } }
  header { display: flex; gap: 1rem; align-items: center; }
  .name { font-size: 1.5rem; font-weight: 800; }
  .status { color: var(--muted); font-size: 0.9rem; }
  .status.on { color: var(--ok); }
  .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.5rem; }
  .stats div { display: grid; padding: 0.7rem; border-radius: 12px; background: var(--surface); text-align: center; }
  .stats b { font-size: 1.15rem; }
  .stats span { font-size: 0.72rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }
  .systems { display: flex; gap: 0.4rem; align-items: center; flex-wrap: wrap; font-size: 0.85rem; color: var(--muted); }
  .section-title { margin: 0.6rem 0 0; font-size: 1rem; }
  .top { display: grid; grid-template-columns: repeat(5, 1fr); gap: 0.6rem; }
  .tg { all: unset; cursor: pointer; display: grid; gap: 0.25rem; min-width: 0; border-radius: 10px; padding: 4px; }
  .tg img, .tg .ph { width: 100%; aspect-ratio: 3/4; object-fit: contain; border-radius: 8px; background: var(--surface-2); }
  .ph { display: grid; place-items: center; font-size: 0.7rem; color: var(--muted); }
  .t { display: block; font-size: 0.82rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .small { display: block; font-size: 0.74rem; }
  .hist { display: grid; gap: 2px; }
  .row-g { all: unset; box-sizing: border-box; cursor: pointer; display: flex; gap: 0.7rem; align-items: center; padding: 0.4rem 0.5rem; border-radius: 10px; min-width: 0; }
  .row-g img, .ph.sm { width: 34px; height: 44px; object-fit: contain; border-radius: 4px; background: var(--surface-2); flex: none; }
  .row-g .grow { min-width: 0; }
  .right { text-align: right; display: grid; flex: none; }
  .tg:hover, .tg:focus-visible, .row-g:hover, .row-g:focus-visible, :global(.pad-mode) .tg:focus, :global(.pad-mode) .row-g:focus { background: var(--grad-soft); outline: none; }
  @media (max-width: 560px) { .top { grid-template-columns: repeat(3, 1fr); } .stats { grid-template-columns: repeat(2, 1fr); } }
</style>
