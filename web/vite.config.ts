import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The dev server stays on 5173: it is the only origin the live API allows (CORS).
export default defineConfig({
  // The two Playwright servers run from this folder at once; a cache folder per API mode keeps
  // Vite's one-dev-server-per-project lock from refusing the second.
  // MODISA_VITE_CACHE names another folder for a third server in the same mode.
  cacheDir: `node_modules/.vite-${process.env.MODISA_VITE_CACHE ?? process.env.VITE_MODISA_API ?? "demo"}`,
  plugins: [react(), tailwindcss()],
  server: { port: 5173, strictPort: true },
  preview: { port: 4173, strictPort: true },
  test: {
    environment: "jsdom",
    include: ["tests/unit/**/*.test.{ts,tsx}"],
    setupFiles: ["tests/unit/setup.ts"],
    restoreMocks: true,
  },
});
