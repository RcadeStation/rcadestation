/* Runtime help for old browser engines (no :where(), i.e. Chrome/Samsung Internet
   older than 88). index.html loads this only there, together with the *.compat.css
   stylesheets made by legacy/compat-css.js. Plain ES5 on purpose.
   - --X-rgb twins of the theme colours, for the rgba() stand-ins of color-mix()
   - element heights for aspect-ratio
   - html.rc-nofgap where flexbox gap is missing (Chrome < 84) */
(function () {
  var root = document.documentElement;

  // flexbox gap test
  var f = document.createElement("div");
  f.style.cssText = "display:flex;flex-direction:column;row-gap:1px;position:absolute;visibility:hidden";
  f.appendChild(document.createElement("div"));
  f.appendChild(document.createElement("div"));
  (document.body || root).appendChild(f);
  if (f.scrollHeight !== 1) root.classList.add("rc-nofgap");
  f.parentNode.removeChild(f);

  var probe = document.createElement("i");
  probe.style.display = "none";
  (document.body || root).appendChild(probe);
  function rgbOf(v) {
    probe.style.color = "";
    probe.style.color = v;
    if (!probe.style.color) return null; // not a colour (e.g. a gradient)
    var m = /rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/.exec(getComputedStyle(probe).color);
    return m ? m[1] + "," + m[2] + "," + m[3] : null;
  }

  function trimQ(s) { return (s || "").trim().replace(/^["']|["']$/g, ""); }

  // the lists compat-css.js leaves in each sheet: html { --rc-mix: "..."; --rc-ar-sel: "..." }
  var mixVars = [], arSels = [], seenSheets = 0;
  function readLists() {
    var sheets = document.styleSheets;
    if (sheets.length === seenSheets) return;
    seenSheets = sheets.length;
    var mv = {}, as = {};
    for (var i = 0; i < sheets.length; i++) {
      var rules;
      try { rules = sheets[i].cssRules; } catch (e) { continue; }
      if (!rules) continue;
      for (var j = rules.length - 1; j >= 0; j--) {
        var st = rules[j].style;
        if (!st || rules[j].selectorText !== "html") continue;
        trimQ(st.getPropertyValue("--rc-mix")).split(" ").forEach(function (n) { if (n) mv[n] = 1; });
        trimQ(st.getPropertyValue("--rc-ar-sel")).split("|").forEach(function (n) { if (n) as[n] = 1; });
      }
    }
    mixVars = Object.keys(mv);
    arSels = Object.keys(as).filter(function (s) {
      try { document.querySelector(s); return true; } catch (e) { return false; }
    });
  }

  function setRgb(el, cs) {
    for (var i = 0; i < mixVars.length; i++) {
      var n = mixVars[i], v = cs.getPropertyValue("--" + n).trim();
      if (!v) continue;
      var rgb = rgbOf(v);
      if (rgb && el.style.getPropertyValue("--" + n + "-rgb") !== rgb) el.style.setProperty("--" + n + "-rgb", rgb);
    }
  }

  function update() {
    readLists();
    setRgb(root, getComputedStyle(root));
    // colours set on single elements (style="--c: …"), e.g. avatars
    var own = document.querySelectorAll("body [style*='--']");
    for (var i = 0; i < own.length; i++) {
      var el = own[i], has = false;
      for (var k = 0; k < mixVars.length; k++) if (el.style.getPropertyValue("--" + mixVars[k])) { has = true; break; }
      if (has) setRgb(el, getComputedStyle(el));
    }
    // aspect-ratio: read every width first, then write heights
    if (arSels.length) {
      var els = document.querySelectorAll(arSels.join(",")), jobs = [];
      for (var a = 0; a < els.length; a++) {
        var e = els[a], r = getComputedStyle(e).getPropertyValue("--rc-ar").trim();
        if (!r) continue;
        var p = r.split("/"), ratio = parseFloat(p[0]) / (p[1] ? parseFloat(p[1]) : 1);
        if (!(ratio > 0)) continue;
        var w = e.getBoundingClientRect().width;
        if (w > 0) jobs.push([e, Math.round(w / ratio * 10) / 10 + "px"]);
      }
      for (var b = 0; b < jobs.length; b++) if (jobs[b][0].style.height !== jobs[b][1]) jobs[b][0].style.height = jobs[b][1];
    }
  }

  var queued = false;
  function schedule() {
    if (queued) return;
    queued = true;
    setTimeout(function () { queued = false; update(); }, 60);
  }

  new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var m = ms[i];
      // ignore our own writes (heights and -rgb twins land in style attributes)
      if (m.type === "attributes" && m.attributeName === "style" && m.target !== root) {
        if (!/--(?![\w-]*-rgb)[\w-]+\s*:/.test(m.target.getAttribute("style") || "")) continue;
      }
      schedule();
      return;
    }
  }).observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["style", "class", "data-theme"] });
  window.addEventListener("resize", schedule);
  window.addEventListener("load", schedule);
  document.addEventListener("load", schedule, true); // stylesheets and images
  schedule();
})();
