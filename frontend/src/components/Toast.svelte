<script>
  import { app } from "../lib/state.svelte.js";
</script>

{#if app.toast}
  {#key app.toast.id}
    <div class="toast" class:error={app.toast.kind === "error"} role="status">{app.toast.msg}</div>
  {/key}
{/if}

<style>
  .toast {
    position: fixed; left: 50%; bottom: 2rem; transform: translateX(-50%); z-index: 1000;
    background: var(--surface-solid); border: 1px solid var(--line); padding: 0.8rem 1.3rem; border-radius: 14px;
    box-shadow: 0 20px 50px -10px rgba(0,0,0,.6); animation: pop 0.25s ease; font-weight: 500; max-width: 90vw;
  }
  .error { border-color: var(--danger); color: var(--danger); }
  @keyframes pop { from { opacity: 0; transform: translate(-50%, 10px); } }
</style>
