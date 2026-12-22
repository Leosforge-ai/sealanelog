import type { TrackPoint } from '../types/maritime'

/** The time window of the track in the vessel panel. 24 h comes with the vessel details from the
 * live store; longer windows and custom ranges are read from history, at most the last 30 days. */
export type TrackWindow =
  | { kind: '24h' | '7d' | '30d' }
  | { kind: 'custom'; from: string; to: string }

export type TrackWindowKind = TrackWindow['kind']

export const MAX_WINDOW_MS = 30 * 24 * 3_600_000
export const DEFAULT_WINDOW: TrackWindow = { kind: '24h' }
export const windowKinds: TrackWindowKind[] = ['24h', '7d', '30d', 'custom']
export const windowChoices: Record<TrackWindowKind, string> = { '24h': '24h', '7d': '7d', '30d': '30d', custom: 'Custom' }
export const windowLabels: Record<Exclude<TrackWindowKind, 'custom'>, string> = {
  '24h': 'Last 24 hours', '7d': 'Last 7 days', '30d': 'Last 30 days',
}
const presetHours = { '7d': 168, '30d': 720 } as const

/** Summary of the track in a history window, as `/api/vessels/{mmsi}/history` returns it. */
export interface TrackSummary {
  positions: number
  first_ts: string | null
  last_ts: string | null
  distance_km: number
}

/** `/api/vessels/{mmsi}/history`: the summary and the cleaned, simplified track of a window. */
export interface HistoryTrack extends TrackSummary {
  mmsi: number
  from: string
  to: string
  cleaned_track: TrackPoint[]
}

/** Query string for `/api/vessels/{mmsi}/history`, or null for the 24 h default. */
export function historyQuery(window: TrackWindow): string | null {
  if (window.kind === '24h') return null
  if (window.kind === 'custom') return new URLSearchParams({ from: window.from, to: window.to }).toString()
  return `hours=${presetHours[window.kind]}`
}

/** Why a custom range cannot be used (English text for `t`), or null when it can. */
export function customRangeError(from: number, to: number, now: number): string | null {
  if (!Number.isFinite(from) || !Number.isFinite(to)) return 'Choose a start and an end.'
  // A start in the minute 30 days ago passes; the API trims it to exactly 30 days.
  if (from < now - MAX_WINDOW_MS - 60_000) return 'The start must be within the last 30 days.'
  if (to > now) return 'The end must not be in the future.'
  if (to <= from) return 'The end must be after the start.'
  return null
}

const pad = (value: number) => String(value).padStart(2, '0')

/** A time as the value of an `<input type="datetime-local">`, in the browser's time zone. */
export function toLocalInput(ms: number): string {
  const date = new Date(ms)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** The time a `datetime-local` value names in the browser's time zone (NaN if empty or invalid). */
export const fromLocalInput = (value: string) => value ? new Date(value).getTime() : NaN

/** A custom window from two `datetime-local` values, or the reason it is refused. */
export function customWindow(fromValue: string, toValue: string, now: number): TrackWindow | string {
  const from = fromLocalInput(fromValue)
  let to = fromLocalInput(toValue)
  // The inputs have minute precision: an end in the current minute is now.
  if (to > now && to - now < 60_000) to = now
  const error = customRangeError(from, to, now)
  return error ?? { kind: 'custom', from: new Date(from).toISOString(), to: new Date(to).toISOString() }
}
