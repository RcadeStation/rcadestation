// Update notices for admins (see backend/app/updates.py).
import { api } from "./api.js";

export const upd = $state({
  status: null,       // /api/admin/update
  installing: false,  // the "Updating…" screen is up
  phase: "",          // what the updater says it's doing
  error: "",
  manual: false,      // no updater helper: show the command instead
});

export async function loadUpdate() {
  try { upd.status = await api.get("/api/admin/update"); } catch {}
  return upd.status;
}
export async function checkNow() {
  upd.status = await api.post("/api/admin/update/check", {});
  return upd.status;
}
export async function later() {
  if (!upd.status?.latest) return;
  upd.status = await api.post("/api/admin/update/dismiss", { version: upd.status.latest.version });
}

/** Ask the updater to install, then wait for the new version to come up and reload. */
export async function installUpdate() {
  upd.error = ""; upd.manual = false;
  const from = upd.status?.current;
  try {
    await api.post("/api/admin/update/install", {});
  } catch (e) {
    if (/updater helper/i.test(e.message)) { upd.manual = true; return; }
    upd.error = e.message; return;
  }
  upd.installing = true;
  upd.phase = "Downloading the new version…";
  const started = Date.now();
  // the server goes away while it restarts; poll until it answers with a new version
  while (Date.now() - started < 15 * 60 * 1000) {
    await new Promise((r) => setTimeout(r, 3000));
    try {
      const st = await api.get("/api/admin/update", { quiet401: true });
      if (st.current !== from) { location.reload(); return; }
      const u = st.updater;
      if (u?.message) upd.phase = u.message;
      if (u?.phase === "failed") { upd.installing = false; upd.error = u.message; return; }
      if (u?.phase === "idle" && /up to date/i.test(u.message || "")) { upd.installing = false; upd.error = "You already have the newest image."; return; }
    } catch {
      upd.phase = "Restarting RcadeStation…";
    }
  }
  upd.installing = false;
  upd.error = "The update is taking unusually long. Check the server, then reload this page.";
}

/** Release notes (GitHub markdown) as simple, safe HTML: headings, bullets, bold, code. */
export function notesHtml(md = "") {
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*\s][^*]*?)\*(?!\*)/g, "$1<i>$2</i>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const out = []; let list = false, code = false;
  for (const line of md.split(/\r?\n/)) {
    if (line.trim().startsWith("```")) { code = !code; continue; }
    if (code) { out.push(`<pre>${esc(line)}</pre>`); continue; }
    const li = line.match(/^\s*[-*]\s+(.*)/);
    if (li) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(li[1])}</li>`); continue; }
    if (list) { out.push("</ul>"); list = false; }
    const h = line.match(/^#{1,6}\s+(.*)/);
    if (h) out.push(`<h4>${inline(h[1])}</h4>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("");
}
