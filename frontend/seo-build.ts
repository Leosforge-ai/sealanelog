/** Build step for search engines and link previews (vite.config.ts, plugin seo-pages; tested in tests/seo.test.mjs).
 * Cloudflare Pages serves files, not routes: each static page gets its own HTML file with its title, description, canonical
 * and Open Graph tags, and 404.html makes Pages answer every other path with 404 (public/_redirects has no catch-all).
 * sitemap.xml lists the indexable pages. */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { PAGE_META, HOME_TITLE, type PageMeta } from './src/seo'
import { PRODUCT_NAME } from './src/brand'

export const SITE_ORIGIN = 'https://sealanelog.leosforge.xyz'
const ORG = 'https://www.leosforge.xyz/#organization'

const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

function swap(html: string, pattern: RegExp, replacement: string, what: string): string {
  if (!pattern.test(html)) throw new Error(`seo-pages: ${what} not found in index.html`)
  return html.replace(pattern, replacement)
}

const jsonLd = (graph: object[]) => `<script type="application/ld+json">${JSON.stringify({ '@context': 'https://schema.org', '@graph': graph }).replace(/</g, '\\u003c')}</script>`

/** JSON-LD of a page: WebSite on the map, Dataset on the analysis page. Leosforge is the publisher; no person, address or email.
 * Browsers never run an ld+json block. */
export function structuredData(path: string): string {
  const org = { '@type': 'Organization', '@id': ORG, name: 'Leosforge', url: 'https://www.leosforge.xyz/' }
  if (path === '/') {
    return jsonLd([
      { '@type': 'WebSite', '@id': `${SITE_ORIGIN}/#website`, name: PRODUCT_NAME, url: `${SITE_ORIGIN}/`, inLanguage: ['en', 'de'], publisher: { '@id': ORG } },
      org,
    ])
  }
  if (path === '/analysis') {
    return jsonLd([
      {
        '@type': 'Dataset',
        '@id': `${SITE_ORIGIN}/analysis#dataset`,
        name: `${PRODUCT_NAME} shipping analysis: lanes, port calls and tank-to-wheel CO₂ in European waters`,
        description: 'Aggregates rebuilt from openly published AIS positions and port records: busiest port pairs and time between ports, port calls and time in port, the fleet seen by class, length, flag and speed, and modelled tank-to-wheel CO₂ per lane and voyage phase. Figures count only what the receivers and sources saw; distances include estimated sea routes where AIS positions were missing, and coverage is shown with every figure.',
        url: `${SITE_ORIGIN}/analysis`,
        isAccessibleForFree: true,
        creator: { '@id': ORG },
        publisher: { '@id': ORG },
        keywords: ['AIS', 'shipping', 'port calls', 'vessel emissions', 'tank-to-wheel', 'CO₂', 'European waters'],
        temporalCoverage: '2026-12-01/..',
        spatialCoverage: { '@type': 'Place', name: 'European waters' },
        measurementTechnique: 'Vessel tracks from AIS positions; port calls inferred from tracks and port records; tank-to-wheel CO₂ modelled per vessel',
      },
      org,
    ])
  }
  return ''
}

/** The built index.html with the head of one page. */
export function pageHtml(shell: string, path: string, meta: PageMeta): string {
  const title = path === '/' ? HOME_TITLE : `${meta.title} · ${PRODUCT_NAME}`
  let html = swap(shell, /<title>[^<]*<\/title>/, `<title>${escape(title)}</title>`, 'title')
  for (const key of ['og:title', 'twitter:title']) html = swap(html, new RegExp(`(<meta (?:property|name)="${key}" content=")[^"]*(")`), `$1${escape(title)}$2`, key)
  if (meta.description) {
    for (const key of ['description', 'og:description', 'twitter:description']) {
      html = swap(html, new RegExp(`(<meta (?:property|name)="${key}" content=")[^"]*(")`), `$1${escape(meta.description)}$2`, key)
    }
  }
  if (meta.noindex) {
    html = swap(html, /\s*<link rel="canonical" href="[^"]*" \/>/, '', 'canonical')
    html = swap(html, /\s*<meta property="og:url" content="[^"]*" \/>/, '', 'og:url')
    html = html.replace('<meta name="viewport"', '<meta name="robots" content="noindex,follow" />\n    <meta name="viewport"')
  } else {
    html = swap(html, /(<link rel="canonical" href=")[^"]*(")/, `$1${SITE_ORIGIN}${path}$2`, 'canonical')
    html = swap(html, /(<meta property="og:url" content=")[^"]*(")/, `$1${SITE_ORIGIN}${path}$2`, 'og:url')
  }
  const data = structuredData(path)
  return swap(html, /\s*<!--structured-data-->/, data ? `\n    ${data}` : '', 'structured-data marker')
}

export const indexablePaths = () => Object.keys(PAGE_META).filter((p) => !PAGE_META[p].noindex)

export function sitemap(paths: string[]): string {
  return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + paths.map((p) => `  <url><loc>${SITE_ORIGIN}${p}</loc></url>\n`).join('') + '</urlset>\n'
}

/** Writes the page files, 404.html and sitemap.xml into a built `out` directory (index.html is rewritten for the map). */
export function writeSeoPages(out: string) {
  const shell = readFileSync(join(out, 'index.html'), 'utf8')
  const write = (file: string, body: string) => { mkdirSync(dirname(join(out, file)), { recursive: true }); writeFileSync(join(out, file), body) }
  for (const [path, meta] of Object.entries(PAGE_META)) {
    write(path === '/' ? 'index.html' : `${path.slice(1)}.html`, pageHtml(shell, path, meta))
  }
  write('sitemap.xml', sitemap(indexablePaths()))
}
