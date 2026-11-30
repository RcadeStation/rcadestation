<script>
  // Bottom-right achievement notifications. `push()` is also what live unlocks
  // will call once RcadeStation is approved to award achievements.
  let queue = $state([]);
  let current = $state(null);
  let timer;

  export function push(item) {
    queue.push({ ...item, key: Math.random() });
    if (!current) next();
  }

  function next() {
    current = queue.shift() || null;
    clearTimeout(timer);
    if (current) timer = setTimeout(() => { current = null; setTimeout(next, 350); }, current.duration || 5000);
  }
</script>

{#if current}
  {#key current.key}
    <div class="pop" class:unlock={current.kind === "unlock"} role="status">
      {#if current.icon}<img src={current.icon} alt="" />{/if}
      <div class="txt">
        <div class="eyebrow">{current.eyebrow || "RetroAchievements"}</div>
        <div class="title">{current.title}</div>
        {#if current.subtitle}<div class="sub">{current.subtitle}</div>{/if}
      </div>
      {#if current.points}<div class="pts">{current.points}</div>{/if}
    </div>
  {/key}
{/if}

<style>
  .pop {
    position: fixed; right: 1.5rem; bottom: 1.5rem; z-index: 40; display: flex; gap: 0.9rem; align-items: center;
    min-width: 300px; max-width: min(440px, 90vw); padding: 0.8rem 1rem 0.8rem 0.8rem; border-radius: 16px;
    background: color-mix(in srgb, var(--surface-solid) 92%, transparent); border: 1px solid var(--line);
    box-shadow: 0 20px 50px -10px rgba(0,0,0,.75); backdrop-filter: blur(10px);
    animation: slide 0.35s cubic-bezier(.2,.9,.3,1.2), out 0.3s ease 4.7s forwards;
  }
  .pop.unlock { border-color: #f5c84c; box-shadow: 0 0 0 1px #f5c84c55, 0 20px 50px -10px rgba(0,0,0,.75), 0 0 40px -10px #f5c84c; }
  @keyframes slide { from { transform: translateX(120%); opacity: 0; } }
  @keyframes out { to { transform: translateX(120%); opacity: 0; } }
  img { width: 56px; height: 56px; border-radius: 10px; flex: none; }
  .txt { min-width: 0; flex: 1; }
  .eyebrow { font-size: 0.68rem; letter-spacing: 0.12em; text-transform: uppercase; color: #f5c84c; font-weight: 700; }
  .title { font-weight: 700; font-size: 1rem; line-height: 1.2; margin-top: 2px; }
  .sub { font-size: 0.85rem; color: var(--muted); margin-top: 2px; }
  .pts { font-weight: 800; color: #f5c84c; font-size: 1.05rem; }
</style>
