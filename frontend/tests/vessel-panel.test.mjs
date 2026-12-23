import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { transform } from 'esbuild'

async function load(path) {
  const { code } = await transform(await readFile(new URL(path, import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' })
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
}
const { lastSeenText, motion, isStale, vesselStatus, STALE_AFTER_MS } = await load('../src/utils/lastSeen.ts')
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

test('a vessel is only labelled by its motion while its last report is recent', () => {
  assert.equal(vesselStatus(ago(10 * 60_000), 'underway', now, false), 'underway')
  assert.equal(vesselStatus(ago(10 * 60_000), 'anchored', now, false), 'anchored')
  assert.equal(vesselStatus(ago(STALE_AFTER_MS - 1000), 'underway', now, false), 'underway')
  assert.equal(vesselStatus(ago(STALE_AFTER_MS + 1000), 'underway', now, false), 'stale')
  assert.equal(vesselStatus(ago(21 * H), 'berthed', now, false), 'stale')
  assert.equal(vesselStatus(undefined, 'berthed', now, false), 'berthed')
  assert.equal(vesselStatus(undefined, 'berthed', now, true), 'pending')
  assert.equal(isStale(ago(STALE_AFTER_MS + 1000), now), true)
  assert.equal(isStale(undefined, now), false)
})

test('the reported status names the stop, and speed overrules a status left unchanged', () => {
  assert.equal(motion({ sog: 1.4, nav_status: 1 }), 'anchored')  // swinging round its anchor
  assert.equal(motion({ sog: 0.1, nav_status: 5 }), 'berthed')
  assert.equal(motion({ sog: 0.2, nav_status: 0, port_state: 'BERTHED' }), 'berthed')
  assert.equal(motion({ sog: 0.2, nav_status: 0, port_state: 'UNDERWAY' }), 'stopped')
  assert.equal(motion({ sog: null, nav_status: null }), 'underway')
  assert.equal(motion({ sog: 11, nav_status: 5 }), 'underway')  // status left on moored
  assert.equal(motion({ sog: 1.2, nav_status: 0 }), 'underway')
  // The live stay decides when the status says nothing; the reported status still comes first.
  assert.equal(motion({ sog: 1.2, nav_status: 0, stay_type: 'anchorage' }), 'anchored')
  assert.equal(motion({ sog: 0.1, nav_status: null, stay_type: 'berth', port_state: 'UNDERWAY' }), 'berthed')
  assert.equal(motion({ sog: 0.3, nav_status: 1, stay_type: 'berth' }), 'anchored')
})

test('port call rows are newest first with name, country and duration', () => {
  const rows = portCallRows([
    { call_id: 'old', port_id: 'SEGOT', port_name: 'Gothenburg', port_country: 'SE', arrival_ts: ago(50 * H), departure_ts: ago(47 * H + 20 * 60_000) },
    { call_id: 'open', port_id: 'FIHEL', port_name: 'Helsinki', port_country: 'FI', arrival_ts: ago(2 * H), departure_ts: null },
    { call_id: 'bare', port_id: 'XXABC', arrival_ts: ago(10 * H), departure_ts: ago(9 * H) },
    { call_id: 'bad', port_id: 'XXBAD', arrival_ts: 'nonsense', departure_ts: null },
  ], now)
  assert.deepEqual(rows.map((row) => row.id), ['open', 'bare', 'old'])
  assert.deepEqual(rows[0], { id: 'open', port: 'Helsinki', terminal: '', country: 'FI', arrival: ago(2 * H), departure: null, duration: '2 h' })
  assert.equal(rows[1].port, 'XXABC')
  assert.equal(rows[1].country, '')
  assert.equal(rows[2].duration, '2 h 40 min')
})

test('a call at a terminal shows the main port with the terminal as detail', () => {
  const [row] = portCallRows([{ call_id: 'doel', port_id: 'UN:BEDEL', port_name: 'Doel', port_country: 'BE',
    parent_port_id: 'UN:BEANR', parent_port_name: 'Antwerpen', arrival_ts: ago(H), departure_ts: null }], now)
  assert.equal(row.port, 'Antwerpen')
  assert.equal(row.terminal, 'Doel')
  const [own] = portCallRows([{ call_id: 'anr', port_id: 'UN:BEANR', port_name: 'Antwerpen',
    parent_port_id: 'UN:BEANR', parent_port_name: 'Antwerpen', arrival_ts: ago(H), departure_ts: null }], now)
  assert.equal(own.terminal, '')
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
