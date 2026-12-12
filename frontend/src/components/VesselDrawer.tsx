import { useState } from 'react'
import type { LiveVessel, TrackPoint, VesselDetail } from '../types/maritime'

const tabs = ['Specs', 'Emissions', 'Port Calls', 'Anomalies'] as const
const format = (value: string | number | null | undefined, unit = '') =>
  value === null || value === undefined || value === '' ? '—' : `${value}${unit}`

const metric = (value: number | null | undefined, digits = 1) =>
  value == null ? '—' : value.toLocaleString(undefined, { maximumFractionDigits: digits })

function trackDistance(track: TrackPoint[]) {
  const radians = (degrees: number) => degrees * Math.PI / 180
  let distance = 0
  for (let i = 1; i < track.length; i++) {
    const [lon, lat] = track[i]
    const [previousLon, previousLat] = track[i - 1]
    const haversine = Math.sin(radians(lat - previousLat) / 2) ** 2
      + Math.cos(radians(lat)) * Math.cos(radians(previousLat)) * Math.sin(radians(lon - previousLon) / 2) ** 2
    distance += 6371 * 2 * Math.asin(Math.sqrt(Math.min(1, haversine)))
  }
  return distance
}

function formatTime(timestamp: string) {
  return new Date(timestamp).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function Specs({ entries }: { entries: [string, string][] }) {
  return (
    <dl className="specs">
      {entries.map(([key, value]) => (
        <div key={key}><dt>{key}</dt><dd className="tabular-nums">{value}</dd></div>
      ))}
    </dl>
  )
}

interface Props {
  vessel: LiveVessel
  detail: VesselDetail | null
  detailStatus: string
  track: TrackPoint[]
  onClose: () => void
}

export default function VesselDrawer({ vessel, detail, detailStatus, track, onClose }: Props) {
  const [tab, setTab] = useState<(typeof tabs)[number]>('Specs')
  const latest = detail?.latest_position
  const estimate = vessel.emissions_basis !== undefined ? vessel : detail?.emissions?.live_estimate
  const annualReports = detail?.emissions?.verified_mrv ?? []
  const category = detail?.vessel_category || vessel.category || 'Other'
  const name = detail?.name || vessel.name || `MMSI ${vessel.mmsi}`
  const flag = vessel.flag_iso2 ?? detail?.flag_iso2
  const glecClass = vessel.glec_vessel_class ?? detail?.glec_vessel_class

  const berthed = vessel.port_state === 'BERTHED' || (vessel.sog != null && vessel.sog <= 0.5)
  const sog = vessel.sog ?? latest?.sog_knots
  const cog = vessel.cog ?? latest?.cog_deg
  const dimensions = detail?.length_m && detail?.beam_m
    ? `${metric(detail.length_m)}×${metric(detail.beam_m)} m` : '—'
  const tiles: [string, string][] = [
    ['SOG', sog == null ? '—' : `${metric(sog)} kn`],
    ['COG', cog == null ? '—' : `${Math.round(cog)}°`],
    ['Draught', detail?.draught_m == null ? '—' : `${metric(detail.draught_m)} m`],
    ['Dimensions', dimensions],
  ]
  return (
    <aside aria-label="Vessel details"
      className="glass fixed inset-x-3 bottom-44 top-auto z-20 flex max-h-[60dvh] flex-col overflow-hidden rounded-2xl sm:inset-x-auto sm:right-3 sm:top-3 sm:max-h-none sm:w-full sm:max-w-md">
      <div className="inspector-heading">
        <div className="min-w-0">
          <h2 className="truncate">{flag && <span className="mr-1.5 rounded bg-white/10 px-1 text-xs font-medium">{flag}</span>}{name}</h2>
          <p className="mt-0.5 font-mono text-[11px] tabular-nums text-slate-400">
            MMSI {vessel.mmsi}{(detail?.imo ?? vessel.imo) ? ` · IMO ${detail?.imo ?? vessel.imo}` : ''}
          </p>
        </div>
        <span className={`mt-1 flex-none rounded-full px-2 py-0.5 text-[11px] font-medium ${
          berthed ? 'bg-slate-400/20 text-slate-200' : 'bg-emerald-400/15 text-emerald-300'}`}>
          {berthed ? 'Berthed' : 'Underway'}
        </span>
        <button type="button" className="close" aria-label="Close vessel details" onClick={onClose}>×</button>
      </div>
      <div className="vessel-tags">
        <span>{category}</span>
        {glecClass && <span>{glecClass.replaceAll('_', ' ')}</span>}
        {(vessel.sanctioned || detail?.sanctioned) && <span className="sanctioned">Sanctioned</span>}
        {annualReports.length > 0 && <span>Verified EU MRV</span>}
      </div>
      <dl className="mx-4 mb-3 grid grid-cols-4 gap-1.5" aria-label="Telemetry">
        {tiles.map(([key, value]) => (
          <div key={key} className="min-w-0 rounded-lg border border-white/10 bg-white/5 px-2 py-1.5">
            <dt className="text-[10px] uppercase tracking-wide text-slate-400">{key}</dt>
            <dd className="truncate font-mono text-xs font-semibold tabular-nums text-slate-100">{value}</dd>
          </div>
        ))}
      </dl>
      <nav className="drawer-tabs" aria-label="Vessel sections">
        {tabs.map((name) => (
          <button type="button" key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>{name}</button>
        ))}
      </nav>
      <div className="inspector-body min-h-0 flex-1 overflow-y-auto">
        {detailStatus && <p role="status" className="muted">{detailStatus}</p>}
        {tab === 'Specs' && <Specs entries={[
          ['MMSI', String(vessel.mmsi)], ['IMO', format(detail?.imo ?? vessel.imo)],
          ['Callsign', format(detail?.callsign)], ['Draught', format(detail?.draught_m, ' m')],
          ['Length', format(detail?.length_m, ' m')], ['Beam', format(detail?.beam_m, ' m')],
          ['SOG', format(vessel.sog ?? latest?.sog_knots, ' kn')], ['COG', format(vessel.cog ?? latest?.cog_deg, '°')],
          ['Heading', format(vessel.heading ?? latest?.heading_deg, '°')], ['Nav status', format(latest?.nav_status)],
          ['Destination', format(latest?.destination)],
          ['Port state', format(vessel.port_state)],
          ['Current port', format(vessel.current_port_id)],
        ]} />}
        {tab === 'Specs' && detail && track.length > 0 && (
          <Specs entries={[
            ['Track window', 'Last 24 hours'],
            ['AIS positions', String(track.length)],
            ['Observed distance', track.length > 1 ? `${trackDistance(track).toFixed(1)} km` : '—'],
            ['First position', formatTime(track[0][2])],
            ['Latest position', formatTime(track[track.length - 1][2])],
          ]} />
        )}
        {tab === 'Port Calls' && detail && (
          detail.port_calls.length ? (
            <ul className="port-calls">
              {detail.port_calls.map((call) => (
                <li key={call.call_id}>
                  <strong>{call.port_id}</strong>
                  <span>Arrival {formatTime(call.arrival_ts)}</span>
                  <span>{call.departure_ts ? `Departure ${formatTime(call.departure_ts)}` : 'Currently in port'}</span>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No port calls recorded.</p>
        )}
        {tab === 'Emissions' && (
          <>
            {estimate?.emissions_basis ? (
              <>
                <span className={`inline-block rounded-full px-2 py-0.5 font-mono text-[11px] ${
                  estimate.emissions_basis === 'MRV_CALIBRATED'
                    ? 'bg-emerald-400/15 text-emerald-300' : 'bg-sky-400/15 text-sky-300'}`}>
                  {estimate.emissions_basis}
                </span>
                <Specs entries={[
                  ['Live TTW CO₂ (kg CO₂/hr)', metric(estimate.live_ttw_kg_co2_hr)],
                  ['Live TTW CO₂ (kg CO₂/nm)', metric(estimate.live_ttw_kg_co2_nm, 3)],
                ]} />
              </>
            ) : <p className="muted">No live TTW estimate available.</p>}
            {annualReports.length > 0 && (
              <div className="emissions-history">
                <table>
                  <caption>Verified EU THETIS-MRV</caption>
                  <thead><tr>
                    <th scope="col">Year</th><th scope="col">CO₂ (t)</th>
                    <th scope="col">CO₂e (t)</th><th scope="col">EU ETS CO₂e (t)</th>
                    <th scope="col">CO₂ (kg/nm)</th>
                  </tr></thead>
                  <tbody>{annualReports.map((report) => (
                    <tr key={report.reporting_year}>
                      <th scope="row">{report.reporting_year}</th>
                      <td>{metric(report.total_co2_tonnes)}</td>
                      <td>{metric(report.total_co2eq_tonnes)}</td>
                      <td>{metric(report.ets_scope_co2eq_tonnes)}</td>
                      <td>{metric(report.ttw_kg_co2_per_nm)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </>
        )}
        {tab === 'Anomalies' && detail && (
          detail.anomalies.length ? (
            <ul className="port-calls">
              {detail.anomalies.map((event) => (
                <li key={event.event_id}>
                  <strong>{event.event_type.replaceAll('_', ' ')}</strong>
                  <span>{event.severity} · {formatTime(event.detected_ts)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No anomalies recorded.</p>
        )}
      </div>
    </aside>
  )
}
