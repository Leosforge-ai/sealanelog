import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { build } from 'esbuild'

// legs.ts imports portCalls.ts, so bundle it instead of transforming one file.
const { outputFiles } = await build({
  entryPoints: [new URL('../src/utils/legs.ts', import.meta.url).pathname], bundle: true, format: 'esm', write: false,
})
const legs = await import('data:text/javascript;base64,' + Buffer.from(outputFiles[0].text).toString('base64'))

const port = (unlocode, name) => ({ port_id: unlocode ? `UN:${unlocode}` : 'WPI:1', unlocode, name, country_code: 'FI' })
const leg = {
  voyage_id: 'a>b', kind: 'shift', shift_decided_by: 'positions', from: port('BEANR', 'Antwerpen'),
  to: port('BEANR', 'Antwerpen'), from_original: port('BEKOU', 'Kallo, "Beveren"'), to_original: null,
  departed: '2026-12-14T08:24:15Z', arrived: '2026-12-14T11:32:14Z', elapsed_s: 11279, sailed_nm: 3.871,
  ttw_t_co2: 0.4123, ttw_kg_co2_per_nm: 106.5, basis: 'EU_THETIS_MRV', mrv_reporting_year: 2025, ais_coverage_pct: 0.954,
}

test('ports read as UN/LOCODE and name, times in UTC, values rounded for reading', () => {
  assert.equal(legs.portLabel(leg.from), 'BEANR Antwerpen')
  assert.equal(legs.portLabel(port(null, 'Smallport')), 'Smallport')
  assert.equal(legs.utcTime(leg.departed), '14 Dec 08:24')
  assert.equal(legs.elapsedText(leg.elapsed_s), '3 h 8 min')
  assert.equal(legs.nmText(leg.sailed_nm), '3.9')
  assert.equal(legs.tonnesText(leg.ttw_t_co2), '0.41')
  assert.equal(legs.intensityText(106.5), '107')
  assert.equal(legs.intensityText(7.25), '7.3')
  assert.equal(legs.coverageText(leg.ais_coverage_pct), '95%')
  assert.equal(legs.basisText(leg), 'MRV-calibrated 2025')
  assert.equal(legs.basisText({ basis: 'AIS_PHYSICS', mrv_reporting_year: null }), 'AIS model')
})

test('the CSV keeps every leg unrounded, the original port and the leg under way', () => {
  const csv = legs.legsCsv({ legs: [leg], under_way: {
    from: port('BEANR', 'Antwerpen'), from_original: null, departed: '2026-12-15T09:00:00Z',
    destination_declared: 'NLRTM', eta_declared: '12-16 04:00' } })
  const [header, underWay, row] = csv.trimEnd().split('\r\n')
  assert.match(header, /^voyage_id,kind,from_unlocode,.*,ttw_t_co2,ttw_kg_co2_per_nm,basis,/)
  assert.match(underWay, /^,under_way,BEANR,Antwerpen,,2026-12-15T09:00:00Z,.*NLRTM,12-16 04:00$/)
  assert.ok(row.startsWith('a>b,shift,BEANR,Antwerpen,UN:BEKOU,2026-12-14T08:24:15Z,2026-12-14T11:32:14Z,'))
  assert.ok(row.includes(',3.133,3.871,0.4123,106.5,EU_THETIS_MRV,2025,0.954,positions,'))
  const quoted = legs.legsCsv({ legs: [{ ...leg, from: port('X', 'Kallo, "Beveren"') }], under_way: null })
  assert.ok(quoted.includes(',X,"Kallo, ""Beveren""",'))  // commas and quotes are escaped
})

test('the vessel panel has a Legs tab', async () => {
  const source = await readFile(new URL('../src/components/VesselDrawer.tsx', import.meta.url), 'utf8')
  assert.match(source, /'Port Calls', 'Legs', 'Anomalies'/)
})

test('only completed gaps get a dashed path and the solid line stops at both ends', () => {
  const times = [1, 2, 3, 4].map(hour => `2026-12-19T0${hour}:00:00Z`)
  const track = times.map((ts, i) => [8 + i, 54, ts, null])
  const gap = { start: times[1], end: times[2], path: [[9, 54], [10, 58], [10, 54]] }
  const split = legs.splitTrack(track, [gap])
  assert.deepEqual(split.observed, [track.slice(0, 2), track.slice(2)])
  assert.deepEqual(split.gaps[0].path, gap.path)
  assert.deepEqual(legs.splitTrack(track, []).observed, [track])
  assert.deepEqual(legs.splitTrack(track.slice(2), [gap]).gaps, [])
  assert.match(legs.repairText({filled_km: 122, filled_share: 0.6}), /^Route repaired because AIS positions were missing: 122\.0 km \(60\.0%\).*Distance and CO₂ include it/)
})

test('real positions always win over an estimate', () => {
  const times = [1, 2, 3, 4].map(hour => `2026-12-19T0${hour}:00:00Z`)
  const track = times.map((ts, i) => [8 + i, 54, ts, null])
  // A stored estimate from 01:00 to 04:00 would hide the real positions at 02:00 and 03:00.
  const gap = { start: times[0], end: times[3], path: [[8, 54], [9, 56], [11, 54]] }
  const split = legs.splitTrack(track, [gap])
  assert.deepEqual(split.gaps, [])
  assert.deepEqual(split.observed, [track])
})

test('an estimate starts and ends at the real positions, which the solid line keeps', () => {
  const times = [1, 2, 3, 4].map(hour => `2026-12-19T0${hour}:00:00Z`)
  const track = times.map((ts, i) => [8 + i, 54 + i / 100, ts, null])
  // The stored estimate was built from slightly different coordinates than the track shows now.
  const gap = { start: times[1], end: times[2], path: [[9.01, 53.99], [10, 58], [10.02, 54.05]] }
  const split = legs.splitTrack(track, [gap])
  assert.deepEqual(split.observed, [track.slice(0, 2), track.slice(2)])
  assert.deepEqual(split.gaps[0].path, [[track[1][0], track[1][1]], [10, 58], [track[2][0], track[2][1]]])
  // No real position at the stored start time: the estimate cannot be anchored and is not drawn.
  assert.deepEqual(legs.splitTrack(track, [{ ...gap, start: '2026-12-19T01:30:00Z' }]).gaps, [])
})

test('an estimate anchors to the thinned track a few seconds from its stored ends', () => {
  // Live SICILIA, 26 December: the estimate starts at 11:54:55, the shown track has 11:54:48.
  const track = [
    [1.7555, 39.0273, '2026-12-26T11:54:13Z', 20], [1.7518, 39.0256, '2026-12-26T11:54:48Z', 20],
    [0.8496, 38.9774, '2026-12-26T15:50:13Z', 20], [0.8464, 38.9787, '2026-12-26T15:50:43Z', 20],
  ]
  const gap = { start: '2026-12-26T11:54:55Z', end: '2026-12-26T15:50:13Z', path: [[1.751, 39.025], [1.541, 39.129], [0.8496, 38.9774]] }
  const split = legs.splitTrack(track, [gap])
  assert.deepEqual(split.gaps[0].path, [[1.7518, 39.0256], [1.541, 39.129], [0.8496, 38.9774]])
  assert.deepEqual(split.observed, [track.slice(0, 2), track.slice(2)])
  // A real position inside the estimate: real positions win, no dashes.
  const inside = [...track.slice(0, 2), [1.3, 39.14, '2026-12-26T13:54:00Z', 18], ...track.slice(2)]
  assert.deepEqual(legs.splitTrack(inside, [gap]).gaps, [])
})

test('the real track is drawn above the estimate and the estimate key is not under the legend', async () => {
  const source = await readFile(new URL('../src/components/MaritimeMap.tsx', import.meta.url), 'utf8')
  assert.ok(source.indexOf("id: 'estimated-route'") < source.indexOf("id: 'vessel-track-glow'"))
  const key = source.slice(source.indexOf("t('Estimated sea route through missing AIS data')") - 400)
  assert.doesNotMatch(key.slice(0, 400), /bottom-/)
})

test('rejected gaps disclose the unchanged distance, including on mixed legs', () => {
  const rejected = legs.repairText({ gap_fill: 'not_repaired' })
  assert.match(rejected, /^Gap not repaired.*straight line/)
  assert.doesNotMatch(rejected, /Route repaired/)
  assert.match(legs.repairText({ gap_fill: 'mixed', filled_km: 15, filled_share: 0.3 }),
    /Route repaired.*15\.0 km.*Gap not repaired/)
})
