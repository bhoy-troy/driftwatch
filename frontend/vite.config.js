import tailwindcss from "@tailwindcss/vite";
import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  base: "/driftwatch/",
  server: {
    port: 5173,
  },
  build: {
    outDir: "../docs",
    emptyOutDir: true,
  },
});
