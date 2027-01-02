import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
export default defineConfig(({ mode }) => {
  const proxy = {
    "/api":
      loadEnv(mode, process.cwd(), "API_").API_TARGET ||
      "http://127.0.0.1:8000",
  };
  return {
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    plugins: [react(), tailwind()],
    server: { proxy },
    preview: { proxy },
  };
});
