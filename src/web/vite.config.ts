import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // The API serves the result; see app/core/web.py.
  build: { outDir: process.env.WEB_OUT_DIR ?? "../app/web", emptyOutDir: true },
  server: {
    port: 3000,
    proxy: { "/api": process.env.AINO_API ?? "http://127.0.0.1:8900" },
  },
});
