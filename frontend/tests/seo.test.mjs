import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { build } from 'esbuild'

// seo-build.ts is the build step of vite.config.ts; bundled here (it imports src/seo and src/brand) to test it on its own.
const { outputFiles: [bundle] } = await build({
  stdin: { contents: "export * from './seo-build'; export { PAGE_META } from './src/seo'", resolveDir: new URL('..', import.meta.url).pathname, loader: 'ts' },
  bundle: true, write: false, format: 'esm', platform: 'node',
})
const seo = await import('data:text/javascript;base64,' + Buffer.from(bundle.text).toString('base64'))
const { PAGE_META, pageHtml, structuredData, indexablePaths, SITE_ORIGIN } = seo
const read = (path) => readFile(new URL(path, import.meta.url), 'utf8')
const shell = (await read('../index.html')).replaceAll('%PRODUCT_NAME%', 'SeaLaneLog')
const tag = (html, key) => html.match(new RegExp(`<meta (?:property|name)="${key}" content="([^"]*)"`))?.[1]
const canonical = (html) => html.match(/<link rel="canonical" href="([^"]*)"/)?.[1]
const ld = (html) => [...html.matchAll(/<script type="application\/ld\+json">(.*?)<\/script>/gs)].map((m) => JSON.parse(m[1]))

test('every page of the router has a title, every indexable page a unique description of 50 to 200 characters', async () => {
  const routes = await read('../src/utils/routes.ts')
  for (const [, path] of routes.matchAll(/^\s+'(\/[a-z/]+)': '[a-z-]+',$/gm)) assert.ok(PAGE_META[path]?.title, path)
  const descriptions = indexablePaths().map((p) => PAGE_META[p].description)
  assert.ok(descriptions.every((d) => d && d.length >= 50 && d.length <= 200))
  assert.equal(new Set(descriptions).size, descriptions.length)
})

test('a page file carries its own title, description, canonical and link preview', () => {
  const html = pageHtml(shell, '/about', PAGE_META['/about'])
  assert.match(html, /<title>About · SeaLaneLog<\/title>/)
  for (const key of ['description', 'og:description', 'twitter:description']) assert.equal(tag(html, key), PAGE_META['/about'].description, key)
  for (const key of ['og:title', 'twitter:title']) assert.equal(tag(html, key), 'About · SeaLaneLog', key)
  assert.equal(canonical(html), `${SITE_ORIGIN}/about`)
  assert.equal(tag(html, 'og:url'), `${SITE_ORIGIN}/about`)
  assert.deepEqual(ld(html), [])
  assert.doesNotMatch(html, /noindex|<!--structured-data-->/)
})

test('the answer pages of the form and the 404 page are noindex and name no canonical or og:url', () => {
  for (const path of ['/contact/sent', '/contact/error', '/404']) {
    const html = pageHtml(shell, path, PAGE_META[path])
    assert.match(html, /<meta name="robots" content="noindex,follow" \/>/, path)
    assert.equal(canonical(html), undefined, path)
    assert.equal(tag(html, 'og:url'), undefined, path)
  }
  assert.deepEqual(indexablePaths(), ['/', '/about', '/analysis', '/analysis/heatmap', '/impressum', '/datenschutz', '/contact'])
})

test('structured data: WebSite on the map, Dataset on the analysis page, Leosforge as publisher, no personal data', () => {
  const home = ld(pageHtml(shell, '/', PAGE_META['/']))
  assert.deepEqual(home[0]['@graph'].map((n) => n['@type']), ['WebSite', 'Organization'])
  const analysis = ld(pageHtml(shell, '/analysis', PAGE_META['/analysis']))[0]['@graph']
  assert.deepEqual(analysis.map((n) => n['@type']), ['Dataset', 'Organization'])
  assert.equal(analysis[0].url, `${SITE_ORIGIN}/analysis`)
  assert.ok(analysis[0].description.length >= 50 && analysis[0].description.length <= 5000)
  for (const path of ['/', '/analysis']) {
    const raw = structuredData(path)
    assert.doesNotMatch(raw, /"(address|email|telephone|founder|author|employee|contactPoint)"|"Person"|operator/i, path)
    assert.doesNotMatch(raw, /\/\/(?!schema\.org|www\.leosforge\.xyz|sealanelog\.leosforge\.xyz)/, path)
  }
  // the tank-to-wheel boundary of CONTRACT_CARBON_AGENTS.md: the Dataset claims no well-to-wheel or allocated figures
  assert.doesNotMatch(structuredData('/analysis'), /well-to|WTW|WTT|per TEU|allocat/i)
})

test('the build wrote the files, a sitemap of the indexable pages and robots.txt names it', async () => {
  const dist = (path) => read('../dist/' + path)
  assert.equal(canonical(await dist('index.html')), `${SITE_ORIGIN}/`)
  assert.equal(canonical(await dist('analysis/heatmap.html')), `${SITE_ORIGIN}/analysis/heatmap`)
  assert.match(await dist('404.html'), /noindex/)
  const locs = [...(await dist('sitemap.xml')).matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1])
  assert.deepEqual(locs, indexablePaths().map((p) => SITE_ORIGIN + p))
  assert.match(await dist('robots.txt'), /^Sitemap: https:\/\/sealanelog\.leosforge\.xyz\/sitemap\.xml$/m)
  assert.match(await dist('robots.txt'), /^Disallow: \/api\/$/m)
})
