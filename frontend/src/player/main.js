import { installPadFix } from "../lib/padfix.js";
installPadFix();
import "../app.css";
import "./player.css";
import { mount } from "svelte";
import Player from "./Player.svelte";
import Guest from "./Guest.svelte";

const q = new URLSearchParams(location.search);
// the desktop app's Guide menu over a game in an emulator program of its own (DesktopMenu.svelte)
if (q.get("menu") === "desktop") {
  import("./DesktopMenu.svelte").then((m) => mount(m.default, { target: document.getElementById("player-app") }));
} else {
  // guests watch a video stream, unless the game uses input-sync netplay (then everyone runs it)
  // (LAN Play: everyone runs their own copy too)
  mount(q.get("role") === "guest" && q.get("sync") !== "1" && q.get("lan") !== "1" ? Guest : Player, { target: document.getElementById("player-app") });
}
