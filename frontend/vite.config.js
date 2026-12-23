import { defineConfig } from "vite"
import vue from "@vitejs/plugin-vue"
import { fileURLToPath } from "node:url"

const artwork = ["light", "dark"].map(theme =>
  fileURLToPath(new URL("../docs/development/ui-v1/u01-" + theme + ".png", import.meta.url)))
export default defineConfig({
  plugins: [vue()],
  server: {
    host: "127.0.0.1", strictPort: true,
    fs: { allow: [process.cwd(), ...artwork] },
    proxy: { "/api": "http://127.0.0.1:" + (process.env.API_PORT || "8010") },
  },
})
