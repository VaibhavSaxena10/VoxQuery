import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: Vite serves the screen and forwards /api to the FastAPI server (python -m app).
// Prod: `npm run build` writes dist/, which FastAPI serves itself on 127.0.0.1:8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        // FastAPI only accepts localhost Host/Origin headers; keep them pointing at itself.
        changeOrigin: true,
        headers: { origin: "http://127.0.0.1:8000" },
      },
    },
  },
});
