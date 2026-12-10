/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// the API runs on :8000; proxying keeps the browser same-origin (no CORS config needed)
export default defineConfig({
  test: { environment: "jsdom" },
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000", "/health": "http://127.0.0.1:8000" } },
});
