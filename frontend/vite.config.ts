import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  // API_TARGET from the shell or a frontend .env file; defaults to the local backend.
  const env = loadEnv(mode, ".", "");
  return {
    plugins: [react()],
    server: {
      port: 5173,
      // Forward /api to the FastAPI backend during development.
      proxy: { "/api": env.API_TARGET || "http://localhost:8000" },
    },
  };
});
