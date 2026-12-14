import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { transform } from 'esbuild'

async function load(path) {
  const { code } = await transform(await readFile(new URL(path, import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' })
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
}
const { lastSeenText, vesselStatus, STALE_AFTER_MS } = await load('../src/utils/lastSeen.ts')
const { portCallRows, durationText } = await load('../src/utils/portCalls.ts')

const now = Date.parse('2026-12-14T12:00:00Z')
const ago = (ms) => new Date(now - ms).toISOString()
const H = 3_600_000

test('last seen reads in minutes, hours and days', () => {
  assert.equal(lastSeenText(ago(20_000), now), 'Last seen just now')
  assert.equal(lastSeenText(ago(12 * 60_000), now), 'Last seen 12 min ago')
  assert.equal(lastSeenText(ago(21 * H), now), 'Last seen 21 h ago')
  assert.equal(lastSeenText(ago(60 * H), now), 'Last seen 2 d ago')
  assert.equal(lastSeenText(undefined, now), 'Last seen unknown')
  assert.equal(lastSeenText('not a date', now), 'Last seen unknown')
  assert.equal(lastSeenText(new Date(now + 5 * 60_000).toISOString(), now), 'Last seen just now')
})

test('a vessel is only labelled Underway or Berthed while its last report is recent', () => {
  assert.equal(vesselStatus(ago(10 * 60_000), false, now, false), 'underway')
  assert.equal(vesselStatus(ago(10 * 60_000), true, now, false), 'berthed')
  assert.equal(vesselStatus(ago(STALE_AFTER_MS - 1000), false, now, false), 'underway')
  assert.equal(vesselStatus(ago(STALE_AFTER_MS + 1000), false, now, false), 'stale')
  assert.equal(vesselStatus(ago(21 * H), true, now, false), 'stale')
  assert.equal(vesselStatus(undefined, true, now, false), 'berthed')
  assert.equal(vesselStatus(undefined, true, now, true), 'pending')
})

test('port call rows are newest first with name, country and duration', () => {
  const rows = portCallRows([
    { call_id: 'old', port_id: 'SEGOT', port_name: 'Gothenburg', port_country: 'SE', arrival_ts: ago(50 * H), departure_ts: ago(47 * H + 20 * 60_000) },
    { call_id: 'open', port_id: 'FIHEL', port_name: 'Helsinki', port_country: 'FI', arrival_ts: ago(2 * H), departure_ts: null },
    { call_id: 'bare', port_id: 'XXABC', arrival_ts: ago(10 * H), departure_ts: ago(9 * H) },
    { call_id: 'bad', port_id: 'XXBAD', arrival_ts: 'nonsense', departure_ts: null },
  ], now)
  assert.deepEqual(rows.map((row) => row.id), ['open', 'bare', 'old'])
  assert.deepEqual(rows[0], { id: 'open', port: 'Helsinki', country: 'FI', arrival: ago(2 * H), departure: null, duration: '2 h' })
  assert.equal(rows[1].port, 'XXABC')
  assert.equal(rows[1].country, '')
  assert.equal(rows[2].duration, '2 h 40 min')
})

test('durations stay short', () => {
  assert.equal(durationText(35 * 60_000), '35 min')
  assert.equal(durationText(3 * H + 20 * 60_000), '3 h 20 min')
  assert.equal(durationText(52 * H), '2 d 4 h')
  assert.equal(durationText(-5), '0 min')
})

test('the drawer renders the port call table inside its own scroll region', async () => {
  const source = await readFile(new URL('../src/components/VesselDrawer.tsx', import.meta.url), 'utf8')
  assert.match(source, /className="port-table"/)
  const css = await readFile(new URL('../src/styles.css', import.meta.url), 'utf8')
  assert.match(css, /\.port-table \{[^}]*max-height: min\(20rem, 42dvh\)[^}]*overflow: auto/)
})
