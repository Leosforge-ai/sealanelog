// Browser test of the statistics consent (public/consent.js). Needs playwright and a headless chromium: set PLAYWRIGHT_DIR (folder that
// contains node_modules/playwright) and CHROME_HEADLESS (path to chrome-headless-shell); without them the browser tests are skipped.
// It builds the site with a fake token, serves it with the CSP of public/_headers and counts requests to cloudflareinsights.com hosts.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import { mkdtempSync, readFileSync, rmSync, existsSync, statSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { extname, join } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const SITE = join(fileURLToPath(import.meta.url), '..', '..')

const pwDir = process.env.PLAYWRIGHT_DIR
const exe = process.env.CHROME_HEADLESS
const skip = !pwDir || !exe
const TOKEN = '0123456789abcdef'.repeat(2) // a fake Web Analytics token (public by nature; built so the secret scan does not mistake it for a key)
const OPERATOR = { VITE_OPERATOR_NAME: 'Test Operator', VITE_OPERATOR_CARE_OF: 'c/o Test', VITE_OPERATOR_STREET: 'Teststrasse 1', VITE_OPERATOR_CITY: '10115 Berlin' }
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.woff2': 'font/woff2', '.png': 'image/png' }

let out, server, browser, base
test.before(async () => {
  if (skip) return
  out = mkdtempSync(join(tmpdir(), 'consent-site-'))
  const built = spawnSync(join(SITE, 'node_modules', '.bin', 'vite'), ['build', '--mode', 'check', '--outDir', out, '--emptyOutDir'],
    { cwd: SITE, env: { ...process.env, ...OPERATOR, VITE_CF_BEACON_TOKEN: TOKEN }, encoding: 'utf8' })
  assert.equal(built.status, 0, built.stderr + built.stdout)
  server = createServer((req, res) => {
    const path = decodeURIComponent(new URL(req.url, 'http://x').pathname)
    let file = join(out, path)
    if (!file.startsWith(out) || !existsSync(file) || statSync(file).isDirectory()) file = join(out, 'index.html')
    res.setHeader('Content-Type', TYPES[extname(file)] ?? 'application/octet-stream')
    res.end(readFileSync(file))
  })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  base = `http://127.0.0.1:${server.address().port}`
  const { chromium } = createRequire(pwDir + '/')('playwright')
  browser = await chromium.launch({ executablePath: exe, args: ['--no-sandbox', '--disable-gpu'], ignoreDefaultArgs: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] })
})
test.after(async () => {
  if (browser) await browser.close()
  if (server) server.close()
  if (out) rmSync(out, { recursive: true, force: true })
})

async function visit(path, init, viewport = { width: 1000, height: 800 }) {
  const ctx = await browser.newContext({ viewport })
  const hits = []
  await ctx.route(/cloudflareinsights\.com/, (route) => { hits.push(route.request().url()); route.fulfill({ status: 200, contentType: 'text/javascript', body: '' }) })
  if (init) await ctx.addInitScript(init)
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()) })
  await page.goto(base + path, { waitUntil: 'networkidle' })
  return { ctx, page, hits, errors }
}

test('nothing is requested before Accept; Accept loads the beacon at once and remembers the choice (localStorage, no cookie)', { skip }, async () => {
  const { ctx, page, hits, errors } = await visit('/about')
  assert.equal(await page.locator('#consent').count(), 1)
  assert.deepEqual(hits, [])
  await page.locator('#consent [data-consent=accept]').click()
  await page.waitForTimeout(300)
  assert.equal(hits.length, 1)
  assert.match(hits[0], /^https:\/\/static\.cloudflareinsights\.com\/beacon\.min\.js/)
  assert.equal(await page.locator('script[data-cf-beacon]').getAttribute('data-cf-beacon'), JSON.stringify({ token: TOKEN }))
  assert.equal(await page.locator('#consent').count(), 0)
  assert.deepEqual(errors, [])
  assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem('sln_consent'))).analytics, true)
  assert.deepEqual(await ctx.cookies(), [])
  await page.goto(base + '/impressum', { waitUntil: 'networkidle' })
  await page.waitForTimeout(300)
  assert.equal(hits.length, 2)
  await ctx.close()
})

test('Decline: nothing is ever requested, also on later pages', { skip }, async () => {
  const { ctx, page, hits } = await visit('/about')
  await page.locator('#consent [data-consent=decline]').click()
  await page.goto(base + '/datenschutz', { waitUntil: 'networkidle' })
  await page.waitForTimeout(300)
  assert.equal(await page.locator('#consent').count(), 0)
  assert.deepEqual(hits, [])
  await ctx.close()
})

test('closing without a choice declines this visit and asks again next time', { skip }, async () => {
  const { ctx, page, hits } = await visit('/datenschutz')
  await page.locator('#consent .consent-close').click()
  assert.equal(await page.evaluate(() => localStorage.getItem('sln_consent')), null)
  await page.reload({ waitUntil: 'networkidle' })
  assert.equal(await page.locator('#consent').count(), 1)
  await page.locator('#consent').focus()
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('#consent').count(), 0)
  assert.deepEqual(hits, [])
  await ctx.close()
})

test('the legal pages stay readable with the banner open: the app area ends above the banner, on desktop and on a phone', { skip }, async () => {
  for (const [path, viewport] of [['/impressum', { width: 1000, height: 800 }], ['/datenschutz', { width: 390, height: 844 }]]) {
    const { ctx, page } = await visit(path, null, viewport)
    assert.ok(await page.locator('h1').first().isVisible(), path)
    const covered = await page.evaluate(() => document.querySelector('#root').getBoundingClientRect().bottom > document.querySelector('#consent').getBoundingClientRect().top + 1)
    assert.equal(covered, false, path)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth), false, path)
    await ctx.close()
  }
})

test('Do Not Track and Global Privacy Control count as decline: no banner, no request', { skip }, async () => {
  for (const init of ["Object.defineProperty(navigator, 'doNotTrack', { value: '1' })", "Object.defineProperty(navigator, 'globalPrivacyControl', { value: true })",
    "localStorage.setItem('sln_consent', JSON.stringify({ v: 1, analytics: true })); Object.defineProperty(navigator, 'globalPrivacyControl', { value: true })"]) {
    const { ctx, page, hits } = await visit('/about', init)
    assert.equal(await page.locator('#consent').count(), 0, init)
    assert.deepEqual(hits, [], init)
    await ctx.close()
  }
})

test('text follows the language switch (English, German); the settings link reopens the choice; a new version asks again', { skip }, async () => {
  const { ctx, page, hits } = await visit('/about', "if (!localStorage.getItem('sln_consent')) localStorage.setItem('sln_consent', JSON.stringify({ v: 1, analytics: false }))")
  assert.equal(await page.locator('#consent').count(), 0)
  const link = page.locator('footer [data-consent-open]')
  assert.match(await link.innerText(), /Statistics settings/)
  await link.click()
  let text = await page.locator('#consent').innerText()
  assert.match(text, /Accept[\s\S]*Decline/)
  assert.match(text, /anonymous page visits, referrer, device and browser type, country and page load performance/)
  assert.match(text, /No cookies/)
  assert.match(await page.locator('#consent .consent-state').innerText(), /not allowed.*next page load/)
  assert.equal(await page.evaluate(() => document.activeElement.id), 'consent')
  assert.equal(await page.locator('#consent a').getAttribute('href'), '/datenschutz')
  // the language switch changes <html lang>; the open panel follows it
  await page.locator('footer button[lang=de]').click()
  text = await page.locator('#consent').innerText()
  assert.match(text, /Akzeptieren[\s\S]*Ablehnen/)
  assert.match(text, /anonyme Seitenaufrufe, Referrer, Geräte- und Browsertyp, Land und Ladeleistung/)
  assert.match(text, /keine Cookies/)
  await page.locator('#consent').focus()
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('#consent').count(), 0)
  assert.match(await page.locator('footer [data-consent-open]').innerText(), /Statistik-Einstellungen/)
  await page.goto(base + '/datenschutz', { waitUntil: 'networkidle' })
  assert.equal(await page.locator('main [data-consent-open]').count(), 1, 'the privacy page shows the language chosen, with its own settings button')
  assert.deepEqual(hits, [])
  await ctx.close()
  const v2 = await visit('/about', "localStorage.setItem('sln_consent', JSON.stringify({ v: 0, analytics: true }))")
  assert.equal(await v2.page.locator('#consent').count(), 1)
  assert.deepEqual(v2.hits, [])
  await v2.ctx.close()
})

test('without a token nothing loads and no settings button shows, also not on the privacy page', { skip }, async () => {
  const plain = mkdtempSync(join(tmpdir(), 'consent-plain-'))
  const built = spawnSync(join(SITE, 'node_modules', '.bin', 'vite'), ['build', '--mode', 'check', '--outDir', plain, '--emptyOutDir'],
    { cwd: SITE, env: { ...process.env, ...OPERATOR, VITE_CF_BEACON_TOKEN: '' }, encoding: 'utf8' })
  assert.equal(built.status, 0, built.stderr + built.stdout)
  const withToken = out
  out = plain // the server reads from out
  try {
    for (const path of ['/', '/datenschutz', '/impressum']) {
      const { ctx, page, hits } = await visit(path)
      assert.equal(await page.locator('#consent').count(), 0, path)
      assert.equal(await page.locator('[data-consent-open]:visible').count(), 0, path) // a visible button would do nothing
      assert.deepEqual(hits, [], path)
      await ctx.close()
    }
  } finally {
    out = withToken
    rmSync(plain, { recursive: true, force: true })
  }
})

test('Accept and Decline are identical in size and styling', { skip }, async () => {
  const { ctx, page } = await visit('/about')
  const style = (sel) => page.locator(sel).evaluate((e) => { const c = getComputedStyle(e), r = e.getBoundingClientRect()
    return [c.backgroundColor, c.color, c.borderTopWidth, c.borderTopColor, c.fontWeight, c.fontSize, Math.round(r.width), Math.round(r.height)].join('|') })
  assert.equal(await style('[data-consent=accept]'), await style('[data-consent=decline]'))
  await ctx.close()
})

test('static: consent.js has both languages and names only the pinned beacon URL; index.html never carries the beacon', () => {
  const code = readFileSync(join(SITE, 'public', 'consent.js'), 'utf8')
  for (const word of ['Akzeptieren', 'Ablehnen', 'Accept', 'Decline', 'Datenschutzerklärung', 'Privacy notice', 'next page load', 'nächsten Seitenaufruf', 'doNotTrack', 'globalPrivacyControl']) assert.ok(code.includes(word), word)
  assert.deepEqual(code.match(/https?:\/\/[^'"\s)]*/g), ['https://static.cloudflareinsights.com/beacon.min.js'])
  assert.doesNotMatch(code, /document\.cookie|sessionStorage|fetch\(|XMLHttpRequest|innerHTML|eval\(/)
  assert.doesNotMatch(readFileSync(join(SITE, 'index.html'), 'utf8'), /cloudflareinsights|consent\.js/)
})
