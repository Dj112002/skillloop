import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The FastAPI backend serves the production build from backend/web.
export default defineConfig({
  plugins: [react()],
  worker: { format: "es" },
  build: { outDir: "../backend/web", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
