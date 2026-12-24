(function(){
  if (window.__rt) return; window.__rt = 1;
  const probe = (m) => navigator.sendBeacon("/api/status?probe=" + encodeURIComponent("SITE " + m));
  if (location.pathname !== "/system/nes") {
    fetch("/api/auth/login", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({username:"enginetest_tmp", password:"EngTest-4417x"})})
      .then(() => { location.href = "/system/nes"; });
    return;
  }
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  (async () => {
    await wait(4000);
    const card = document.querySelector('[data-game-id="12258"]');
    probe("card " + !!card);
    if (!card) { const s = document.querySelector('input[type=search]'); probe("no card"); return; }
    card.click();
    await wait(1500);
    const btn = document.querySelector(".btn.primary.big");
    probe("play button: " + (btn && btn.textContent.trim()));
    btn.click();
    await wait(9000);
    const f = document.querySelector("iframe");
    probe("iframe " + !!f + " html.class=" + document.documentElement.className);
    const fw = f.contentWindow;
    const key = (k, down) => fw.dispatchEvent(new KeyboardEvent(down ? "keydown" : "keyup", {key: k, bubbles: true}));
    const tap = (k) => { key(k, true); setTimeout(() => key(k, false), 150); };
    tap("Enter"); await wait(3000); tap("Enter"); await wait(3000);
    try { const st = await window.rcadeDesktop.engine.status(); probe("status fps " + st.fps.toFixed(1) + " frames " + st.frames); } catch (e) { probe("status failed " + e); }
    await wait(4000);
    tap("Escape"); await wait(5000);
    // exit from the player's menu
    const exitBtn = [...fw.document.querySelectorAll("button")].find((b) => /Exit game/.test(b.textContent));
    probe("exit button " + !!exitBtn);
    exitBtn?.click();
    await wait(5000);
    probe("after exit: iframe " + !!document.querySelector("iframe") + " html.class=" + document.documentElement.className);
    try { await window.rcadeDesktop.engine.status(); probe("engine still running!"); } catch (e) { probe("engine stopped: " + e); }
  })().catch((e) => probe("script error " + e));
})();
