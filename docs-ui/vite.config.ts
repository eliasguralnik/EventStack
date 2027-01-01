import fs from "node:fs";
import path from "node:path";
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import tailwindcss from "@tailwindcss/vite";
import { viteSingleFile } from "vite-plugin-singlefile";

function copyToPythonPackage() {
  return {
    name: "copy-docs-ui-to-eventstack",
    closeBundle() {
      const src = path.resolve(__dirname, "dist/index.html");
      const dest = path.resolve(__dirname, "../src/eventstack/docs_ui.html");
      if (fs.existsSync(src)) {
        fs.copyFileSync(src, dest);
      }
    },
  };
}

export default defineConfig({
  plugins: [svelte(), tailwindcss(), viteSingleFile(), copyToPythonPackage()],
  server: {
    port: 5173,
    proxy: {
      "/schema": "http://127.0.0.1:8000",
      "/rpc": "http://127.0.0.1:8000",
      "/ready": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/events": "http://127.0.0.1:8000",
      "/studio": "http://127.0.0.1:8000",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
