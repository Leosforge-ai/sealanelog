import type { TrackPoint } from "../types/maritime"
import { durationText } from './portCalls'

export interface LegPort {
  port_id: string
  unlocode: string | null
  name: string | null
  country_code: string | null
}

export interface Leg {
  repaired?: boolean
  gap_fill?: string
  filled_km?: number
  filled_share?: number
  segments?: Repair[]
  voyage_id: string
  /** 'shift': moved between overlapping port areas without leaving them; labelled with the bigger port. */
  kind: 'voyage' | 'round_trip' | 'shift'
  /** 'parent_port': between two terminals of one main port. */
  shift_decided_by: 'positions' | 'distance' | 'parent_port' | null
  from: LegPort
  to: LegPort
  /** The port of the port call itself, when the label is the bigger port it was merged into. */
  from_original: LegPort | null
  to_original: LegPort | null
  departed: string
  arrived: string
  elapsed_s: number
  sailed_nm: number
  ttw_t_co2: number | null
  ttw_kg_co2_per_nm: number | null
  basis: 'EU_THETIS_MRV' | 'AIS_PHYSICS' | string
  mrv_reporting_year: number | null
  ais_coverage_pct: number | null
}

export interface UnderWay {
  from: LegPort
  from_original: LegPort | null
  departed: string
  destination_declared: string | null
  eta_declared: string | null
}

export interface LegsResponse {
  legs: Leg[]
  under_way: UnderWay | null
}

type Translate = (text: string, params?: Record<string, string | number>) => string
const english: Translate = (text, params) => text.replace(/\{(\w+)\}/g, (match, name) => String(params?.[name] ?? match))

/** "FIHEL Helsinki"; the name alone for a World Port Index port without a UN/LOCODE. */
export const portLabel = (port: LegPort | null | undefined) =>
  port ? [port.unlocode, port.name ?? port.port_id].filter(Boolean).join(' ') : '—'

/** "14 Dec 08:24", always in UTC. */
export const utcTime = (timestamp: string) => {
  const time = Date.parse(timestamp)
  return Number.isFinite(time)
    ? new Date(time).toLocaleString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).replace(',', '')
    : '—'
}

export const elapsedText = (seconds: number) => durationText(seconds * 1000)

const fixed = (value: number | null | undefined, digits: number) =>
  value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits })

export const nmText = (value: number) => fixed(value, 1)
export const tonnesText = (value: number | null) => fixed(value, 2)
export const intensityText = (value: number | null) => fixed(value, value != null && Math.abs(value) < 10 ? 1 : 0)
export const coverageText = (value: number | null) => value == null ? '—' : `${Math.round(value * 100)}%`

export function basisText(leg: Pick<Leg, 'basis' | 'mrv_reporting_year'>, t: Translate = english) {
  if (leg.basis === 'EU_THETIS_MRV') {
    return leg.mrv_reporting_year ? t('MRV-calibrated {year}', { year: leg.mrv_reporting_year }) : t('MRV-calibrated')
  }
  return leg.basis === 'AIS_PHYSICS' ? t('AIS model') : leg.basis
}

export const kindText: Record<Leg['kind'], string> = {
  voyage: 'Voyage',
  round_trip: 'Round trip',
  shift: 'Shift in port',
}

const CSV_COLUMNS = [
  'voyage_id', 'kind', 'from_unlocode', 'from_name', 'from_original', 'departed_utc', 'arrived_utc',
  'to_unlocode', 'to_name', 'to_original', 'elapsed_hours', 'sailed_nm', 'ttw_t_co2', 'ttw_kg_co2_per_nm',
  'basis', 'mrv_reporting_year', 'ais_coverage_pct', 'shift_decided_by', 'gap_fill', 'filled_km', 'filled_share', 'destination_declared', 'eta_declared',
]

const cell = (value: unknown) => {
  if (value == null) return ''
  const text = String(value)
  return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

/** Every leg, plus the one under way, as CSV: UTC ISO times, dot decimals, unrounded values. */
export function legsCsv({ legs, under_way }: LegsResponse): string {
  const rows: unknown[][] = []
  if (under_way) {
    rows.push(['', 'under_way', under_way.from.unlocode, under_way.from.name, under_way.from_original?.port_id,
      under_way.departed, '', '', '', '', '', '', '', '', '', '', '', '', '', '', '', under_way.destination_declared, under_way.eta_declared])
  }
  for (const leg of legs) {
    rows.push([leg.voyage_id, leg.kind, leg.from.unlocode, leg.from.name, leg.from_original?.port_id, leg.departed,
      leg.arrived, leg.to.unlocode, leg.to.name, leg.to_original?.port_id, (leg.elapsed_s / 3600).toFixed(3),
      leg.sailed_nm, leg.ttw_t_co2, leg.ttw_kg_co2_per_nm, leg.basis, leg.mrv_reporting_year, leg.ais_coverage_pct,
      leg.shift_decided_by, leg.gap_fill, leg.filled_km, leg.filled_share, '', ''])
  }
  return [CSV_COLUMNS, ...rows].map((row) => row.map(cell).join(',')).join('\r\n') + '\r\n'
}

export interface Repair {
  start: string
  end: string
  path: [number, number][]
}

/** Plain words, not colour alone: the leg's route was repaired because AIS positions were missing. */
export function repairText(leg: Pick<Leg, 'gap_fill' | 'filled_km' | 'filled_share'>, t: Translate = english) {
  const rejected = t('Gap not repaired. AIS positions were missing, so distance and CO₂ still use the straight line across this gap.')
  if (leg.gap_fill === 'not_repaired') return rejected
  const repaired = t('Route repaired because AIS positions were missing: {km} km ({share}) of this leg is an estimated sea route. Distance and CO₂ include it.', {
    km: fixed(leg.filled_km ?? 0, 1), share: `${fixed((leg.filled_share ?? 0) * 100, 1)}%`,
  })
  return leg.gap_fill === 'mixed' ? `${repaired} ${rejected}` : repaired
}

/** Only stored repairs wholly inside this window may interrupt the observed line. Real positions
 * always win: an estimate is drawn only between two consecutive real positions at its exact start
 * and end times, it starts and ends at those real positions, and the solid line keeps them. */
/** How far a displayed real position may lie from an estimate's stored start or end time. */
const ANCHOR_MS = 2 * 60 * 1000

export function splitTrack(track: TrackPoint[], repairs: Repair[]) {
  const times = track.map(p => Date.parse(p[2]))
  const gaps = repairs.flatMap(g => {
    const from = Date.parse(g.start), to = Date.parse(g.end)
    // The displayed track is thinned, so the fix an estimate starts at may be replaced by a
    // real position seconds before it. Anchor to the last real position within ANCHOR_MS of
    // the start; the next real position must be the end, so none lies inside the estimate.
    let i = -1
    times.forEach((time, k) => { if (Math.abs(time - from) <= ANCHOR_MS) i = k })
    if (i < 0 || i + 1 >= times.length || Math.abs(times[i + 1] - to) > ANCHOR_MS || g.path.length < 2) return []
    const path: [number, number][] = [[track[i][0], track[i][1]], ...g.path.slice(1, -1), [track[i + 1][0], track[i + 1][1]]]
    return [{ ...g, path, from, to, index: i }]
  }).sort((a, b) => a.index - b.index)
    .filter((g, k, all) => k === 0 || g.index !== all[k - 1].index)
  const observed: TrackPoint[][] = []
  let begin = 0
  for (const gap of gaps) {
    observed.push(track.slice(begin, gap.index + 1))
    begin = gap.index + 1
  }
  observed.push(track.slice(begin))
  return { observed, gaps }
}
