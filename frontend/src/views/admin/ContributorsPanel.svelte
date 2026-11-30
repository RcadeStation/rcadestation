<script>
  // Who may add missing games. Admins set any rank; curators can make
  // ordinary members contributors (or undo it).
  import { onMount } from "svelte";
  import { api } from "../../lib/api.js";
  import { app, toast } from "../../lib/state.svelte.js";
  import Avatar from "../../components/Avatar.svelte";
  import { rank } from "../../lib/ranks.js";
  let C = $derived(rank("contributor")), CU = $derived(rank("curator")), M = $derived(rank("member"));

  let people = $state([]);
  let q = $state("");
  const isAdmin = $derived(!!app.user?.is_admin);
  onMount(async () => { try { people = await api.get("/api/contributors"); } catch (e) { toast(e.message, "error"); } });

  async function setRank(u, r) {
    if (r === "admin" && !confirm(`Make ${u.username} an admin? Admins have full control of the site, including users, the library and settings.`)) { people = [...people]; return; }
    try {
      people = await api.put(`/api/users/${u.id}/rank`, { rank: r });
      toast(r ? `${u.username} is now a ${rank(r).name}` : `${u.username} no longer has a rank`);
    } catch (e) { toast(e.message, "error"); people = [...people]; }
  }
  // a curator can't change admins, other curators or themselves
  const locked = (u) => !isAdmin && (u.is_admin || u.rank === "curator" || u.id === app.user.id);
  let shown = $derived(people.filter((u) => !q.trim() || u.username.toLowerCase().includes(q.trim().toLowerCase())));
</script>

<h2>{C.plural}</h2>
<p class="muted">
  <b style:color={C.color || null}>{C.plural}</b> can add games from a system's <i>Missing games</i> list by uploading their own dump; only an unmodified dump
  that matches No-Intro's records is accepted. <b style:color={CU.color || null}>{CU.plural}</b> can also make people {C.plural.toLowerCase()}.{#if isAdmin} Only admins make {CU.plural.toLowerCase()}. Rename ranks or change their colours in Settings › Site.{/if}
</p>
<input class="input narrow" placeholder="Find a person…" bind:value={q} style="margin: 0.6rem 0 1rem" />
<div class="list">
  {#each shown as u (u.id)}
    <div class="li">
      <Avatar avatar={u.avatar} name={u.username} size={30} />
      <div class="grow"><b>{u.username}</b>
        {#if u.is_admin}<span class="muted"> · admin</span>{/if}
        {#if u.uploads}<span class="muted"> · {u.uploads} game{u.uploads === 1 ? "" : "s"} added</span>{/if}
      </div>
      <select class="input rank" value={u.is_admin ? "admin" : u.rank} disabled={locked(u) || (u.is_admin && u.id === app.user.id)} onchange={(e) => setRank(u, e.currentTarget.value)}
        title={locked(u) ? "Only an admin can change this" : ""}>
        <option value="">{M.name}</option>
        <option value="contributor">{C.name}</option>
        {#if isAdmin || u.rank === "curator"}<option value="curator">{CU.name}</option>{/if}
        {#if isAdmin || u.is_admin}<option value="admin">{rank("admin").name} (full control)</option>{/if}
      </select>
    </div>
  {/each}
</div>

<style>
  .list { display: grid; gap: 0.4rem; max-width: 46rem; }
  .li { display: flex; align-items: center; gap: 0.8rem; padding: 0.55rem 0.8rem; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); }
  .grow { flex: 1; min-width: 0; }
  .rank { width: 11rem; flex: none; }
  .narrow { max-width: 22rem; }
</style>
