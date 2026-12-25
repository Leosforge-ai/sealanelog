import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { transform } from 'esbuild'

async function load(path) {
  const { code } = await transform(await readFile(new URL(path, import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' })
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
}
const { customRangeError, customWindow, fromLocalInput, historyQuery, toLocalInput, MAX_WINDOW_MS } =
  await load('../src/utils/trackWindow.ts')

const now = Date.parse('2026-12-19T12:00:30Z')
const H = 3_600_000
const D = 24 * H

test('24 h stays on the vessel details; the presets and custom ranges ask the history API', () => {
  assert.equal(historyQuery({ kind: '24h' }), null)
  assert.equal(historyQuery({ kind: '7d' }), 'hours=168')
  assert.equal(historyQuery({ kind: '30d' }), 'hours=720')
  assert.equal(historyQuery({ kind: 'custom', from: '2026-12-10T08:00:00.000Z', to: '2026-12-12T20:30:00.000Z' }),
    'from=2026-12-10T08%3A00%3A00.000Z&to=2026-12-12T20%3A30%3A00.000Z')
})

test('a custom range lies within the last 30 days and ends after it starts', () => {
  assert.equal(customRangeError(now - 3 * D, now - D, now), null)
  assert.equal(customRangeError(now - MAX_WINDOW_MS, now, now), null)
  assert.equal(customRangeError(now - MAX_WINDOW_MS - 60_000, now, now), null)  // the minute input's rounding
  assert.equal(customRangeError(now - 31 * D, now - 29 * D, now), 'The start must be within the last 30 days.')
  assert.equal(customRangeError(now - D, now + H, now), 'The end must not be in the future.')
  assert.equal(customRangeError(now - D, now - D, now), 'The end must be after the start.')
  assert.equal(customRangeError(now - D, now - 2 * D, now), 'The end must be after the start.')
  assert.equal(customRangeError(NaN, now, now), 'Choose a start and an end.')
})

test('datetime-local values round-trip in the browser time zone and become UTC ISO times', () => {
  const value = toLocalInput(now - 2 * D)
  assert.match(value, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
  assert.equal(fromLocalInput(value), Math.floor((now - 2 * D) / 60_000) * 60_000)
  assert.ok(Number.isNaN(fromLocalInput('')))

  const range = customWindow(toLocalInput(now - 5 * D), toLocalInput(now - D), now)
  assert.equal(range.kind, 'custom')
  assert.equal(Date.parse(range.from), fromLocalInput(toLocalInput(now - 5 * D)))
  assert.ok(range.to.endsWith('Z'))
  // The end typed in the current minute is now, not a time in the future.
  const toNow = customWindow(toLocalInput(now - D), toLocalInput(now + 40_000), now)  // 12:01, half a minute ahead
  assert.equal(toNow.to, new Date(now).toISOString())
  assert.equal(customWindow(toLocalInput(now - 40 * D), toLocalInput(now), now), 'The start must be within the last 30 days.')
  assert.equal(customWindow(toLocalInput(now - D), toLocalInput(now - 2 * D), now), 'The end must be after the start.')
  assert.equal(customWindow('', toLocalInput(now), now), 'Choose a start and an end.')
})

// Server-render the drawer (React bundled in) to check what the Specs tab shows for each window.
const { build } = await import('esbuild')
const { mkdir, writeFile } = await import('node:fs/promises')
const bundle = await build({
  stdin: {
    contents: `export { renderToStaticMarkup } from 'react-dom/server'
      export { createElement } from 'react'
      export { default as VesselDrawer } from './src/components/VesselDrawer'`,
    resolveDir: new URL('..', import.meta.url).pathname,
    loader: 'tsx',
  },
  bundle: true, write: false, format: 'esm', platform: 'node', jsx: 'automatic',
  define: { 'import.meta.env': JSON.stringify({ VITE_API_BASE_URL: 'https://api.example' }) },
  external: ['react', 'react-dom', 'react/jsx-runtime'],
})
const cache = new URL('../node_modules/.cache/', import.meta.url)
await mkdir(cache, { recursive: true })
await writeFile(new URL('track-window-test.mjs', cache), bundle.outputFiles[0].text)
const ui = await import(new URL('track-window-test.mjs', cache))

const vessel = { mmsi: 209479000, name: 'OSCAR WILDE', latitude: 52, longitude: -6, ts: '2026-12-19T11:59:00Z' }
const detail = { mmsi: 209479000, name: 'OSCAR WILDE', track: [], port_calls: [], anomalies: [], latest_position: null }
const drawer = (props) => ui.renderToStaticMarkup(ui.createElement(ui.VesselDrawer, {
  vessel, detail, detailStatus: '', mobile: false, onClose: () => {}, onTrackWindow: () => {}, ...props,
}))
const point = (ts, lon) => [lon, 52, ts, 12]

test('the Specs tab follows the chosen track window', () => {
  const day = drawer({ track: [point('2026-12-18T12:00:00Z', -6), point('2026-12-19T11:00:00Z', -5)] })
  assert.match(day, /<dt>Track window<\/dt><dd[^>]*>Last 24 hours</)
  assert.match(day, /<dt>AIS positions<\/dt><dd[^>]*>2</)
  assert.match(day, /aria-pressed="true"[^>]*>24h</)

  const week = drawer({
    track: [point('2026-12-18T12:00:00Z', -6)], trackWindow: { kind: '7d' },
    path: [point('2026-12-13T12:00:00Z', -9), point('2026-12-19T11:00:00Z', -5)],
    trackSummary: { positions: 1654, first_ts: '2026-12-14T17:41:40Z', last_ts: '2026-12-19T17:48:54Z', distance_km: 1329.89 },
  })
  assert.match(week, /<dt>Track window<\/dt><dd[^>]*>Last 7 days</)
  assert.match(week, /<dt>AIS positions<\/dt><dd[^>]*>1,654</)
  assert.match(week, /<dt>Observed distance<\/dt><dd[^>]*>1329.9 km</)  // from the server, not the drawn path
  assert.match(week, /aria-pressed="true"[^>]*>7d</)
  assert.ok(week.includes(`<dt>First position</dt><dd class="tabular-nums">${new Date('2026-12-14T17:41:40Z')
    .toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}`))

  const custom = drawer({
    track: [], trackWindow: { kind: 'custom', from: '2026-12-15T08:00:00.000Z', to: '2026-12-16T08:00:00.000Z' },
    trackSummary: { positions: 0, first_ts: null, last_ts: null, distance_km: 0 },
  })
  assert.match(custom, /No positions in this window\./)
  assert.match(custom, /aria-pressed="true"[^>]*>Custom</)
  assert.match(custom, /type="datetime-local"/)

  assert.match(drawer({ track: [], trackWindow: { kind: '30d' }, trackStatus: 'Loading track…' }), /Loading track…/)
  assert.doesNotMatch(drawer({ track: [point('2026-12-18T12:00:00Z', -6)], replay: true }), /window-picker/)
})
