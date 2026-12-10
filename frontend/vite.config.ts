import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const envDir = fileURLToPath(new URL('../', import.meta.url))
  const env = loadEnv(mode, envDir, 'VITE_')
  const port = Number(env.VITE_PORT ?? 5173)
  return {
    envDir,
    plugins: [react(), tailwindcss()],
    server: { port, strictPort: true },
  }
})
