import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En développement (npm run dev), les appels /api sont envoyés au serveur Python (serveur_site.py).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8777" } },
});
