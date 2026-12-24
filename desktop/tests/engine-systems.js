// Plays one game of each system in the app's engine, one after another (the list in
// sessionStorage survives each page load); a probe per game: engine or not, fps, size, error.
(function(){
  if (window.__rt) return; window.__rt = 1;
  const probe = (m) => navigator.sendBeacon("/api/status?probe=" + encodeURIComponent("SYS " + m));
  const GAMES = [["nes",12258],["snes",13093],["md",14102],["sms",17548],["gg",13463],["gb",9848],["gbc",11430],["gba",11092],["pce",8803],["ngpc",14991],["wsc",1788],["a2600",956],["a7800",1327],["a5200",1235],["coleco",1857],["lynx",1546],["vb",13360],["32x",13399],["arcade",441],["pcfx",17117],["cpc",20675],["c64",5509],["amiga",6493],["psx",16904],["dc",22228],["gc",21907],["wii",22517],["ps2",16979]]; window.__sysWait = 90000;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  let i = +(sessionStorage.getItem("sys_i") || -1);
  if (i < 0) {
    fetch("/api/auth/login", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({username:"enginetest_tmp", password:"EngTest-4417x"})})
      .then(() => { sessionStorage.setItem("sys_i", "0"); location.href = "/player/" + GAMES[0][1] + "?fresh=1"; });
    return;
  }
  if (i >= GAMES.length) { probe("ALL DONE"); return; }
  const [sys, id] = GAMES[i];
  const next = () => { sessionStorage.setItem("sys_i", String(i + 1)); location.href = i + 1 < GAMES.length ? "/player/" + GAMES[i + 1][1] + "?fresh=1" : "/"; };
  (async () => {
    const t0 = Date.now();
    let st = null;
    while (Date.now() - t0 < (window.__sysWait || 45000)) {
      await wait(1000);
      if (!window.__rcadeNative) continue;
      try { st = await window.rcadeDesktop.engine.status(); } catch (e) { continue; }
      if (st.error || st.frames > 240) break;
    }
    if (st && !st.error) { const f0 = st.frames; await wait(4000); st = await window.rcadeDesktop.engine.status(); st.ran = st.frames - f0; }
    const native = !!window.__rcadeNative;
    probe(`${Math.floor(Date.now()/1000)} ${sys} ${id} native=${native} ` + (st ? `fps=${(+st.fps).toFixed(1)} 4s=${st.ran ?? "-"} ${st.width}x${st.height} err=${st.error || "-"}` : "no status"));
    await window.__rcadeNative?.exit?.().catch?.(() => {});
    await wait(1500);
    next();
  })().catch((e) => { probe(`${sys} script error ${e}`); next(); });
})();
