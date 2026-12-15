// Renders SeaLaneLog PNGs (app icons, comparison sheet) with headless Chrome.
// Run from the repo root:  node docs/brand/render_sealanelog.mjs   (CHROME = Chrome binary; PLAYWRIGHT_RESOLVE_FROM = path with node_modules/playwright-core)
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(process.env.PLAYWRIGHT_RESOLVE_FROM ?? import.meta.url)
const { chromium } = require('playwright-core')
const here = fileURLToPath(new URL('.', import.meta.url))
const rel = (...p) => here + p.join('/')
const sizes = [16, 32, 180, 512]
const themes = { dark: '#071526', light: '#f8fafc' }
// Small sizes use the simplified mark.
const iconFile = (size) => (size <= 48 ? 'app-icon-small' : 'app-icon')
const uri = async (name) => 'data:image/svg+xml;base64,' + Buffer.from(await readFile(rel('sealanelog', name + '.svg'), 'utf8')).toString('base64')

const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--force-color-profile=srgb'] })
const page = await browser.newPage()
await mkdir(rel('sealanelog', 'png'), { recursive: true })
const shot = async (file, name, size, bg, path) => {
  await page.setViewportSize({ width: size, height: size })
  await page.setContent(`<body style="margin:0;background:${bg}"><img src="${await uri(file)}" width="${size}" height="${size}" style="display:block"></body>`)
  await page.screenshot({ path, omitBackground: bg === 'transparent' })
}
// Deliverable app icons (transparent corners) and the full-bleed square used for apple-touch / maskable.
for (const size of [512, 192, 180, 48, 32, 16]) await shot(iconFile(size), 'icon', size, 'transparent', rel('sealanelog', 'png', `app-icon-${size}.png`))
for (const size of [512, 192, 180]) await shot('app-icon-square', 'sq', size, '#071526', rel('sealanelog', 'png', `app-icon-square-${size}.png`))
for (const size of sizes) for (const [bg, hex] of Object.entries(themes)) {
  await shot(iconFile(size), 'icon', size, hex, rel('sealanelog', 'png', `icon-on-${bg}-${size}.png`))
  await shot(size <= 48 ? `mark-small-on-${bg}` : `mark-on-${bg}`, 'mark', size, hex, rel('sealanelog', 'png', `mark-on-${bg}-${size}.png`))
}

const img = async (f, h) => `<img src="${await uri(f)}" height="${h}" alt="">`
const row = async (bg) => {
  const cells = []
  for (const s of sizes) cells.push(`<div class="c"><div class="px">${s}px</div>${await img(iconFile(s), s)}${await img(s <= 48 ? `mark-small-on-${bg}` : `mark-on-${bg}`, s)}</div>`)
  return `<div class="band ${bg}"><div class="row">${cells.join('')}</div></div>`
}
const html = `<!doctype html><meta charset="utf-8"><title>SeaLaneLog logo</title>
<style>
  body{margin:0;padding:28px 32px;width:1500px;box-sizing:border-box;background:#0b1220;color:#e2e8f0;font:14px/1.45 "Noto Sans",system-ui,sans-serif}
  h1{margin:0 0 4px;font-size:24px}.sub{color:#94a3b8;margin:0 0 18px}
  .band{padding:16px 18px;border-radius:10px;margin-bottom:12px}.dark{background:#071526;border:1px solid #1d2c45}.light{background:#f8fafc;border:1px solid #cbd5e1;color:#334155}
  .row{display:flex;align-items:flex-end;gap:34px}.c{display:flex;align-items:flex-end;gap:10px;position:relative;padding-top:18px}.px{position:absolute;top:0;left:0;font-size:11px;opacity:.7}
  .lock{display:flex;gap:24px;align-items:center}
</style>
<h1>SeaLaneLog, port gate (direction C)</h1>
<p class="sub">App icon and bare mark at 16, 32, 180 and 512 px on dark and light. 16 and 32 px use the simplified mark (heavier hexagon, one bold vessel head).</p>
<div class="band dark"><div class="lock">${await img('lockup-on-dark', 56)}</div></div>
<div class="band light"><div class="lock">${await img('lockup-on-light', 56)}</div></div>
${await row('dark')}${await row('light')}`
await writeFile(rel('sealanelog', 'comparison.html'), html)
await page.setViewportSize({ width: 1500, height: 900 })
await page.goto('file://' + rel('sealanelog', 'comparison.html'))
await page.screenshot({ path: rel('sealanelog', 'comparison.png'), fullPage: true })
await browser.close()
console.log('rendered')
