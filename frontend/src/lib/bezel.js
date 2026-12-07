// Geometry of the watch page's CRT (lib/megabezel.js draws it): the TV box's
// width / height, and the game picture's place in it as fractions of the box.
import { GEOMETRY } from "./megabezel.js";
export const BEZEL = { box: GEOMETRY.box, screen: GEOMETRY.screen };
