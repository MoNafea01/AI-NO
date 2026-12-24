import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // The API serves the result; see app/core/web.py.
  build: {
    outDir: process.env.WEB_OUT_DIR ?? "../app/web",
    emptyOutDir: true,
    // The first browsers with light-dark(). For older ones the build would fix each token to the page's
    // light or dark, and a part with its own colour could not switch (see "Parts" in themes.css).
    cssTarget: ["chrome123", "edge123", "firefox120", "safari17.5"],
  },
  server: {
    port: 3000,
    proxy: { "/api": process.env.AINO_API ?? "http://127.0.0.1:8900" },
  },
});
