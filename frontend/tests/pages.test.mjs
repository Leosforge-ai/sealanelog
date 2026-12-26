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
      export { PRODUCT_NAME } from './src/brand'
      export { LangProvider, LanguageSwitch, translate } from './src/i18n'
      export { de } from './src/i18n/de'`,
    resolveDir: new URL('..', import.meta.url).pathname,
    loader: 'tsx',
  },
  bundle: true, write: false, format: 'esm', platform: 'node', jsx: 'automatic', loader: { '.svg': 'dataurl' },
  define: { 'import.meta.env': JSON.stringify(operatorEnv) },
  external: ['react', 'react-dom', 'react/jsx-runtime'],
})
// Written under node_modules so the bundle resolves react from this package.
const cache = new URL('../node_modules/.cache/', import.meta.url)
await mkdir(cache, { recursive: true })
await writeFile(new URL('pages-test.mjs', cache), bundle.outputFiles[0].text)
const pages = await import(new URL('pages-test.mjs', cache))
const html = (Page, lang = 'en') => pages.renderToStaticMarkup(
  pages.createElement(pages.LangProvider, { lang }, pages.createElement(Page)))
const both = (Page) => html(Page, 'en') + html(Page, 'de')

test('static pages resolve from their pathnames', () => {
  assert.equal(pageForPath('/about'), 'about')
  assert.equal(pageForPath('/impressum'), 'impressum')
  assert.equal(pageForPath('/datenschutz'), 'datenschutz')
  assert.equal(pageForPath('/contact'), 'contact')
  assert.equal(pageForPath('/contact/sent'), 'contact-sent')
  assert.equal(pageForPath('/contact/error'), 'contact-error')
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
  for (const path of ['/about', '/impressum', '/datenschutz', '/contact', '/contact/sent', '/contact/error', '/impressum/', '/']) assert.equal(matches(path), false, path)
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
  for (const lang of ['en', 'de']) {
    const page = html(pages.Impressum, lang)
    for (const part of ['Erika Mustermann', 'c/o Beispiel Büro 123', 'Musterstraße 1', '12345 Musterstadt', 'contact@leosforge.xyz']) {
      assert.ok(page.includes(part), `${lang} ${part}`)
    }
    assert.match(page, /mailto:contact@leosforge\.xyz/)
    assert.match(page, /href="\/contact"/)
    assert.match(page, /§ 5 DDG/)
    assert.doesNotMatch(page, /§ 18/)
  }
  const page = html(pages.Impressum, 'en')
  assert.doesNotMatch(page, /\[[A-Z][A-Z ]*(optional)?\]/)
  assert.doesNotMatch(page, /Template, not yet publishable|placeholder|Telefon/i)
  // About is informational, so there is no editorial-responsibility block.
  assert.doesNotMatch(page, /§ 18/)
  assert.ok(page.includes(pages.PRODUCT_NAME))
})

test('the privacy notice names the controller, the Cloudflare cookies and services, and removal and authority details', () => {
  const page = both(pages.Datenschutz)
  assert.doesNotMatch(page, /\[[A-Z][A-Z ]*(optional)?\]|Template, not yet publishable|placeholder/i)
  for (const part of ['Erika Mustermann', 'contact@leosforge.xyz', 'cf_clearance', 'cloudflareinsights',
    'a.nel.cloudflare.com', 'Network Error Logging', 'Data Privacy Framework', 'OpenFreeMap', 'GEBCO', 'OpenSeaMap', 'EOX',
    'Art. 6 Abs. 1 lit. f DSGVO', '§ 25 Abs. 2 Nr. 2 TDDDG', 'REMOVE &lt;MMSI or IMO&gt;', 'IMO', 'Alt-Moabit 59-61', '10555 Berlin',
    'Art. 77', 'Stand: 25. Dezember 2026', 'Class B', '30 Tage', '90 Tage', 'Register der Anträge', 'mindestens fünf Schiffe', 'nicht angeboten', 'Kontaktformular', 'challenges.cloudflare.com']) assert.ok(page.includes(part), part)
  for (const part of ['30 days', '90 days', 'Register of requests', 'at least five vessels', 'not offered', 'Class B', 'REMOVE &lt;MMSI or IMO&gt;', 'the period (since when', 'Art. 77 GDPR', 'Contact form', 'Turnstile']) assert.ok(page.includes(part), part)
  assert.match(page, /href="\/about#sources"/)
  // The old claims that no longer match reality must be gone.
  assert.doesNotMatch(text(page), /__cf_bm|POST an|Without access protection it does not exist\. Recognize/)
  // Removals erase; nothing is kept as a row stripped of its identity.
  assert.doesNotMatch(text(page), /stripped of|von der Identität befreit/)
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
  for (const Page of [pages.About, pages.Impressum, pages.Datenschutz, pages.Contact]) assert.doesNotMatch(both(Page), pattern)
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
  const page = both(pages.Datenschutz)
  const basemaps = await readFile(new URL('../src/utils/basemaps.ts', import.meta.url), 'utf8')
  const hosts = new Set([...basemaps.matchAll(/https:\/\/([a-z0-9.-]+)\//g)].map((m) => m[1])
    .filter((host) => !['www.openseamap.org', 'openfreemap.org', 'www.gebco.net', 's2maps.eu'].includes(host)))
  assert.ok(hosts.size >= 4)
  for (const host of hosts) assert.ok(page.includes(host), `privacy notice misses ${host}`)
  for (const host of pages.thirdPartyHosts.map((entry) => entry.host)) assert.ok(hosts.has(host), `${host} is not used in the code`)
  for (const { key } of pages.storageKeys) assert.ok(page.includes(key), key)
  const storage = (await readFile(new URL('../src/utils/colourMode.ts', import.meta.url), 'utf8')) + basemaps
    + (await readFile(new URL('../src/i18n/index.tsx', import.meta.url), 'utf8'))
    + (await readFile(new URL('../public/consent.js', import.meta.url), 'utf8'))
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

test('every page header offers a visible Docs link to the About page, in both languages', () => {
  for (const Page of [pages.About, pages.Impressum, pages.Datenschutz, pages.Contact]) {
    assert.match(html(Page, 'en'), /<a href="\/about"[^>]*>\s*Docs\s*<\/a>/)
    assert.match(html(Page, 'de'), /<a href="\/about"[^>]*>\s*Doku\s*<\/a>/)
  }
})

test('every page offers the language switch and sets its own language', () => {
  for (const Page of [pages.About, pages.Impressum, pages.Datenschutz, pages.Contact]) {
    for (const lang of ['en', 'de']) {
      const page = html(Page, lang)
      assert.match(page, /aria-label="(Language|Sprache)"/)
      assert.match(page, /lang="en"[^>]*>EN<\/button>/)
      assert.match(page, /lang="de"[^>]*>DE<\/button>/)
    }
  }
})

test('the German pages are real translations, not the English text', () => {
  const english = text(html(pages.About, 'en'))
  const german = text(html(pages.About, 'de'))
  assert.match(german, /Datenquellen und Lizenzen/)
  assert.match(german, /Nicht zur Navigation/)
  assert.doesNotMatch(german, /Data sources and licences/)
  assert.match(english, /Data sources and licences/)
  assert.match(text(html(pages.Datenschutz, 'de')), /Verantwortlicher/)
  assert.match(text(html(pages.Datenschutz, 'en')), /Controller/)
  assert.doesNotMatch(text(html(pages.Datenschutz, 'en')), /Verantwortlicher/)
  assert.match(text(html(pages.Contact, 'de')), /Kontakt/)
  // German and English About keep the same facts: dates and numbers must agree.
  for (const fact of ['13', '1', '30', '2026', '50', '15', '3,151|3\\.151']) {
    assert.match(english + german, new RegExp(fact))
  }
})

test('the About page mentions a language only through the shared switch', () => {
  assert.doesNotMatch(html(pages.About, 'en'), /Portugu/i)
})

test('every translated text in the code has a German entry, and no German entry is stale', async () => {
  const { readdir } = await import('node:fs/promises')
  const walk = async (dir) => {
    const found = []
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const path = new URL(entry.name + (entry.isDirectory() ? '/' : ''), dir)
      if (entry.isDirectory()) { if (entry.name !== 'i18n') found.push(...await walk(path)) }
      else if (/\.tsx?$/.test(entry.name)) found.push(path)
    }
    return found
  }
  const used = new Set()
  for (const file of await walk(new URL('../src/', import.meta.url))) {
    for (const m of (await readFile(file, 'utf8')).matchAll(/\bt\(\s*'((?:[^'\\]|\\.)*)'/g)) used.add(m[1].replaceAll("\\'", "'"))
  }
  // Texts that reach t() through a variable (status values, labels, categories).
  const indirect = ['Connecting', 'Live', 'Reconnecting', 'Specs', 'Emissions', 'Port Calls', 'Anomalies', 'Off', 'Red-green safe',
    'Blue-yellow safe', 'High contrast', 'Navy', 'Chart', 'Satellite', 'Port data unavailable.', 'Loading vessel details…',
    'Vessel details unavailable.', 'WebGL is unavailable. Use search to look up vessels and ports.', 'The basemap could not be loaded.',
    'Replay action failed.', 'Loading replay…', 'Cargo', 'Tanker', 'Passenger', 'High speed', 'Fishing', 'Tug', 'Other',
    'About', 'Impressum', 'Datenschutz', 'Contact', 'Language', 'At anchor', 'Berthed', 'Stopped', 'Underway', 'Legs', 'Voyage', 'Round trip', 'Shift in port',
    'Loading legs…', 'Legs unavailable.', '24h', '7d', '30d', 'Custom', 'Last 24 hours', 'Last 7 days', 'Last 30 days',
    'Loading track…', 'Track unavailable.', 'Choose a start and an end.', 'The start must be within the last 30 days.',
    'The end must not be in the future.', 'The end must be after the start.', 'System', 'Light', 'Dark']
  for (const text of [...used, ...indirect]) assert.ok(text in pages.de, `no German text for: ${text}`)
  const known = new Set([...used, ...indirect])
  for (const key of Object.keys(pages.de)) assert.ok(known.has(key), `stale German entry: ${key}`)
  // Placeholders must survive translation.
  for (const [key, value] of Object.entries(pages.de)) {
    const names = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join()
    assert.equal(names(value), names(key), key)
  }
  assert.equal(pages.translate('de', 'Last seen {n} min ago', { n: 5 }), 'Zuletzt gesehen vor 5 Min.')
  assert.equal(pages.translate('en', 'Last seen {n} min ago', { n: 5 }), 'Last seen 5 min ago')
  assert.equal(pages.translate('de', 'Some text without a German entry'), 'Some text without a German entry')
})

test('security.txt names a contact and has not expired (renew it before the date)', async () => {
  const text = await readFile(new URL('../public/.well-known/security.txt', import.meta.url), 'utf8')
  assert.match(text, /^Contact: mailto:contact@leosforge\.xyz$/m)
  const expires = Date.parse(/^Expires: (.+)$/m.exec(text)?.[1] ?? '')
  assert.ok(Number.isFinite(expires), 'Expires is missing')
  assert.ok(expires > Date.now() + 30 * 24 * 3600 * 1000, 'security.txt expires within 30 days: renew it')
  assert.ok(expires < Date.now() + 366 * 24 * 3600 * 1000, 'RFC 9116 allows at most one year')
})
