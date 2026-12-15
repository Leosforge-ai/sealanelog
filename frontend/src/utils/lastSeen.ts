// A vessel whose last AIS report is older than this is shown by its last-seen age, not as Underway or Berthed.
export const STALE_AFTER_MS = 3 * 60 * 60 * 1000

export type VesselStatus = 'pending' | 'stale' | 'berthed' | 'underway'

export function ageMs(timestamp: string | null | undefined, now: number): number | null {
  const time = timestamp ? Date.parse(timestamp) : NaN
  return Number.isFinite(time) ? Math.max(0, now - time) : null
}

type Translate = (text: string, params?: Record<string, string | number>) => string
const english: Translate = (text, params) => text.replace(/\{(\w+)\}/g, (match, name) => String(params?.[name] ?? match))

/** "just now", "12 min ago", "21 h ago", "3 d ago"; `t` translates the English wording. */
export function lastSeenText(timestamp: string | null | undefined, now: number, t: Translate = english): string {
  const age = ageMs(timestamp, now)
  if (age === null) return t('Last seen unknown')
  const minutes = Math.floor(age / 60_000)
  if (minutes < 1) return t('Last seen just now')
  if (minutes < 60) return t('Last seen {n} min ago', { n: minutes })
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return t('Last seen {n} h ago', { n: hours })
  return t('Last seen {n} d ago', { n: Math.floor(hours / 24) })
}

/**
 * The label for the drawer badge. Until the detail response says when the vessel last reported
 * ('pending'), no status is claimed; an unknown report time falls back to the live state.
 */
export function vesselStatus(lastReport: string | null | undefined, berthed: boolean, now: number, pending: boolean): VesselStatus {
  if (pending) return 'pending'
  const age = ageMs(lastReport, now)
  if (age !== null && age > STALE_AFTER_MS) return 'stale'
  return berthed ? 'berthed' : 'underway'
}
