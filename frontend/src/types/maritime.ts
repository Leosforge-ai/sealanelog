export type Bbox = [west: number, south: number, east: number, north: number]

export interface Coordinates {
  latitude: number
  longitude: number
}

export function validCoordinates(point: Coordinates): boolean {
  return Number.isFinite(point.latitude) && Math.abs(point.latitude) <= 90
    && Number.isFinite(point.longitude) && Math.abs(point.longitude) <= 180
}

export interface LiveVessel extends Coordinates {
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

export interface Port extends Coordinates {
  port_id: string
  name: string
  unlocode: string | null
  country_code: string
}

export type TrackPoint = [longitude: number, latitude: number, ts: string, sog: number | null]

export interface VesselDetail {
  mmsi: number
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
    arrival_ts: string
    departure_ts: string | null
  }[]
  anomalies: {
    event_id: string
    event_type: string
    severity: string
    detected_ts: string
  }[]
  emissions?: { verified_mrv?: unknown[] }
}
