import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "/static/",
  build: {
    outDir: path.resolve(__dirname, "../src/spider/static"),
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        manualChunks: {
          codemirror: [
            "@codemirror/view",
            "@codemirror/state",
            "@codemirror/language",
            "@codemirror/commands",
            "@codemirror/search",
            "@codemirror/lang-json",
            "@codemirror/lang-python",
            "@codemirror/lang-javascript",
            "@codemirror/lang-html",
            "@codemirror/lang-xml",
            "@codemirror/theme-one-dark",
          ],
          vendor: ["react", "react-dom", "lucide-react", "@tanstack/react-virtual"],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:9999",
    },
  },
});
