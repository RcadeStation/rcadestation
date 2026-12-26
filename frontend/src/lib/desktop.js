// The RcadeStation desktop app (Windows, Linux): plays games natively on the PC.
//
// Inside the app this site runs in the app's own window, and the app puts its
// bridge at window.rcadeDesktop:
//   { version, platform, systems: ["ps2", ...],   // desktop-only systems it can run
//     native: true,                                // also runs the browser systems natively (RetroArch)
//     play({ gameId, server, slot, fresh }) -> Promise }
// In any other browser, a game of a desktop-only system opens the app through
// an rcadestation:// link (once the app is installed), or offers the download.

export const DOWNLOAD_URL = "/desktop";

/** Whether the app is offered for download. Off until a solid, stable desktop app
 *  is ready: the desktop-only systems stay listed as "coming soon", and nothing
 *  links to a download. (Inside the app itself, everything works as before.) */
export const DESKTOP_AVAILABLE = true;    // the download page: the right file for this PC, and how to install it

/** windows | linux | mac | chromeos | android | ios | unknown */
export function detectOS() {
  if (typeof navigator === "undefined") return "unknown";
  const ua = navigator.userAgent || "";
  const p = (navigator.userAgentData?.platform || navigator.platform || "").toLowerCase();
  if (/android/i.test(ua)) return "android";
  if (/iphone|ipad|ipod/i.test(ua) || (p === "macintel" && navigator.maxTouchPoints > 1)) return "ios";
  if (/cros/i.test(ua) || p === "chrome os") return "chromeos";
  if (p.startsWith("win") || /windows/i.test(ua)) return "windows";
  if (p.includes("mac") || /mac os/i.test(ua)) return "mac";
  if (p.includes("linux") || /linux|x11/i.test(ua)) return "linux";
  return "unknown";
}

/** Which Linux package to put first: a browser sometimes names the distro (Firefox on Ubuntu, Fedora). */
export function linuxKind() {
  const ua = (typeof navigator !== "undefined" && navigator.userAgent) || "";
  if (/ubuntu|debian|mint|pop!?_os|elementary|zorin/i.test(ua)) return "deb";
  if (/fedora|opensuse|suse|red hat|centos|nobara/i.test(ua)) return "rpm";
  return "appimage";
}

export function bridge() {
  return (typeof window !== "undefined" && window.rcadeDesktop) || null;
}

export const inApp = () => !!bridge();

/** Whether a system's games can start here: browser systems always, desktop-only ones in the app.
 *  (Not the app's own system list: an app built before a system was added, such as
 *  Switch in alpha.19, plays it all the same, and says so itself if it can't.) */
export function canPlayHere(system) {
  return !system?.desktop || inApp();
}

/** The one-line explanation shown on desktop-only systems (sidebar, library, game sheet). */
export function desktopPitch(system) {
  const emu = system?.desktop ? ` (with ${system.desktop})` : "";
  if (!DESKTOP_AVAILABLE) return `${system?.name || "This system"} will need the RcadeStation desktop app for Windows or Linux, which runs it natively on your PC${emu}. The app is coming soon.`;
  return `${system?.name || "This system"} needs the RcadeStation desktop app for Windows or Linux, which runs it natively on your PC${emu}. The app also plays every other system at full native speed.`;
}

/** Hand a game to the app: in the app through its bridge, elsewhere through an rcadestation:// link. */
export async function playNative(gameId, { slot = null, fresh = false, lobby = null, lan = null, ice = [] } = {}) {
  const b = bridge();
  if (b) return b.play({ gameId, server: location.origin, slot, fresh, lobby, lan, ice });
  const q = new URLSearchParams({ server: location.origin, game: String(gameId) });
  location.href = `rcadestation://play?${q}`;
}
