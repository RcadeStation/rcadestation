(function(){
  if (window.__rt) return; window.__rt = 1;
  const probe = (m) => navigator.sendBeacon("/api/status?probe=" + encodeURIComponent("SH " + m));
  if (!location.pathname.startsWith("/player/")) {
    fetch("/api/auth/login", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({username:"enginetest_tmp", password:"EngTest-4417x"})})
      .then(() => { location.href = "/player/12258?fresh=1"; });
    return;
  }
  const list = ["crt-easymode.glslp", "crt-hyllian.glslp", "crt-geom.glslp", "sabr", "2xScaleHQ.glslp", "4xScaleHQ.glslp", "bicubic", "mix-frames", "gameboy.glslp", "gameboy-lcd.glslp", "disabled"];
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  (async () => {
    await wait(9000);
    const key = (k, d) => window.dispatchEvent(new KeyboardEvent(d ? "keydown" : "keyup", {key: k, bubbles: true}));
    key("Enter", true); await wait(150); key("Enter", false);
    await wait(2000);
    for (const id of list) {
      window.__rcadeNative.enableShader(id);
      await wait(1500);
      const st = await window.rcadeDesktop.engine.status();
      probe(`${Math.floor(Date.now() / 1000)} ${id} err=${st.error || "-"}`);
      await wait(3500);
    }
  })().catch((e) => probe("script error " + e));
})();
