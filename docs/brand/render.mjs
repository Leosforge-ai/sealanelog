// Renders PNGs of every logo option and the one-page comparison with headless Chrome.
// Run from the repo root:  node docs/brand/render.mjs   (needs `playwright`; set CHROME to a Chrome binary if needed)
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(process.env.PLAYWRIGHT_RESOLVE_FROM ?? import.meta.url)
const { chromium } = require('playwright')
const here = fileURLToPath(new URL('.', import.meta.url))
const options = [
  ['option-a-track', 'A · Track', 'A sailed route that ends in a heading arrow: what the map shows, a vessel and where it has been.',
    'Reads as "route". Simple at 16 px (one stroke + one head). Most literal; risk: generic navigation-arrow look.'],
  ['option-b-porthole', 'B · Porthole', 'A porthole onto the sea with a vessel above the horizon wave: the "watch", calm and friendly.',
    'Strongest silhouette at 16 px (ring + dot) and the most approachable. Risk: circles are common in app icons.'],
  ['option-c-portgate', 'C · Port gate', 'A hexagonal port geofence with a vessel leaving it: port calls, the data this project adds to AIS.',
    'Most specific to the product and echoes the current hexagon favicon. Finest detail of the three; check the 16 px render.'],
]
const sizes = [16, 32, 180, 512]
const themes = { dark: '#071526', light: '#f8fafc' }
const rel = (...p) => here + p.join('/')

const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--force-color-profile=srgb'] })
const page = await browser.newPage()
await mkdir(rel('renders'), { recursive: true })

// One PNG per option x file x size x background.
for (const [dir] of options) {
  for (const [kind, file, themeBg] of [
    ['mark', 'mark-on-dark', 'dark'], ['mark', 'mark-on-light', 'light'],
    ['icon', 'app-icon', 'dark'], ['icon', 'app-icon', 'light'],
  ]) {
    const svg = await readFile(rel(dir, `${file}.svg`), 'utf8')
    const uri = 'data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64')
    for (const size of sizes) {
      await page.setViewportSize({ width: size, height: size })
      await page.setContent(`<body style="margin:0;background:${themes[themeBg]}"><img src="${uri}" width="${size}" height="${size}" style="display:block"></body>`)
      await page.screenshot({ path: rel('renders', `${dir.replace('option-', '')}-${kind}-${themeBg}-${size}.png`) })
    }
  }
}

// The comparison sheet.
const img = (path, h) => `<img src="${path}" height="${h}" alt="">`
const cell = (dir) => `
  <div class="stack">
    <div class="band dark">${img(`${dir}/lockup-on-dark.svg`, 44)}</div>
    <div class="band light">${img(`${dir}/lockup-on-light.svg`, 44)}</div>
    <div class="icons">${['dark', 'light'].map((bg) => `
      <div class="band ${bg}"><div class="row">
        ${img(`${dir}/app-icon.svg`, 84)}${img(`${dir}/app-icon.svg`, 48)}${img(`${dir}/app-icon.svg`, 32)}${img(`${dir}/app-icon.svg`, 16)}
        ${img(`${dir}/mark-on-${bg}.svg`, 64)}${img(`${dir}/mark-on-${bg}.svg`, 32)}${img(`${dir}/mark-on-${bg}.svg`, 16)}
      </div></div>`).join('')}</div>
  </div>`
const html = `<!doctype html><meta charset="utf-8"><title>OpenSeaWatch logo directions</title>
<style>
  body{margin:0;padding:32px 36px;width:1400px;box-sizing:border-box;background:#0b1220;color:#e2e8f0;font:14px/1.45 "Noto Sans",system-ui,sans-serif}
  h1{margin:0 0 4px;font-size:26px} .sub{color:#94a3b8;margin:0 0 22px}
  .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}
  .col{min-width:0;background:#111b2e;border:1px solid #22304a;border-radius:14px;padding:16px}
  h2{margin:0 0 6px;font-size:18px} p{margin:0 0 10px;color:#cbd5e1} .note{color:#94a3b8;font-size:13px}
  .band{display:flex;align-items:center;padding:14px;border-radius:10px;margin-bottom:10px;min-height:44px}
  .dark{background:#071526;border:1px solid #1d2c45}.light{background:#f8fafc;border:1px solid #cbd5e1}
  .row{display:flex;align-items:center;gap:10px}
  footer{margin-top:20px;color:#94a3b8;font-size:12.5px}
</style>
<h1>OpenSeaWatch logo directions</h1>
<p class="sub">Three proposals. Nothing is applied yet: the favicon is unchanged until you choose. Each row shows the lockup, the square app icon at 84/48/32/16 px and the bare mark at 64/32/16 px on dark and light.</p>
<div class="grid">${options.map(([dir, title, concept, note]) => `<section class="col"><h2>${title}</h2><p>${concept}</p>${cell(dir)}<p class="note">${note}</p></section>`).join('')}</div>
<footer>Distinct from Sea-Watch e.V., MarineTraffic, VesselFinder and Global Fishing Watch: no ship silhouette, anchor, globe, fish or orange. Wordmarks are outlined from Noto Sans (SIL OFL). Files: docs/brand/option-*/, renders: docs/brand/renders/. Regenerate with build_brand.py and render.mjs.</footer>`
await writeFile(rel('comparison.html'), html)
await page.setViewportSize({ width: 1400, height: 900 })
await page.goto('file://' + rel('comparison.html'))
await page.screenshot({ path: rel('comparison.png'), fullPage: true })
await browser.close()
console.log('rendered')
