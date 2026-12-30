import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Vercel sets it while it builds. Visits are counted only there: what users install or host has no trace of it.
  define: { "import.meta.env.ON_VERCEL": JSON.stringify(process.env.VERCEL === "1") },
  // The API serves the result; see app/core/web.py.
  build: {
    outDir: process.env.WEB_OUT_DIR ?? "../app/web",
    emptyOutDir: true,
    // The first browsers with light-dark(). For older ones the build would fix each token to the page's
    // light or dark, and a part with its own colour could not switch (see "Parts" in themes.css).
    cssTarget: ["chrome123", "edge123", "firefox120", "safari17.5"],
  },
  // Tests read the themes' tokens; other styles are left out of them.
  test: { css: { include: /themes\.css/ } },
  server: {
    port: 3000,
    proxy: { "/api": process.env.AINO_API ?? "http://127.0.0.1:8900" },
  },
});
