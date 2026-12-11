import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import LayerControls from './components/LayerControls'
import MaritimeMap from './components/MaritimeMap'
import ReplayBar from './components/ReplayBar'
import RecognitionModal from './components/RecognitionModal'
import SearchBar from './components/SearchBar'
import VesselDrawer from './components/VesselDrawer'
import { API_BASE_URL } from './config'
import { useLiveVessels } from './hooks/useLiveVessels'
import {
  validCoordinates, type Bbox, type Coordinates, type LiveVessel, type Port, type VesselDetail,
} from './types/maritime'

export default function App() {
  const [bbox, setBbox] = useState<Bbox>([10, 52, 33, 66])
  const [categories, setCategories] = useState<string[]>([])
  const [seamarks, setSeamarks] = useState(false)
  const [showPorts, setShowPorts] = useState(true)
  const [ports, setPorts] = useState<Port[]>([])
  const [portStatus, setPortStatus] = useState('')
  const [target, setTarget] = useState<Coordinates | null>(null)
  const [recognitionOpen, setRecognitionOpen] = useState(false)
  const [selection, setSelection] = useState<LiveVessel | Port | null>(null)
  const [detailRequest, setDetailRequest] = useState<{
    mmsi: number
    replay: boolean
    data: VesselDetail | null
    status: string
  }>()
  const { vessels: liveVessels, status, retryLive } = useLiveVessels(bbox, categories)
  const [replayVessels, setReplayVessels] = useState<LiveVessel[] | null>(null)
  const replayActive = replayVessels !== null
  const vessels = replayVessels?.filter((vessel) => !categories.length
    || (vessel.category && categories.includes(vessel.category))) ?? liveVessels
  const selectedMmsi = selection && 'mmsi' in selection ? selection.mmsi : undefined
  const selectedVessel = selection && 'mmsi' in selection
    ? vessels.find(({ mmsi }) => mmsi === selectedMmsi) ?? selection : null
  const selectedPort = selection && 'port_id' in selection ? selection : null
  const request = detailRequest?.mmsi === selectedMmsi && detailRequest?.replay === replayActive
    ? detailRequest : undefined
  const detail = request?.data ?? null
  const detailStatus = request?.status ?? 'Loading vessel details…'
  const track = useMemo(() => (detail?.track ?? []).filter(([longitude, latitude, timestamp]) =>
    validCoordinates({ longitude, latitude }) && Number.isFinite(Date.parse(timestamp))), [detail])

  const select = useCallback((hit: LiveVessel | Port) => {
    setSelection(hit)
  }, [])

  const centeredReplay = useRef(false)
  const displayReplay = useCallback((points: LiveVessel[] | null) => {
    setReplayVessels(points)
    if (!points) {
      if (centeredReplay.current) setSelection(null)
      centeredReplay.current = false
    } else if (points.length && !centeredReplay.current) {
      const { latitude, longitude } = points[0]
      setTarget({ latitude, longitude })
      setSelection(null)
      centeredReplay.current = true
    }
  }, [])

  const portBbox = bbox.join(',')
  useEffect(() => {
    if (!showPorts) return
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/ports?bbox=${portBbox}&limit=500`, { signal })
        if (!response.ok) throw new Error(String(response.status))
        const data = await response.json()
        if (!Array.isArray(data)) throw new Error('Expected port list')
        setPorts(data.filter(validCoordinates))
        setPortStatus('')
      } catch {
        if (controller.signal.aborted) return
        setPorts([])
        setPortStatus('Port data unavailable.')
      }
    }, 220)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [portBbox, showPorts])

  useEffect(() => {
    if (!selectedMmsi) return
    const mmsi = selectedMmsi
    const controller = new AbortController()
    async function loadDetail() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
        const response = await fetch(`${API_BASE_URL}/api/vessels/${mmsi}${replayActive ? '?replay=true' : ''}`, { signal })
        if (!response.ok) throw new Error(String(response.status))
        const result: VesselDetail = await response.json()
        if (result.mmsi !== mmsi || !Array.isArray(result.track) || !Array.isArray(result.port_calls)
          || !Array.isArray(result.anomalies)) {
          throw new Error('Expected vessel details')
        }
        if (controller.signal.aborted) return
        setDetailRequest({ mmsi, replay: replayActive, data: result, status: '' })
      } catch {
        if (!controller.signal.aborted) setDetailRequest({ mmsi, replay: replayActive, data: null, status: 'Vessel details unavailable.' })
      }
    }
    void loadDetail()
    const timer = window.setInterval(loadDetail, replayActive ? 2_000 : 30_000)
    return () => {
      window.clearInterval(timer)
      controller.abort()
    }
  }, [selectedMmsi, replayActive])

  return (
    <main className="workspace">
      <MaritimeMap vessels={vessels} ports={showPorts ? ports : []}
        track={selectedVessel ? track : []} selectedMmsi={selectedMmsi}
        seamarks={seamarks} target={target} onViewport={setBbox} onVessel={select} onPort={select} />
      <section className="map-tools panel" aria-label="Map controls">
        <h1><span className="brand-mark" aria-hidden="true">⌁</span> OpenSeaWatch</h1>
        <SearchBar vessels={vessels} ports={ports} onSelect={(hit) => {
          select(hit)
          setTarget({ latitude: hit.latitude, longitude: hit.longitude })
        }} />
        <LayerControls categories={categories} onCategories={setCategories}
          seamarks={seamarks} onSeamarks={setSeamarks}
          ports={showPorts} onPorts={setShowPorts} portStatus={portStatus} />
      </section>
      {selectedVessel && <VesselDrawer key={selectedMmsi} vessel={selectedVessel}
        detail={detail} detailStatus={detailStatus} track={track} onClose={() => setSelection(null)} />}
      {selectedPort && (
        <aside className="inspector panel" aria-label="Port details">
          <div className="inspector-heading">
            <h2>{selectedPort.name}</h2>
            <button type="button" className="close" aria-label="Close port details"
              onClick={() => setSelection(null)}>×</button>
          </div>
          <div className="vessel-tags">
            {selectedPort.unlocode && <span>{selectedPort.unlocode}</span>}
            <span>{selectedPort.country_code}</span>
          </div>
        </aside>
      )}
      <footer className="feed-status panel" aria-label="AIS feed status">
        <span className={`dot ${!replayActive && status === 'Live' ? 'live' : 'offline'}`} />
        <span role="status">{replayActive ? 'Replay' : status}</span>
        <span className="count">{vessels.length.toLocaleString()} vessels{
          replayActive ? ' in replay' : status === 'Snapshot Mode (R2)' ? ' in snapshot' : ' in view'
        }</span>
        {!replayActive && status === 'Snapshot Mode (R2)'
          && <button type="button" className="pill" onClick={retryLive}>Retry Live</button>}
        <a href="https://developer.barentswatch.no/docs/AIS/live-ais-api/">
          Data delivered by BarentsWatch · Norwegian Coastal Administration
        </a>
        <ReplayBar onVessels={displayReplay} />
        <button type="button" className="pill" onClick={() => setRecognitionOpen(true)}>
          Recognize vessel
        </button>
      </footer>
      {recognitionOpen && <RecognitionModal onClose={() => setRecognitionOpen(false)} />}
    </main>
  )
}
