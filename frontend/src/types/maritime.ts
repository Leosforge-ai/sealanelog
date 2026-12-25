export type Bbox = [west: number, south: number, east: number, north: number]

export interface Coordinates {
  latitude: number
  longitude: number
}

export function validCoordinates(point: Coordinates): boolean {
  return Number.isFinite(point.latitude) && Math.abs(point.latitude) <= 90
    && Number.isFinite(point.longitude) && Math.abs(point.longitude) <= 180
}

interface LiveEmissions {
  live_ttw_kg_co2_hr: number | null
  live_ttw_kg_co2_nm: number | null
  emissions_basis: 'AIS_PHYSICS' | 'MRV_CALIBRATED' | null
}

export interface LiveVessel extends Coordinates, Partial<LiveEmissions> {
  mmsi: number
  imo: number | null
  name: string | null
  category: string | null
  flag_iso2: string | null
  glec_vessel_class: string | null
  port_state: 'UNDERWAY' | 'APPROACHING' | 'BERTHED'
  current_port_id: string | null
  sog: number | null
  cog: number | null
  heading: number | null
  /** AIS navigational status of the last report (1 at anchor, 5 moored). */
  nav_status?: number | null
  /** Time of the last report, ISO 8601. */
  ts?: string
  /** The stay the vessel is in now (Silver stay rules, run live); its centre is where the map draws it. */
  stay_type?: 'berth' | 'anchorage' | null
  stay_latitude?: number | null
  stay_longitude?: number | null
  destination?: string | null
  sanctioned: boolean
}

export interface VesselSummary extends Omit<LiveVessel, keyof Coordinates> {
  lat: number
  lon: number
}

export interface LiveFrame {
  type: 'snapshot' | 'delta'
  upserts: LiveVessel[]
  removed: number[]
}

/** A port value filled in from AIS berth stays rather than taken from UN/LOCODE or WPI. */
export interface PortInference extends Coordinates {
  kind: 'reference' | 'terminal'
  zone: string
  radius_m: number
  registry_latitude: number | null
  registry_longitude: number | null
  stays: number
  ships: number
  first_day: string
  last_day: string
}

export interface Port extends Coordinates {
  port_id: string
  name: string
  unlocode: string | null
  country_code: string
  inferred?: PortInference[]
  /** The main port a terminal-level port belongs to: 'hand' links are checked, 'inferred' are not registry data. */
  parent_port_id?: string | null
  parent_name?: string | null
  parent_link?: 'hand' | 'inferred' | null
  terminal_count?: number
}

export type TrackPoint = [longitude: number, latitude: number, ts: string, sog: number | null]

export interface VesselDetail {
  mmsi: number
  /** The 24 h track with jumps dropped and each stay at its centre. */
  cleaned_track?: TrackPoint[]
  imo: number | null
  name: string | null
  callsign: string | null
  flag_iso2: string | null
  vessel_category: string | null
  glec_vessel_class: string | null
  sanctioned: boolean
  length_m: number | null
  beam_m: number | null
  draught_m: number | null
  latest_position: {
    ts?: string
    sog_knots: number | null
    cog_deg: number | null
    heading_deg: number | null
    nav_status: number | null
    destination: string | null
  } | null
  track: TrackPoint[]
  port_calls: {
    call_id: string
    port_id: string
    port_name?: string | null
    port_country?: string | null
    arrival_ts: string
    departure_ts: string | null
  }[]
  anomalies: {
    event_id: string
    event_type: string
    severity: string
    detected_ts: string
  }[]
  emissions?: {
    live_estimate: LiveEmissions | null
    verified_mrv: {
      reporting_year: number
      total_co2_tonnes: number | null
      total_co2eq_tonnes: number | null
      ets_scope_co2eq_tonnes: number | null
      ttw_kg_co2_per_nm: number | null
    }[]
  }
}
