import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import { writeSeoPages } from './seo-build'

const appVersion = (JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')) as { version: string }).version
const productName = /PRODUCT_NAME\s*=\s*'([^']+)'/.exec(readFileSync(new URL('./src/brand.ts', import.meta.url), 'utf8'))![1]

export default defineConfig(({ mode }) => {
  const envDir = fileURLToPath(new URL('../', import.meta.url))
  const env = loadEnv(mode, envDir, 'VITE_')
  const port = Number(env.VITE_PORT ?? 5173)
  return {
    envDir,
    define: { __APP_VERSION__: JSON.stringify(appVersion) },
    plugins: [react(), tailwindcss(), {
      // The Impressum needs the operator's name and address, which are not in git: fail the build without them.
      name: 'operator-details',
      buildStart() {
        const missing = ['NAME', 'CARE_OF', 'STREET', 'CITY'].map((key) => `VITE_OPERATOR_${key}`).filter((key) => !env[key]?.trim())
        if (missing.length && env.VITE_ALLOW_PLACEHOLDER_OPERATOR !== '1') {
          throw new Error(`Missing ${missing.join(', ')}. Set them in .env.production.local (or VITE_ALLOW_PLACEHOLDER_OPERATOR=1 for CI).`)
        }
      },
    }, {
      // Web Analytics runs only after consent: the page carries the tag of public/consent.js (which adds the beacon after Accept), never the beacon itself.
      // The token is public (it is in the page source of every beacon), a build value, not a secret. Without it no tag is written: no banner, no beacon.
      name: 'consent-script',
      transformIndexHtml() {
        // The production build uses the token of the Web Analytics site sealanelog.leosforge.xyz (manual setup, created 2026-12-26) unless
        // VITE_CF_BEACON_TOKEN is set; other modes (tests, previews) have no token unless it is set.
        const token = (env.VITE_CF_BEACON_TOKEN || (mode === 'production' ? '61e3473f647046ee8fb74e7127539a0c' : '')).trim()
        if (!token) return []
        if (!/^[0-9a-f]{32}$/.test(token)) throw new Error('VITE_CF_BEACON_TOKEN looks wrong (32 hex characters)')
        return [{ tag: 'script', attrs: { src: '/consent.js', defer: true, 'data-token': token }, injectTo: 'head' as const }]
      },
    }, {
      name: 'product-name',
      transformIndexHtml: (html: string) => html.replaceAll('%PRODUCT_NAME%', productName),
    }, {
      // One HTML file per static page (own title, description, canonical, link preview, structured data), 404.html and sitemap.xml: seo-build.ts.
      name: 'seo-pages',
      apply: 'build',
      writeBundle(options) {
        writeSeoPages(options.dir ?? fileURLToPath(new URL('./dist', import.meta.url)))
      },
    }],
    server: { port, strictPort: true },
    build: {
      sourcemap: true,
      // Logo files stay real files (never data: URIs), so a strict img-src policy keeps working.
      assetsInlineLimit: 0,
      rollupOptions: {
        output: {
          // Long-lived vendor chunks cache across deploys; the HUD shell stays small.
          // The tiny preload helper gets its own chunk, or Rollup parks it inside 'deck' and every page preloads the map.
          manualChunks: (id) => id.includes('vite/preload-helper') ? 'preload'
            : id.includes('node_modules/maplibre-gl') ? 'maplibre'
            : id.includes('node_modules/@deck.gl') || id.includes('node_modules/@luma.gl')
              || id.includes('node_modules/@math.gl') || id.includes('node_modules/@loaders.gl') ? 'deck'
              : id.includes('node_modules/@observablehq') || /node_modules\/(d3-|internmap|isoformat|interval-tree)/.test(id) ? 'plot'
              : id.includes('node_modules/react') ? 'react' : undefined,
        },
      },
    },
  }
})
