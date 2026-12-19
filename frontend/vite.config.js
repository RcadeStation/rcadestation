import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import legacy from "@vitejs/plugin-legacy";
import { resolve } from "node:path";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";

// Sound Test's player files load from /soundtest/v/<hash>/…: a new build means new URLs, so a
// browser can never pair an old cached st-core.js with a new st.wasm (backend: soundtest_file).
function soundTestVersion() {
  const dir = resolve(__dirname, "public/soundtest"), h = createHash("sha256");
  for (const f of readdirSync(dir).filter((f) => /\.(js|wasm)$/.test(f)).sort()) h.update(f).update(readFileSync(resolve(dir, f)));
  return h.digest("hex").slice(0, 12);
}
import { compatCss } from "./legacy/compat-css.js";

// Chrome/Samsung Internet engines older than 88 drop any rule with :where() (which
// Svelte uses for scoping) and lack color-mix(), min(), aspect-ratio and more.
// Emit a twin "<name>.compat.css" per stylesheet with fallbacks
// (legacy/compat-css.js); index.html swaps to the twins and loads /compat.js
// only where :where() fails, so modern browsers get exactly the original CSS.
function whereCompat() {
  return {
    name: "rcade-where-compat",
    apply: "build",
    generateBundle(_, bundle) {
      for (const f of Object.values(bundle)) {
        if (f.type !== "asset" || !f.fileName.endsWith(".css")) continue;
        const src = String(f.source);
        this.emitFile({
          type: "asset",
          fileName: f.fileName.replace(/\.css$/, ".compat.css"),
          source: compatCss(src),
        });
      }
    },
  };
}

const backend = process.env.RCADE_BACKEND || "http://localhost:8080";

export default defineConfig({
  define: { __ST_VER__: JSON.stringify(soundTestVersion()) },
  plugins: [
    svelte(),
    whereCompat(),
    // Older tablets/TV boxes (e.g. Galaxy Tab S4, Chrome < 98) showed a blank
    // page: newer syntax (||=, private fields) and APIs (structuredClone, .at)
    // killed the bundle. Lower the one modern bundle and add only the polyfills
    // the code actually uses; no separate SystemJS legacy bundle.
    legacy({
      modernTargets: ["chrome>=70", "edge>=79", "firefox>=70", "safari>=13", "samsung>=10"],
      modernPolyfills: true,
      renderLegacyChunks: false,
    }),
  ],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    cssTarget: ["chrome70", "safari13", "firefox70"],
    rollupOptions: {
      input: { main: resolve(__dirname, "index.html"), player: resolve(__dirname, "player.html") },
    },
  },
  server: {
    headers: { "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp" },
    proxy: { "/api": backend, "/media": backend, "/ejs": backend },
  },
});
