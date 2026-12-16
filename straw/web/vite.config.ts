import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built assets are served by the FastAPI backend from straw/web/dist.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "assets",
  },
  server: {
    // During `npm run dev`, proxy the API to the local backend.
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
