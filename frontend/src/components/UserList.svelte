<script>
  // Right-hand panel: every account, who's online, and what they're playing.
  import { media, fmtAgo } from "../lib/api.js";
  import { app, navigate } from "../lib/state.svelte.js";
  import { lobby, send, watchUser } from "../lib/lobby.svelte.js";
  import Avatar from "./Avatar.svelte";
  import { rank } from "../lib/ranks.js";
  import ProfileCard from "./ProfileCard.svelte";
  let open = $state(null);

  let users = $derived.by(() => {
    const rank = (u) => (u.playing ? 0 : u.lobby ? 1 : u.online ? 2 : 3);
    return [...lobby.users].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  });
  let online = $derived(users.filter((u) => u.online && !u.group));   // separately grouped rows count in their own section
  // everyone grouped by their highest rank, like a Discord member list: the
  // people online first, then the rest of the group dimmed
  const ROLES = ["admin", "curator", "contributor", ""];
  let groups = $derived.by(() => {
    const ranked = ROLES.map((id) => {
      const all = users.filter((u) => !u.group && (u.role || "") === id);
      return { id, ...rank(id), on: all.filter((u) => u.online), off: all.filter((u) => !u.online) };
    });
    // rows that name their own group (site extensions) get a section of their own, after the ranks
    const extra = [...new Set(users.filter((u) => u.group).map((u) => u.group))].map((name) => {
      const all = users.filter((u) => u.group === name);
      return { id: "x:" + name, plural: name, color: "", on: all.filter((u) => u.online), off: all.filter((u) => !u.online) };
    });
    return [...ranked, ...extra].filter((g) => g.on.length || g.off.length);
  });

  function joinLobby(u) {
    if (lobby.current?.id === u.lobby.id) navigate(`/multiplayer/${u.lobby.id}`);
    else send("join", { id: u.lobby.id });
  }
</script>

<aside class="users">
  <div class="head">
    <span>Players</span>
    <span class="count"><span class="dot"></span>{online.length} online</span>
  </div>

  <div class="list">
    {#each groups as grp (grp.id)}
    <div class="sep" class:first={grp === groups[0]}><span style:color={grp.color || null}>{grp.plural}</span> · {grp.on.length}/{grp.on.length + grp.off.length}</div>
    {#each grp.on as u (u.id)}
      <div class="u on" class:me={u.id === app.user?.id} class:busy={u.playing || u.lobby}>
        <button class="hit" onclick={() => (open = u)} aria-label={`View ${u.name}'s profile`} title="View profile and game history"></button>
        <div class="av"><Avatar avatar={u.avatar} name={u.name} size={36} /><span class="pip"></span></div>
        <div class="info">
          <div class="name">{u.name}{#if u.badge} <span class="badge">{u.badge}</span>{/if}{#if u.id === app.user?.id} <span class="you">you</span>{/if}</div>
          {#if u.playing?.mode === "watch"}
            <div class="act"><span class="lbl">Watching</span> {u.playing.watching}{#if u.playing.title} <em>· {u.playing.title}</em>{/if}</div>
          {:else if u.playing}
            <div class="act playing">
              {#if u.playing.cover}<img src={media(u.playing.cover)} alt="" />{/if}
              <span><span class="lbl">{u.playing.mode === "multiplayer" ? "Multiplayer" : "Playing"}</span> {u.playing.title} <em>{u.playing.system}</em></span>
            </div>
          {:else if u.lobby}
            <div class="act">In lobby · {u.lobby.game}</div>
          {:else}
            <div class="act muted">Online</div>
          {/if}
          {#if !u.passive}
            {#if lobby.current && u.id !== app.user?.id && u.lobby?.id !== lobby.current.id && lobby.current.players.length < lobby.current.max}
              {#if lobby.invited[u.id]}
                <span class="join done">✓ Invited</span>
              {:else}
                <button class="join invite" onclick={() => send("invite", { user_id: u.id })}>+ Invite to your lobby</button>
              {/if}
            {:else if u.lobby && u.id !== app.user?.id && u.lobby.open > 0 && lobby.current?.id !== u.lobby.id}
              <button class="join" onclick={() => joinLobby(u)}>Join their lobby</button>
            {/if}
            {#if u.playing?.watchable && u.id !== app.user?.id && !app.playing}
              <button class="join watch" onclick={() => watchUser(u.id)}>Watch {u.name}'s game</button>
            {/if}
          {/if}
        </div>
      </div>
    {/each}
    {#each grp.off as u (u.id)}
      <div class="u">
        <button class="hit" onclick={() => (open = u)} aria-label={`View ${u.name}'s profile`} title="View profile and game history"></button>
        <div class="av"><Avatar avatar={u.avatar} name={u.name} size={30} /></div>
        <div class="info">
          <div class="name">{u.name}{#if u.badge} <span class="badge">{u.badge}</span>{/if}</div>
          <div class="act muted">{u.last_seen ? `Seen ${fmtAgo(u.last_seen)}` : "Never online"}</div>
        </div>
      </div>
    {/each}
    {/each}
  </div>
</aside>

{#if open}
  {@const live = lobby.users.find((x) => x.id === open.id) || open}
  <ProfileCard user={live} onclose={() => (open = null)} />
{/if}

<style>
  .users { position: sticky; top: var(--top-h, 78px); height: calc(100vh - var(--top-h, 78px)); display: flex; flex-direction: column; padding: 1.3rem 0.8rem; border-left: 1px solid var(--line);
    background: color-mix(in srgb, var(--bg) 70%, transparent); backdrop-filter: blur(20px); }
  .head { display: flex; justify-content: space-between; align-items: center; padding: 0 0.5rem 0.9rem; font-weight: 700; }
  .count { display: flex; gap: 0.4rem; align-items: center; font-size: 0.78rem; color: var(--muted); font-weight: 500; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 8px var(--ok); }
  .list { overflow-y: auto; display: grid; gap: 2px; align-content: start; }
  .u { position: relative; display: flex; gap: 0.65rem; align-items: center; padding: 0.5rem; border-radius: 12px; opacity: 0.5; }
  .u:hover { background: var(--surface-2); }
  .hit { all: unset; position: absolute; inset: 0; border-radius: 12px; cursor: pointer; }
  .hit:focus-visible, :global(.pad-mode) .hit:focus { box-shadow: 0 0 0 2px var(--sky); }
  /* the whole card opens the profile: content lets clicks through to .hit */
  .av, .info { pointer-events: none; }
  .u.on { opacity: 1; }
  .u.on.busy { background: var(--surface); }
  .u.me .name { color: var(--sky); }
  .av { position: relative; flex: none; }
  .pip { position: absolute; right: -2px; bottom: -2px; width: 11px; height: 11px; border-radius: 50%; background: var(--ok); border: 2px solid var(--bg); }
  .busy .pip { background: var(--accent-2); box-shadow: 0 0 8px var(--accent-2); }
  .info { min-width: 0; flex: 1; }
  .name { font-weight: 600; font-size: 0.92rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .you { font-size: 0.65rem; color: var(--muted); font-weight: 500; margin-left: 0.2rem; }
  .act { font-size: 0.78rem; color: var(--text); opacity: 0.85; line-height: 1.3; margin-top: 1px; }
  .act.playing { display: flex; gap: 0.45rem; align-items: center; }
  .act img { width: 22px; height: 28px; object-fit: contain; border-radius: 3px; flex: none; }
  .act .lbl { color: var(--accent-2); font-weight: 600; }
  .act em { font-style: normal; color: var(--muted); }
  /* after "all: unset", or it would undo the layering: links sit above the card's click area */
  .join { all: unset; position: relative; z-index: 1; pointer-events: auto; cursor: pointer; margin-top: 0.3rem; font-size: 0.75rem; font-weight: 600; color: var(--sky); }
  .join:hover, .join:focus-visible { text-decoration: underline; }
  .join.invite { color: var(--accent-2); }
  .join.watch { display: block; color: var(--ok); }
  .join.done { color: var(--ok); cursor: default; text-decoration: none; }
  .sep.first { padding-top: 0.1rem; }
  .badge { font-size: 0.58rem; font-weight: 800; letter-spacing: 0.05em; padding: 0.05rem 0.3rem; border-radius: 4px; margin-left: 0.2rem;
    background: #5865f2; color: #fff; vertical-align: 1px; }
  .tag { font-size: 0.62rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; margin-left: 0.25rem; }
  .sep { font-size: 0.68rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); padding: 1rem 0.5rem 0.4rem; }
</style>
