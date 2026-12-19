// Thin fetch wrapper. Throws Error(message) with the server's `detail` on failure.
export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// The device benchmark (player/bench.js) only looks: what it would change is
// dropped before it leaves the page.
let readOnly = false;
export function setReadOnly() { readOnly = true; }

async function req(method, url, body, opts = {}) {
  if (readOnly && method !== "GET") throw new ApiError(0, "Nothing is saved during a device benchmark.");
  const init = { method, credentials: "same-origin", headers: {} };
  if (body instanceof Blob || body instanceof ArrayBuffer || body instanceof Uint8Array || body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  Object.assign(init.headers, opts.headers || {});
  let r;
  try {
    r = await fetch(url, init);
  } catch {
    throw new ApiError(0, "Couldn't reach the server. Check your connection and try again.");
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d) => d.msg).join(", ") : msg;
    } catch {}
    if (r.status === 401 && !opts.quiet401) window.dispatchEvent(new CustomEvent("rcade:unauthorized"));
    if ([502, 503, 504, 520, 521, 522, 523, 524, 530].includes(r.status)) {
      msg = "Couldn't reach the server. It may be restarting; try again in a moment.";
    }
    throw new ApiError(r.status, msg || `Something went wrong (error ${r.status}). Please try again.`);
  }
  if (opts.raw) return r;
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}

export const api = {
  get: (u, o) => req("GET", u, undefined, o),
  post: (u, b, o) => req("POST", u, b, o),
  put: (u, b, o) => req("PUT", u, b, o),
  patch: (u, b, o) => req("PATCH", u, b, o),
  del: (u, o) => req("DELETE", u, undefined, o),
};

export function media(path) {
  return path ? `/media/${path}` : null;
}

export function fmtTime(sec) {
  sec = sec || 0;
  if (sec < 60) return sec ? `${sec}s` : "0m";
  const m = Math.floor(sec / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function fmtAgo(ts) {
  if (!ts) return "never";
  const d = Date.now() / 1000 - ts;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`;
  if (d < 86400 * 30) return `${Math.floor(d / 86400)}d ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

export function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`;
}
