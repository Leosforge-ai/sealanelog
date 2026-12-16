// A vessel whose last AIS report is older than this is shown by its last-seen age, not as Underway or Berthed,
// and drawn faded without a course vector. The server stops sending it after 24 h (7 days when stationary).
export const STALE_AFTER_MS = 3 * 60 * 60 * 1000

// AIS navigational status 1 (at anchor) and 5 (moored) are believed below this speed: a ship swinging round
// its anchor reports 1 to 1.5 knots. Faster, the status was left unchanged after leaving.
export const HELD_MAX_SOG = 2
export const STOPPED_MAX_SOG = 0.5

export type Motion = 'anchored' | 'berthed' | 'stopped' | 'underway'
export type VesselStatus = 'pending' | 'stale' | Motion

interface Reported {
  sog: number | null | undefined
  nav_status?: number | null
  port_state?: string | null
  stay_type?: string | null
}

/**
 * What the vessel is doing: the reported status, then the stay it is in (the Silver stay rules, run live),
 * then the port detection and the speed. 'stopped' is slow with nothing to say where.
 */
export function motion({ sog, nav_status, port_state, stay_type }: Reported): Motion {
  const held = sog == null || sog < HELD_MAX_SOG
  if (nav_status === 1 && held) return 'anchored'
  if (nav_status === 5 && held) return 'berthed'
  if (stay_type === 'anchorage') return 'anchored'
  if (stay_type === 'berth') return 'berthed'
  if (port_state === 'BERTHED' && held) return 'berthed'
  if (sog != null && sog <= STOPPED_MAX_SOG) return 'stopped'
  return 'underway'
}

export function ageMs(timestamp: string | null | undefined, now: number): number | null {
  const time = timestamp ? Date.parse(timestamp) : NaN
  return Number.isFinite(time) ? Math.max(0, now - time) : null
}

export function isStale(timestamp: string | null | undefined, now: number): boolean {
  const age = ageMs(timestamp, now)
  return age !== null && age > STALE_AFTER_MS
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
export function vesselStatus(lastReport: string | null | undefined, state: Motion, now: number, pending: boolean): VesselStatus {
  if (pending) return 'pending'
  return isStale(lastReport, now) ? 'stale' : state
}

export const motionLabel: Record<Motion, string> = {
  anchored: 'At anchor',
  berthed: 'Berthed',
  stopped: 'Stopped',
  underway: 'Underway',
}
