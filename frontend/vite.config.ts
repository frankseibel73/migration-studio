/// <reference types="vitest" />
import { findCdnReferences } from "./src/lib/cdnGuard";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// @monaco-editor/loader ships a default CDN URL (dead code once loader.config({ monaco }) is set in
// SqlEditor). Neutralise it so the built app provably contains no external asset reference.
const stripMonacoCdn: Plugin = {
  name: "strip-monaco-cdn",
  enforce: "pre",
  apply: "build",
  transform(code, id) {
    if (!id.includes("@monaco-editor/loader")) return null;
    const out = code.replace(/https:\/\/cdn\.jsdelivr\.net\/npm\/monaco-editor@[\w.-]+\/min\/vs/g, "/monaco-editor-local/vs");
    return out;
  },
  // Enforces the no-CDN ruling for every dependency: fail the build if any emitted file names a CDN.
  generateBundle(_opts, bundle) {
    const files: Record<string, string> = {};
    for (const [name, item] of Object.entries(bundle)) {
      if (item.type === "chunk") files[name] = item.code;
      else if (typeof item.source === "string") files[name] = item.source;
    }
    const bad = findCdnReferences(files);
    if (bad.length) throw new Error(`CDN reference found in build output: ${bad.join(", ")}`);
  },
};

export default defineConfig({
  plugins: [stripMonacoCdn, react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8080" },
  },
  build: { outDir: "dist", sourcemap: false },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
