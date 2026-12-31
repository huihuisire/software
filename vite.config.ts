import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

function liveAssets(): Plugin {
  return {
    name: "live-service-catalog",
    enforce: "pre",
    load(id) {
      if (id !== resolve("packages/contracts/catalog.json")) return;
      const catalog = JSON.parse(readFileSync(id, "utf8")).filter(
        (s: { id: string }) => s.id !== "pilot",
      );
      for (const service of catalog) {
        delete service.price;
        if (service.id === "manual") {
          service.fields = service.fields.filter(
            (f: { key: string }) => f.key !== "source",
          );
          service.materials[2] = "每项操作的脱敏截图";
          service.checks[2] = "能够提供每项操作的脱敏截图";
        }
        if (service.id === "app") {
          service.limitation =
            "按所购渠道整理材料，提交和审核请使用对应市场的官方入口。";
        }
      }
      return JSON.stringify(catalog);
    },
    generateBundle() {
      for (const fileName of [
        "brand.svg",
        "examples/contract.txt",
        "examples/facts.json",
      ]) {
        this.emitFile({
          type: "asset",
          fileName,
          source: readFileSync(resolve("apps/public/" + fileName)),
        });
      }
    },
  };
}

export default defineConfig(({ mode }) => {
  const live = mode === "live";
  const root = live ? "apps/live" : "apps";
  return {
    root,
    base: live ? "/yezhou/" : "/",
    publicDir: live ? false : "public",
    plugins: [react(), live && liveAssets()],
    build: {
      outDir: resolve(live ? "dist-live" : "dist"),
      emptyOutDir: true,
      rollupOptions: {
        input: {
          web: resolve(root, "index.html"),
          ops: resolve(root, "ops/index.html"),
        },
      },
    },
    server: { proxy: { "/api": "http://127.0.0.1:8321" } },
  };
});
