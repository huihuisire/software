import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

export default defineConfig({
  root: "apps",
  plugins: [react()],
  build: {
    outDir: "../dist",
    emptyOutDir: true,
    rollupOptions: {
      input: {
        web: resolve("apps/index.html"),
        ops: resolve("apps/ops/index.html"),
      },
    },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8321" } },
});
