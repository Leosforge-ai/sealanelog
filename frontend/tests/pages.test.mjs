import assert from 'node:assert/strict'
import { access, mkdir, readdir, readFile, writeFile } from 'node:fs/promises'
import { test } from 'node:test'
import { build, transform } from 'esbuild'
import worker from '../dist/_worker.js'

async function load(path) {
  const { code } = await transform(await readFile(new URL(path, import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' })
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
}
const { pageForPath, dockIsCollapsed } = await load('../src/utils/routes.ts')
const { recognitionOffered } = await load('../src/utils/tabActivity.ts')

// The real operator details are not in git; the pages are rendered with these fixture values.
const operatorEnv = {
  VITE_OPERATOR_NAME: 'Erika Mustermann', VITE_OPERATOR_CARE_OF: 'c/o Beispiel Büro 123',
  VITE_OPERATOR_STREET: 'Musterstraße 1', VITE_OPERATOR_CITY: '12345 Musterstadt',
}

// Server-render the page modules (React bundled in) to check what a reader would see.
const bundle = await build({
  stdin: {
    contents: `export { renderToStaticMarkup } from 'react-dom/server'
      export { createElement } from 'react'
      export { default as About, sources } from './src/pages/About'
      export { default as Impressum } from './src/pages/Impressum'
      export { default as Contact } from './src/pages/Contact'
      export { default as Datenschutz, thirdPartyHosts, storageKeys } from './src/pages/Datenschutz'
      export { PRODUCT_NAME } from './src/brand'`,
    resolveDir: new URL('..', import.meta.url).pathname,
    loader: 'tsx',
  },
  bundle: true, write: false, format: 'esm', platform: 'node', jsx: 'automatic',
  define: { 'import.meta.env': JSON.stringify(operatorEnv) },
  external: ['react', 'react-dom', 'react/jsx-runtime'],
})
// Written under node_modules so the bundle resolves react from this package.
const cache = new URL('../node_modules/.cache/', import.meta.url)
await mkdir(cache, { recursive: true })
await writeFile(new URL('pages-test.mjs', cache), bundle.outputFiles[0].text)
const pages = await import(new URL('pages-test.mjs', cache))
const html = (Page) => pages.renderToStaticMarkup(pages.createElement(Page))

test('static pages resolve from their pathnames', () => {
  assert.equal(pageForPath('/about'), 'about')
  assert.equal(pageForPath('/impressum'), 'impressum')
  assert.equal(pageForPath('/datenschutz'), 'datenschutz')
  assert.equal(pageForPath('/contact'), 'contact')
  assert.equal(pageForPath('/Impressum/'), 'impressum')
  for (const path of ['/', '', '/index.html', '/api/health', '/ws/live', '/impressum/x', '/aboutus', '/__proto__', '/constructor']) {
    assert.equal(pageForPath(path), null, path)
  }
})

test('the layer dock folds only while a drawer is open on a compact screen, unless the user chose', () => {
  assert.equal(dockIsCollapsed(null, true, true), true)
  assert.equal(dockIsCollapsed(null, true, false), false)
  assert.equal(dockIsCollapsed(null, false, true), false)
  assert.equal(dockIsCollapsed(false, true, true), false)
  assert.equal(dockIsCollapsed(true, false, false), true)
})

test('direct loads of the legal pages stay off the worker and fall back to the SPA shell', async () => {
  const routes = JSON.parse(await readFile(new URL('../dist/_routes.json', import.meta.url), 'utf8'))
  const matches = (path) => routes.include.some((rule) => path.startsWith(rule.replace(/\*$/, ''))) 
    && !routes.exclude.some((rule) => path.startsWith(rule.replace(/\*$/, '')))
  for (const path of ['/about', '/impressum', '/datenschutz', '/contact', '/impressum/', '/']) assert.equal(matches(path), false, path)
  assert.equal(matches('/api/vessels'), true)
  assert.equal(matches('/ws/live'), true)
  assert.match(await readFile(new URL('../dist/_redirects', import.meta.url), 'utf8'), /^\/\*\s+\/index\.html\s+200/m)
  await access(new URL('../dist/index.html', import.meta.url))

  // If a request does reach the worker, an HTML navigation to these paths gets the shell, not a 403 or 404.
  const shell = new Response('<!doctype html>', { headers: { 'content-type': 'text/html' } })
  const env = { ASSETS: { fetch: (request) => new URL(request.url).pathname === '/index.html' ? shell : new Response('', { status: 404 }) } }
  for (const path of ['/about', '/impressum', '/datenschutz', '/contact']) {
    const response = await worker.fetch(new Request('https://map.example' + path, { headers: { accept: 'text/html' } }), env)
    assert.equal(response, shell, path)
  }
})

test('the entry page does not preload the map libraries, so the legal pages stay light', async () => {
  const index = await readFile(new URL('../dist/index.html', import.meta.url), 'utf8')
  assert.doesNotMatch(index, /(deck|maplibre)-[\w-]+\.(js|css)/)
})

const text = (markup) => markup.replace(/<[^>]+>/g, ' ').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, ' ')

test('the Impressum shows the operator details and no placeholders', () => {
  const page = html(pages.Impressum)
  for (const part of ['Erika Mustermann', 'c/o Beispiel Büro 123', 'Musterstraße 1', '12345 Musterstadt', 'contact@leosforge.xyz']) {
    assert.ok(page.includes(part), part)
  }
  assert.match(page, /mailto:contact@leosforge\.xyz/)
  assert.match(page, /§ 5 DDG/)
  assert.match(page, /href="\/contact"/)
  assert.doesNotMatch(page, /\[[A-Z][A-Z ]*(optional)?\]/)
  assert.doesNotMatch(page, /Template, not yet publishable|placeholder|Telefon/i)
  // About is informational, so there is no editorial-responsibility block.
  assert.doesNotMatch(page, /§ 18/)
  assert.ok(page.includes(pages.PRODUCT_NAME))
})

test('the privacy notice names the controller, the Cloudflare cookies and services, and removal and authority details', () => {
  const page = html(pages.Datenschutz)
  assert.doesNotMatch(page, /\[[A-Z][A-Z ]*(optional)?\]|Template, not yet publishable|placeholder/i)
  for (const part of ['Erika Mustermann', 'contact@leosforge.xyz', 'cf_clearance', 'cloudflareinsights',
    'a.nel.cloudflare.com', 'Network Error Logging', 'Data Privacy Framework', 'OpenFreeMap', 'GEBCO', 'OpenSeaMap', 'EOX',
    'Art. 6 Abs. 1 lit. f DSGVO', '§ 25 Abs. 2 Nr. 2 TDDDG', 'REMOVE MMSI', 'Alt-Moabit 59-61', '10555 Berlin',
    'Art. 77', 'Stand: 15. Dezember 2026', 'Class B', '30 Tage', 'nicht angeboten', 'Kontaktformular', 'challenges.cloudflare.com']) assert.ok(page.includes(part), part)
  for (const part of ['30 days', 'not offered', 'Class B', 'REMOVE MMSI', 'Art. 77 GDPR', 'Contact form', 'Turnstile']) assert.ok(page.includes(part), part)
  assert.match(page, /href="\/about#sources"/)
  // The old claims that no longer match reality must be gone.
  assert.doesNotMatch(text(page), /__cf_bm|POST an|Without access protection it does not exist\. Recognize/)
})

test('the photo-recognition button is hidden in production builds unless the flag is set', async () => {
  assert.equal(recognitionOffered({ DEV: false }), false)
  assert.equal(recognitionOffered({ DEV: false, VITE_RECOGNITION_OFFERED: 'false' }), false)
  assert.equal(recognitionOffered({ DEV: false, VITE_RECOGNITION_OFFERED: '' }), false)
  assert.equal(recognitionOffered({ DEV: false, VITE_RECOGNITION_OFFERED: 'true' }), true)
  assert.equal(recognitionOffered({ DEV: true }), true)
  const app = await readFile(new URL('../src/App.tsx', import.meta.url), 'utf8')
  assert.match(app, /RECOGNITION_OFFERED \? \(\) => setRecognitionOpen\(true\) : undefined/)
  assert.match(app, /RECOGNITION_OFFERED && recognitionOpen/)
})

test('no user-facing text mentions the downstream carbon agents', async () => {
  const pattern = /carbon[\s_-]*agents?/i
  for (const Page of [pages.About, pages.Impressum, pages.Datenschutz, pages.Contact]) assert.doesNotMatch(html(Page), pattern)
  const walk = async (dir) => {
    const found = []
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const path = new URL(entry.name + (entry.isDirectory() ? '/' : ''), dir)
      if (entry.isDirectory()) found.push(...await walk(path))
      else if (!/_worker\.js$|\.(png|ico|svg)$/.test(entry.name)) found.push(path)
    }
    return found
  }
  for (const root of ['../src/', '../public/']) {
    for (const file of await walk(new URL(root, import.meta.url))) assert.doesNotMatch(await readFile(file, 'utf8'), pattern, file.pathname)
  }
  assert.doesNotMatch(await readFile(new URL('../index.html', import.meta.url), 'utf8'), pattern)
})

test('the privacy notice lists every external host and storage key the code uses', async () => {
  const page = html(pages.Datenschutz)
  const basemaps = await readFile(new URL('../src/utils/basemaps.ts', import.meta.url), 'utf8')
  const hosts = new Set([...basemaps.matchAll(/https:\/\/([a-z0-9.-]+)\//g)].map((m) => m[1])
    .filter((host) => !['www.openseamap.org', 'openfreemap.org', 'www.gebco.net', 's2maps.eu'].includes(host)))
  assert.ok(hosts.size >= 4)
  for (const host of hosts) assert.ok(page.includes(host), `privacy notice misses ${host}`)
  for (const host of pages.thirdPartyHosts.map((entry) => entry.host)) assert.ok(hosts.has(host), `${host} is not used in the code`)
  for (const { key } of pages.storageKeys) assert.ok(page.includes(key), key)
  const storage = (await readFile(new URL('../src/utils/colourMode.ts', import.meta.url), 'utf8')) + basemaps
  const used = new Set([...storage.matchAll(/'(sln_[a-z_]+)'/g)].map((m) => m[1]))
  assert.deepEqual([...used].sort(), pages.storageKeys.map((entry) => entry.key).sort())
  for (const topic of ['cloudflareinsights', 'Cloudflare Tunnel', '/api/recognize', '403']) {
    assert.ok(page.includes(topic), topic)
  }
  assert.ok(page.includes('Art. 6 Abs. 1 lit. f DSGVO') && page.includes('Art. 6(1)(f) GDPR'))
})

test('About credits every licensed source the map uses', () => {
  const page = html(pages.About)
  for (const name of ['Fintraffic', 'BarentsWatch', 'Open Waters', 'NGA World Port Index', 'UN/LOCODE', 'THETIS-MRV',
    'OpenFreeMap', 'GEBCO', 'OpenSeaMap', 'EOX']) assert.ok(page.includes(name), name)
  assert.match(page, /CC BY 4\.0/)
  assert.match(page, /CC BY-NC-SA 4\.0/)
  assert.match(page, /Not for navigation/)
  assert.match(page, /AIS_PHYSICS/)
  assert.match(page, /MRV_CALIBRATED/)
})

test('the contact page offers the email fallback and the privacy link without the bot script', () => {
  const page = html(pages.Contact)
  assert.match(page, /mailto:contact@leosforge\.xyz/)
  assert.match(page, /not available right now/)
  assert.doesNotMatch(page, /challenges\.cloudflare\.com/)
})

test('every page header offers a visible Docs link to the About page', () => {
  for (const Page of [pages.About, pages.Impressum, pages.Datenschutz, pages.Contact]) {
    assert.match(html(Page), /<a href="\/about"[^>]*>\s*Docs\s*<\/a>/)
  }
})
