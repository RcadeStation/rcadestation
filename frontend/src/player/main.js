import { installPadFix } from "../lib/padfix.js";
installPadFix();
import "../app.css";
import "./player.css";
import { mount } from "svelte";
import Player from "./Player.svelte";
import Guest from "./Guest.svelte";

const q = new URLSearchParams(location.search);
// guests watch a video stream, unless the game uses input-sync netplay (then everyone runs it)
mount(q.get("role") === "guest" && q.get("sync") !== "1" ? Guest : Player, { target: document.getElementById("player-app") });
