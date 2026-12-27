import { useEffect, useState } from 'react'
import { API_BASE_URL } from '../config'

export type Variant = 'cleared' | 'all'

export interface Source { key: string; name: string; licence: string; cleared_for_commercial_use: boolean; credit: string }
export interface WindowInfo { id: string; kind?: string; start: string; end: string }

export interface Header {
  window: WindowInfo
  variant: Variant
  sources: Source[]
  licence_notice: string | null
  not_for_commercial_reuse: boolean
  built_at: string
  data_through: string | null
  method_version: number
  /** Legs the method run left on the version before, because their positions stayed unreadable. */
  legs_on_previous_method?: number
  min_ships_per_cell: number
}

export interface Meta {
  windows: WindowInfo[]
  variants: Variant[]
  default_variant: Variant
  heat_cell_deg: number[]
  heat_windows: string[]
  retention: { raw_positions_days: number; cleaned_positions_days: number }
  licence_notice: string | null
  built_at: string
  data_through: string | null
  method_version: number
  /** Legs the method run left on the version before, because their positions stayed unreadable. */
  legs_on_previous_method?: number
  min_ships_per_cell: number
}

export type Row = Record<string, number | string | null>

export interface Summary extends Header { summary: Row | null; suppressed_cells: Record<string, number> }
export interface Lane extends Row { lane_a: string; lane_b: string; a_name: string; b_name: string; legs: number; ships: number }
export interface Lanes extends Header { lanes: Lane[] }
export interface PortRow extends Row { main_port_id: string; name: string; calls: number; ships: number }
export interface Ports extends Header {
  ports: (PortRow & { classes: { vessel_class: string; calls: number; ships: number }[];
    terminal_list: { port_id: string; name: string; calls: number; ships: number; link: string | null }[] })[]
  waiting_rule: { max_hours_before_arrival: number; max_distance_km: number }
}
export interface Fleet extends Header {
  available_classes: string[]
  class: { key: string; ships: number }[]
  length_band: { key: string; ships: number }[]
  flag: { key: string; ships: number }[]
  speed_profile: { vessel_class: string; bins: { knots: number; hours: number }[] }[]
}
export interface Emissions extends Header {
  by_class: Row[]
  intensity: Row[]
  mrv_transport_work: Row[]
  ports_in_port_co2: Row[]
  bands: Record<string, unknown>
}
export interface Daily { variant: Variant; days: Row[]; built_at: string }
export interface Coverage {
  window: WindowInfo
  by_source: { source: string; days: number; positions: number }[]
  cells_5deg: { lat: number; lon: number; positions: number; max_daily_ships: number; full_track_feed: boolean }[]
  calls_from: string | null
  sources: Source[]
  built_at: string
}
export interface Heatmap {
  window: WindowInfo
  variant: Variant
  cell_deg: number
  columns: string[]
  cells: [number, number, number, number, number, number][]
  suppressed_cells: number
  sources: Source[]
  licence_notice: string | null
  built_at: string
  method_version: number
}
export interface Methods {
  method_version: number
  co2_per_tonne_fuel: Record<string, number>
  sfc_g_kwh: { auxiliary: Record<string, number>; boiler: Record<string, number> }
  low_sulphur_berth_countries: string[]
  phases: Record<string, string>
  bands: Record<string, unknown>
  classes: {
    class: string; table17_type: string; main_engine_kw: number; reference_length_m: number
    service_knots: number; main_sfoc_g_kwh: number; modelled_in_port: boolean
    size_bins: { below_length_m: number | null; table17_bin: string; boiler_kw: Record<string, number>; auxiliary_kw: Record<string, number> }[]
  }[]
  references: string[]
}

export function analysisUrl(path: string, params: Record<string, string | number | undefined> = {}): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) if (value !== undefined) query.set(key, String(value))
  const search = query.toString()
  return `${API_BASE_URL}/api/analysis/${path}${search ? `?${search}` : ''}`
}

export type Loaded<T> = { data: T | null; error: string | null; loading: boolean }

/** Fetch one analysis endpoint; refetches when the URL changes and ignores stale answers. */
export function useAnalysis<T>(url: string | null): Loaded<T> {
  const [state, setState] = useState<(Loaded<T> & { url: string }) | null>(null)
  useEffect(() => {
    if (!url) return
    const controller = new AbortController()
    fetch(url, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(response.status === 503 ? 'not_built' : `HTTP ${response.status}`)
        return response.json() as Promise<T>
      })
      .then((data) => setState({ url, data, error: null, loading: false }))
      .catch((error: Error) => {
        if (error.name !== 'AbortError') setState({ url, data: null, error: error.message, loading: false })
      })
    return () => controller.abort()
  }, [url])
  return state?.url === url ? state : { data: null, error: null, loading: Boolean(url) }
}
