// Which browser a save came from: a random id kept in this browser, and a
// readable label ("Chrome on Android") for the save history.

function label() {
  const ua = navigator.userAgent;
  // the desktop app's web view (WebKitGTK on Linux, WebView2 on Windows) would read as Safari or Edge
  let app = false;
  try { app = !!(window.rcadeDesktop || window.parent?.rcadeDesktop); } catch { /* (another site's frame) */ }
  const browser = app ? "RcadeStation app" : /Edg\//.test(ua) ? "Edge" : /OPR\//.test(ua) ? "Opera" : /SamsungBrowser/.test(ua) ? "Samsung Internet"
    : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "iPad"
    : /Android/.test(ua) ? (/Mobile/.test(ua) ? "Android phone" : "Android") : /CrOS/.test(ua) ? "Chromebook"
    : /Windows/.test(ua) ? "Windows" : /Macintosh/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

export function deviceId() {
  try {
    let id = localStorage.getItem("rcade.device");
    if (!id) {
      id = crypto.randomUUID?.() || Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem("rcade.device", id);
    }
    return id;
  } catch {
    return "";
  }
}

export function deviceHeaders() {
  return { "X-Device-Id": deviceId(), "X-Device-Name": encodeURIComponent(label()) };
}
