import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'

const productName = /PRODUCT_NAME\s*=\s*'([^']+)'/.exec(readFileSync(new URL('./src/brand.ts', import.meta.url), 'utf8'))![1]

export default defineConfig(({ mode }) => {
  const envDir = fileURLToPath(new URL('../', import.meta.url))
  const env = loadEnv(mode, envDir, 'VITE_')
  const port = Number(env.VITE_PORT ?? 5173)
  return {
    envDir,
    plugins: [react(), tailwindcss(), {
      name: 'product-name',
      transformIndexHtml: (html: string) => html.replaceAll('%PRODUCT_NAME%', productName),
    }],
    server: { port, strictPort: true },
    build: {
      sourcemap: true,
      rollupOptions: {
        output: {
          // Long-lived vendor chunks cache across deploys; the HUD shell stays small.
          // The tiny preload helper gets its own chunk, or Rollup parks it inside 'deck' and every page preloads the map.
          manualChunks: (id) => id.includes('vite/preload-helper') ? 'preload'
            : id.includes('node_modules/maplibre-gl') ? 'maplibre'
            : id.includes('node_modules/@deck.gl') || id.includes('node_modules/@luma.gl')
              || id.includes('node_modules/@math.gl') || id.includes('node_modules/@loaders.gl') ? 'deck'
              : id.includes('node_modules/react') ? 'react' : undefined,
        },
      },
    },
  }
})
