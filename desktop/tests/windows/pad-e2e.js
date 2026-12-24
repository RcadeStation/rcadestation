(function(){
  if (window.__rt) return; window.__rt = 1;
  const probe = (m) => navigator.sendBeacon("/api/status?probe=" + encodeURIComponent("PAD " + m));
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  if (location.pathname !== "/system/nes") {
    (async () => {
      const r = await fetch("/api/auth/login", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({username:"enginetest_tmp", password:"EngTest-4417x"})});
      const p = await (await fetch("/api/me/prefs")).json();
      p.input = { ...(p.input || {}), ffKey: "rt", ffMode: "hold" };
      await fetch("/api/me/prefs", {method:"PUT", headers:{"Content-Type":"application/json"}, body: JSON.stringify(p)});
      probe("login " + r.status + ", RT = hold fast forward");
      location.href = "/system/nes";
    })();
    return;
  }
  (async () => {
    await wait(4000);
    document.querySelector('[data-game-id="12258"]').click();
    await wait(1500);
    const btns = [...document.querySelectorAll(".btn.primary.big, .btn")];
    const play = btns.find((b) => /^\s*(Play|Resume)/.test(b.textContent)) ;
    // start from the beginning (no resume) so Start does the same each time
    const fresh = btns.find((b) => /Start over|from the start|New game/i.test(b.textContent));
    (fresh || play).click();
    probe("pressed " + (fresh || play).textContent.trim());
    const t0 = Date.now();
    let last = "";
    while (Date.now() - t0 < 40000) {
      await wait(250);
      try {
        const s = await window.rcadeDesktop.engine.status();
        const f = document.querySelector("iframe");
        const line = `paused=${s.paused} speed=${s.speed} input=${s.input.join(",")} focus=${document.hasFocus()}/${!!f?.contentDocument?.hasFocus()} pads=${(navigator.getGamepads() || []).filter(Boolean).length}`;
        if (line !== last) { probe(`${((Date.now() - t0) / 1000).toFixed(1)}s ${line} frames=${s.frames}`); last = line; }
      } catch (e) {}
    }
    const f = document.querySelector("iframe");
    probe("menu open: " + !!f?.contentDocument?.querySelector(".items"));
  })().catch((e) => probe("script error " + e));
})();
