import { repairText, type Leg } from "../utils/legs"
import { useEffect, useId, useState, type KeyboardEvent } from 'react'
import { useColourMode } from '../hooks/useColourMode'
import type { LiveVessel, TrackPoint, VesselDetail } from '../types/maritime'
import { lastSeenText, motion, motionLabel, vesselStatus } from '../utils/lastSeen'
import { portCallRows } from '../utils/portCalls'
import { badgeStyle, categoryLabel, shipColor } from '../utils/shipColors'
import BottomSheet from './BottomSheet'
import ClassGlyph from './ClassGlyph'
import LegsPanel from './LegsPanel'
import TrackWindowPicker from './TrackWindowPicker'
import { PRODUCT_NAME } from '../brand'
import { useT } from '../i18n'
import { DEFAULT_WINDOW, windowLabels, type TrackSummary, type TrackWindow } from '../utils/trackWindow'

const tabs = ['Specs', 'Emissions', 'Port Calls', 'Legs', 'Anomalies'] as const
const format = (value: string | number | null | undefined, unit = '') =>
  value === null || value === undefined || value === '' ? '—' : `${value}${unit}`

const round = (value: number | null | undefined) => value == null ? value : Math.round(value * 10) / 10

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

const callTime = (timestamp: string) =>
  new Date(timestamp).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).replace(',', '')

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
  repairedLegs?: Leg[]
  /** The cleaned track (stays at their centre), for the distance. */
  path?: TrackPoint[]
  trackWindow?: TrackWindow
  onTrackWindow?: (window: TrackWindow) => void
  /** Counted on the server for windows read from history; null for the 24 h track above. */
  trackSummary?: TrackSummary | null
  trackStatus?: string
  mobile: boolean
  /** Replay timestamps are historic, so wall-clock staleness does not apply. */
  replay?: boolean
  onClose: () => void
}

export default function VesselDrawer({
  vessel, detail, detailStatus, track, repairedLegs = [], path = track, trackWindow = DEFAULT_WINDOW, onTrackWindow, trackSummary = null,
  trackStatus = '', mobile, replay = false, onClose,
}: Props) {
  const t = useT()
  const [tab, setTab] = useState<(typeof tabs)[number]>('Specs')
  const { mode, palette } = useColourMode()
  const ids = useId()
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  const tabKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + step + tabs.length) % tabs.length
    if (!step && event.key !== 'Home' && event.key !== 'End') return
    event.preventDefault()
    setTab(tabs[next])
    document.getElementById(`${ids}-tab-${next}`)?.focus()
  }
  const latest = detail?.latest_position
  const estimate = vessel.emissions_basis !== undefined ? vessel : detail?.emissions?.live_estimate
  const annualReports = detail?.emissions?.verified_mrv ?? []
  const category = detail?.vessel_category || vessel.category || 'Other'
  const name = detail?.name || vessel.name || `MMSI ${vessel.mmsi}`
  const flag = vessel.flag_iso2 ?? detail?.flag_iso2
  const glecClass = vessel.glec_vessel_class ?? detail?.glec_vessel_class

  const state = motion({ sog: vessel.sog, nav_status: vessel.nav_status ?? latest?.nav_status, port_state: vessel.port_state,
    stay_type: vessel.stay_type })
  const lastReport = replay ? undefined : latest?.ts ?? vessel.ts
  const status = replay ? state
    : vesselStatus(lastReport, state, now, !detail && detailStatus.startsWith('Loading'))
  const stale = status === 'stale'
  const lastSeen = lastReport ? lastSeenText(lastReport, now, t) : ''
  const sog = vessel.sog ?? latest?.sog_knots
  const cog = vessel.cog ?? latest?.cog_deg
  const dimensions = detail?.length_m && detail?.beam_m
    ? `${metric(detail.length_m)}×${metric(detail.beam_m)} m` : '—'
  const stats = trackSummary ? trackSummary.positions > 0 && trackSummary.first_ts && trackSummary.last_ts && {
    positions: trackSummary.positions, first: trackSummary.first_ts, last: trackSummary.last_ts,
    distance: trackSummary.positions > 1 ? trackSummary.distance_km : null,
  } : track.length > 0 && {
    positions: track.length, first: track[0][2], last: track[track.length - 1][2],
    distance: path.length > 1 ? trackDistance(path) : null,
  }
  const windowText = trackWindow.kind === 'custom'
    ? `${formatTime(trackWindow.from)} – ${formatTime(trackWindow.to)}` : t(windowLabels[trackWindow.kind])
  const tiles: [string, string][] = [
    [t('SOG'), sog == null ? '—' : `${metric(sog)} kn`],
    [t('COG'), cog == null ? '—' : `${Math.round(cog)}°`],
    [t('Draught'), detail?.draught_m == null ? '—' : `${metric(detail.draught_m)} m`],
    [t('Size'), dimensions],
  ]
  const body = (
    <>
      <div className="inspector-heading">
        <div className="min-w-0">
          <h2 className="truncate">{flag && <span className="mr-1.5 rounded bg-sunken px-1 text-xs font-medium">{flag}</span>}{name}</h2>
          <p className="mt-0.5 font-mono text-xs tabular-nums text-ink-2">
            MMSI {vessel.mmsi}{(detail?.imo ?? vessel.imo) ? ` · IMO ${detail?.imo ?? vessel.imo}` : ''}
          </p>
          {lastSeen && !stale && <p className="text-xs text-ink-2" title={latest?.ts}>{lastSeen}</p>}
        </div>
        {status !== 'pending' && (
          <span className="mt-1 flex-none rounded-full px-2 py-0.5 text-xs font-medium"
            style={badgeStyle(stale ? palette.warn : state === 'underway' ? palette.ok : palette.moored)}>
            {stale ? lastSeen : t(motionLabel[state])}
          </span>
        )}
        <button type="button" className="close" aria-label={t('Close vessel details')} onClick={onClose}>×</button>
      </div>
      <div className="vessel-tags">
        <span style={{ color: `rgb(${shipColor(category, mode).join(' ')})` }}>
          <ClassGlyph category={category} color={shipColor(category, mode)} size={14} />{t(categoryLabel(category))}
        </span>
        {glecClass && <span>{glecClass.replaceAll('_', ' ')}</span>}
        {(vessel.sanctioned || detail?.sanctioned) && (
          <span className="sanctioned" style={{ ...badgeStyle(palette.alert), borderColor: `rgb(${palette.alert.join(' ')} / 0.6)` }}>
            <span aria-hidden="true">⚠</span> {t('Sanctioned')}
          </span>
        )}
        {annualReports.length > 0 && <span>{t('Verified EU MRV')}</span>}
      </div>
      <dl className="mx-4 mb-3 grid grid-cols-2 gap-1.5 min-[420px]:grid-cols-4" aria-label={t('Telemetry')}>
        {tiles.map(([key, value]) => (
          <div key={key} className="min-w-0 rounded-lg border border-line bg-surface px-2 py-1.5">
            <dt className="text-[11px] uppercase tracking-wide text-ink-2">{key}</dt>
            <dd className="truncate font-mono text-xs font-semibold tabular-nums text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="drawer-tabs" role="tablist" aria-label={t('Vessel sections')}>
        {tabs.map((name, index) => (
          <button type="button" key={name} role="tab" id={`${ids}-tab-${index}`} aria-selected={tab === name}
            aria-controls={`${ids}-panel`} tabIndex={tab === name ? 0 : -1} onClick={() => setTab(name)}
            onKeyDown={(event) => tabKey(event, index)}>{t(name)}</button>
        ))}
      </div>
      <div className={`inspector-body ${mobile ? '' : 'min-h-0 flex-1 overflow-y-auto'}`}
        role="tabpanel" id={`${ids}-panel`} aria-labelledby={`${ids}-tab-${tabs.indexOf(tab)}`} tabIndex={0}>
        {detailStatus && <p role="status" className="muted">{t(detailStatus)}</p>}
        {stale && tab === 'Specs' && (
          <p className="mb-3 rounded-lg border border-line bg-surface px-3 py-2 text-xs text-ink" title={latest?.ts}>
            {lastSeen}. {t('The map shows its last known position, faded. Speed, course and status below come from that report.')}
          </p>
        )}
        {tab === 'Specs' && <Specs entries={[
          ['MMSI', String(vessel.mmsi)], ['IMO', format(detail?.imo ?? vessel.imo)],
          [t('Callsign'), format(detail?.callsign)], [t('Draught'), format(detail?.draught_m, ' m')],
          [t('Length'), format(detail?.length_m, ' m')], [t('Beam'), format(detail?.beam_m, ' m')],
          [t('SOG'), format(round(vessel.sog ?? latest?.sog_knots), ' kn')], [t('COG'), format(round(vessel.cog ?? latest?.cog_deg), '°')],
          [t('Heading'), format(round(vessel.heading ?? latest?.heading_deg), '°')], [t('Nav status'), format(latest?.nav_status)],
          [t('Destination'), format(latest?.destination)],
          [t('Port state'), format(vessel.port_state)],
          [t('Current port'), format(vessel.current_port_id)],
        ]} />}
        {tab === 'Specs' && detail && !replay && onTrackWindow && (
          <TrackWindowPicker value={trackWindow} onChange={onTrackWindow} />
        )}
        {tab === 'Specs' && detail && trackStatus && <p role="status" className="muted mt-3">{t(trackStatus)}</p>}
        {tab === 'Specs' && detail && !trackStatus && (stats ? (
          <div className="mt-3"><Specs entries={[
            [t('Track window'), windowText],
            [t('AIS positions'), stats.positions.toLocaleString()],
            [t('Observed distance'), stats.distance == null ? '—' : `${stats.distance.toFixed(1)} km`],
            [t('First position'), formatTime(stats.first)],
            [t('Latest position'), formatTime(stats.last)],
          ]} /></div>
        ) : trackSummary && <p className="muted mt-3">{t('No positions in this window.')}</p>)}
        {tab === 'Port Calls' && detail && (
          detail.port_calls.length ? (
            <>
              <div className="port-table" role="region" aria-label={t('Port calls, newest first')} tabIndex={0}>
                <table>
                  <thead><tr>
                    <th scope="col">{t('Port')}</th><th scope="col">{t('Arrived')}</th><th scope="col">{t('Departed')}</th><th scope="col">{t('Time')}</th>
                  </tr></thead>
                  <tbody>{portCallRows(detail.port_calls, now).map((row) => (
                    <tr key={row.id}>
                      <th scope="row">{row.port}
                        {row.terminal && <span className="block text-[11px] font-normal text-ink-3">{t('Terminal: {name}', { name: row.terminal })}</span>}
                        {row.country && <span className="ml-1 text-[11px] font-normal text-ink-3">{row.country}</span>}</th>
                      <td><time dateTime={row.arrival}>{callTime(row.arrival)}</time></td>
                      <td>{row.departure ? <time dateTime={row.departure}>{callTime(row.departure)}</time> : <strong className="font-semibold text-accent-text">{t('In port')}</strong>}</td>
                      <td>{row.duration}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <p className="muted mt-2 text-xs">{t('Calls within the history {name} has stored, so older calls may be missing.', { name: PRODUCT_NAME })}</p>
            </>
          ) : <p className="muted">{t('No port calls in the stored history window.')}</p>
        )}
        {tab === 'Emissions' && (
          <>
            {repairedLegs.length > 0 && <details open><summary>{t('Completed legs with missing AIS data')}</summary>{repairedLegs.map(leg => <p key={leg.voyage_id}>{leg.departed.slice(0,10)} · {repairText(leg, t)}</p>)}</details>}
            {estimate?.emissions_basis ? (
              <>
                <span className="inline-block rounded-full px-2 py-0.5 font-mono text-xs"
                  style={badgeStyle(estimate.emissions_basis === 'MRV_CALIBRATED' ? palette.ok : palette.info)}>
                  <span aria-hidden="true">{estimate.emissions_basis === 'MRV_CALIBRATED' ? '✓ ' : '≈ '}</span>
                  {estimate.emissions_basis}
                </span>
                <Specs entries={[
                  [t('Live TTW CO₂ (kg CO₂/hr)'), metric(estimate.live_ttw_kg_co2_hr)],
                  [t('Live TTW CO₂ (kg CO₂/nm)'), metric(estimate.live_ttw_kg_co2_nm, 3)],
                ]} />
              </>
            ) : <p className="muted">{t('No live TTW estimate available.')}</p>}
            {annualReports.length > 0 && (
              <div className="emissions-history">
                <table>
                  <caption>{t('Verified EU THETIS-MRV')}</caption>
                  <thead><tr>
                    <th scope="col">{t('Year')}</th><th scope="col">CO₂ (t)</th>
                    <th scope="col">CO₂e (t)</th><th scope="col">{t('EU ETS CO₂e (t)')}</th>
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
        {tab === 'Legs' && <LegsPanel mmsi={vessel.mmsi} replay={replay} />}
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
          ) : <p className="muted">{t('No anomalies recorded.')}</p>
        )}
      </div>
    </>
  )
  return mobile ? (
    <BottomSheet label={t('Vessel details')} snaps={[0.34, 0.6, 0.92]} onClose={onClose}>{body}</BottomSheet>
  ) : (
    <aside aria-label={t('Vessel details')}
      className="glass pointer-events-auto flex min-h-0 w-full flex-col overflow-hidden rounded-2xl">
      {body}
    </aside>
  )
}
