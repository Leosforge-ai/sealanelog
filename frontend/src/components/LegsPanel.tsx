import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL } from '../config'
import { useT } from '../i18n'
import {
  repairText, basisText, coverageText, elapsedText, intensityText, kindText, legsCsv, nmText, portLabel, tonnesText, utcTime,
  type Leg, type LegsResponse, type UnderWay,
} from '../utils/legs'

interface Props {
  mmsi: number
  replay: boolean
}

function download(mmsi: number, data: LegsResponse) {
  const url = URL.createObjectURL(new Blob([legsCsv(data)], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `sealanelog-legs-${mmsi}.csv`
  link.click()
  URL.revokeObjectURL(url)
}

function Merged({ leg }: { leg: Leg }) {
  const t = useT()
  const notes = [
    leg.from_original && t('{port} counted as {group}', { port: portLabel(leg.from_original), group: portLabel(leg.from) }),
    leg.to_original && t('{port} counted as {group}', { port: portLabel(leg.to_original), group: portLabel(leg.to) }),
  ].filter(Boolean)
  return notes.length ? <span className="block text-[11px] text-ink-3">{notes.join(' · ')}</span> : null
}

function UnderWayCard({ trip }: { trip: UnderWay }) {
  const t = useT()
  return (
    <li className="leg-card">
      <p className="font-semibold text-ink">{portLabel(trip.from)} → {trip.destination_declared || '…'}</p>
      <p>{t('Under way since {time} UTC', { time: utcTime(trip.departed) })}</p>
      <p className="text-ink-3">
        {trip.destination_declared || trip.eta_declared
          ? t('Destination and ETA as typed by the crew: {destination}, {eta}', {
            destination: trip.destination_declared || '—', eta: trip.eta_declared || '—' })
          : t('No destination declared.')}
        {' '}{t('Distance and CO₂ follow on arrival.')}
      </p>
    </li>
  )
}

function LegCard({ leg }: { leg: Leg }) {
  const t = useT()
  return (
    <li className="leg-card">
      <p className="flex items-start justify-between gap-2 font-semibold text-ink">
        <span>{portLabel(leg.from)} → {portLabel(leg.to)}</span>
        {leg.kind !== 'voyage' && <span className="leg-kind">{t(kindText[leg.kind])}</span>}
      </p>
      <Merged leg={leg} />
      <p className="tabular-nums">{utcTime(leg.departed)} → {utcTime(leg.arrived)} UTC · {elapsedText(leg.elapsed_s)}</p>
      <p className="tabular-nums">
        {nmText(leg.sailed_nm)} nm · <strong>{tonnesText(leg.ttw_t_co2)} t</strong> {t('TTW CO₂')} · {intensityText(leg.ttw_kg_co2_per_nm)} kg CO₂/nm
        {leg.gap_fill && <strong className="block">{repairText(leg, t)}</strong>}
      </p>
      <p className="text-ink-3">{basisText(leg, t)} · {t('AIS coverage {value}', { value: coverageText(leg.ais_coverage_pct) })}</p>
    </li>
  )
}

function LegsTable({ mmsi, data, onClose }: { mmsi: number; data: LegsResponse; onClose: () => void }) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  const headers = [t('From'), t('Departed (UTC)'), t('Arrived (UTC)'), t('To'), t('Time'), t('Sailed (nm)'),
    t('TTW CO₂ (t)'), t('Intensity (kg CO₂/nm)'), t('Basis'), t('AIS coverage'), t('Type')]
  return (
    <dialog ref={dialog} className="legs-dialog glass rounded-2xl text-ink" aria-labelledby="legs-title"
      onCancel={(event) => { event.preventDefault(); onClose() }}>
      <div className="inspector-heading">
        <h2 id="legs-title">{t('Legs between port calls')} · MMSI {mmsi}</h2>
        <button type="button" className="pill" onClick={() => download(mmsi, data)}>{t('Download CSV')}</button>
        <button type="button" className="close" aria-label={t('Close')} onClick={onClose}>×</button>
      </div>
      <div className="port-table legs-table" role="region" aria-label={t('Legs between port calls')} tabIndex={0}>
        <table>
          <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
          <tbody>
            {data.under_way && (
              <tr>
                <th scope="row">{portLabel(data.under_way.from)}</th>
                <td>{utcTime(data.under_way.departed)}</td><td>—</td>
                <td>{data.under_way.destination_declared ? `${data.under_way.destination_declared} (${t('declared')})` : '—'}</td>
                <td colSpan={6}>{t('Under way. Distance and CO₂ follow on arrival.')}</td>
                <td>{t('Under way')}</td>
              </tr>
            )}
            {data.legs.map((leg) => (
              <tr key={leg.voyage_id}>
                <th scope="row">{portLabel(leg.from)}<Merged leg={leg} /></th>
                <td>{utcTime(leg.departed)}</td>
                <td>{utcTime(leg.arrived)}</td>
                <td>{portLabel(leg.to)}</td>
                <td>{elapsedText(leg.elapsed_s)}</td>
                <td className="num">{nmText(leg.sailed_nm)}</td>
                <td className="num">{tonnesText(leg.ttw_t_co2)}{leg.repaired && <strong> · {t('Route repaired')}</strong>}{(leg.gap_fill === 'not_repaired' || leg.gap_fill === 'mixed') && <strong> · {t('Gap not repaired')}</strong>}</td>
                <td className="num">{intensityText(leg.ttw_kg_co2_per_nm)}</td>
                <td>{basisText(leg, t)}</td>
                <td className="num">{coverageText(leg.ais_coverage_pct)}</td>
                <td>{t(kindText[leg.kind])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted mt-2 px-4 pb-4 text-xs">{t('Times are actual, from AIS, in UTC. Distance is what the ship sailed according to AIS; with low coverage it and the CO₂ are lower bounds. CO₂ is tank-to-wheel only.')}</p>
    </dialog>
  )
}

export default function LegsPanel({ mmsi, replay }: Props) {
  const t = useT()
  const [data, setData] = useState<LegsResponse | null>(null)
  const [status, setStatus] = useState('Loading legs…')
  const [table, setTable] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    fetch(`${API_BASE_URL}/api/vessels/${mmsi}/legs${replay ? '?replay=true' : ''}`, { signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error(); return response.json() })
      .then((body: LegsResponse) => {
        if (!Array.isArray(body.legs)) throw new Error()
        setData(body)
        setStatus('')
      })
      .catch(() => { if (!controller.signal.aborted) setStatus('Legs unavailable.') })
    return () => controller.abort()
  }, [mmsi, replay])

  if (!data) return <p role="status" className="muted">{t(status)}</p>
  if (!data.legs.length && !data.under_way) return <p className="muted">{t('No legs between port calls in the stored history.')}</p>
  return (
    <>
      <div className="mb-2 flex flex-wrap gap-2">
        <button type="button" className="pill" onClick={() => setTable(true)}>{t('Open as table')}</button>
        <button type="button" className="pill" onClick={() => download(mmsi, data)}>{t('Download CSV')}</button>
      </div>
      <ul className="legs" aria-label={t('Legs between port calls, newest first')}>
        {data.under_way && <UnderWayCard trip={data.under_way} />}
        {data.legs.map((leg) => <LegCard key={leg.voyage_id} leg={leg} />)}
      </ul>
      <p className="muted mt-2 text-xs">{t('Legs since 1 December 2026. A shift is a move between overlapping port areas that never left them; it is shown under the bigger port and keeps its own distance and CO₂.')}</p>
      {table && <LegsTable mmsi={mmsi} data={data} onClose={() => setTable(false)} />}
    </>
  )
}
