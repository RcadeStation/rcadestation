import { installPadFix } from "./lib/padfix.js";
installPadFix();
import "./app.css";
import { mount } from "svelte";
import App from "./App.svelte";

mount(App, { target: document.getElementById("app") });

// Install as an app (PWA): the service worker only adds an offline page, see public/sw.js.
// Browsers allow it on https and localhost only; plain http on a LAN just skips it.
if ("serviceWorker" in navigator && window.isSecureContext) {
  addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
