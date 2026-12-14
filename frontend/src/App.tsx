import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Map as MapLibreMap } from 'maplibre-gl'
import BottomSheet from './components/BottomSheet'
import MaritimeMap from './components/MaritimeMap'
import LayerControls, {
  CategoryLegend, LegendList, MapSettings, MobileToolbar, ZoomButtons, type MobilePanel,
} from './components/LayerControls'
import ReplayBar from './components/ReplayBar'
import RecognitionModal from './components/RecognitionModal'
import SearchBar from './components/SearchBar'
import VesselDrawer from './components/VesselDrawer'
import { basemaps, loadBasemap, seamarkAttribution, type BasemapId } from './utils/basemaps'
import { API_BASE_URL } from './config'
import { useColourMode } from './hooks/useColourMode'
import { useIsMobile } from './hooks/useMediaQuery'
import { useLiveVessels } from './hooks/useLiveVessels'
import { badgeStyle } from './utils/shipColors'
import { createVisibilityGate } from './utils/tabActivity'
import {
  validCoordinates, type Bbox, type Coordinates, type LiveVessel, type Port, type VesselDetail,
} from './types/maritime'

// The map chunk (MapLibre + deck.gl) loads after the HUD has painted.

export default function App() {
  const isMobile = useIsMobile()
  const { palette } = useColourMode()
  const [mobilePanel, setMobilePanel] = useState<MobilePanel>(null)
  const [bbox, setBbox] = useState<Bbox>([10, 52, 33, 66])
  const [categories, setCategories] = useState<string[]>([])
  const [basemap, setBasemap] = useState<BasemapId>(loadBasemap)
  const [seamarks, setSeamarks] = useState(() => loadBasemap() === 'chart')
  const [vectors, setVectors] = useState(true)
  const [grid, setGrid] = useState(false)
  const [map, setMap] = useState<MapLibreMap | null>(null)
  const [replayOpen, setReplayOpen] = useState(false)
  const [replayUi, setReplayUi] = useState({ available: false, active: false })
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
    setMobilePanel(null)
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
    const period = replayActive ? 2_000 : 30_000
    let timer: number | undefined
    const start = () => {
      void loadDetail()
      timer = window.setInterval(loadDetail, period)
    }
    const stop = () => {
      window.clearInterval(timer)
      timer = undefined
    }
    // Hidden tabs stop polling; returning refreshes immediately.
    const gate = createVisibilityGate(document, {
      onHidden: stop, onLongHidden: () => {}, onVisible: start,
    })
    if (!gate.isHidden()) start()
    return () => {
      gate.dispose()
      stop()
      controller.abort()
    }
  }, [selectedMmsi, replayActive])

  const snapshot = !replayActive && status === 'Snapshot Mode (R2)'
  const live = !replayActive && status === 'Live'
  const attribution = [...basemaps[basemap].attribution, ...(seamarks ? [seamarkAttribution] : [])]

  const layerProps = {
    basemap,
    onBasemap: (id: BasemapId) => {
      setBasemap(id)
      if (id === 'chart') setSeamarks(true)
    },
    seamarks, onSeamarks: setSeamarks, ports: showPorts, onPorts: setShowPorts,
    vectors, onVectors: setVectors, grid, onGrid: setGrid, portStatus,
  }
  const replayControls = { ...replayUi, open: replayOpen, toggle: () => setReplayOpen(!replayOpen) }
  const snapshotNotice = (
    <>
      <span role="status" className="rounded-full px-2 py-0.5 font-medium" style={badgeStyle(palette.warn)}>
        Snapshot Mode (R2)
      </span>
      <button type="button" className="rounded-full border border-white/25 px-2.5 py-0.5 text-slate-50 hover:bg-white/10 tap:min-h-[44px] tap:px-4"
        onClick={retryLive}>Retry Live</button>
    </>
  )
  const statusPill = (
    <div className="flex flex-none items-center gap-1.5 text-xs" aria-label="AIS feed status">
      {snapshot && !isMobile ? snapshotNotice : (
        <span role="status" className="flex items-center gap-1.5 rounded-full border border-white/15 px-2 py-0.5 text-slate-100">
          <span aria-hidden="true" className="size-2 rounded-full motion-safe:animate-pulse"
            style={{ backgroundColor: `rgb(${(live ? palette.ok : palette.warn).join(' ')})` }} />
          {replayActive ? 'Replay' : snapshot ? 'Snapshot' : status}
        </span>
      )}
      <span className="font-mono tabular-nums text-slate-200" title="Vessels in view">
        {vessels.length.toLocaleString()}<span className="sr-only"> vessels</span>
      </span>
    </div>
  )
  const drawerOpen = Boolean(selectedVessel || selectedPort)
  const portPanel = selectedPort && (
    <>
      <div className="inspector-heading">
        <h2>{selectedPort.name}</h2>
        {!isMobile && <button type="button" className="close" aria-label="Close port details"
          onClick={() => setSelection(null)}>×</button>}
      </div>
      <div className="vessel-tags">
        {selectedPort.unlocode && <span>{selectedPort.unlocode}</span>}
        <span>{selectedPort.country_code}</span>
      </div>
    </>
  )

  return (
    <main className="fixed inset-0 overflow-hidden">
        <MaritimeMap vessels={vessels} ports={showPorts ? ports : []}
          track={selectedVessel ? track : []} selectedMmsi={selectedMmsi}
          basemap={basemap} seamarks={seamarks} grid={grid} vectors={vectors}
          target={target} onViewport={setBbox} onVessel={select} onPort={select} onMap={setMap} />
      <header className={`glass dock-left dock-top fixed z-20 flex items-center gap-2 rounded-2xl p-2 max-md:right-[max(0.75rem,var(--sar))] md:w-[min(28rem,calc(100vw-1.5rem))] ${
        drawerOpen ? 'md:max-lg:w-[calc(100vw-26.5rem)]' : ''}`}>
        <h1 className="flex flex-none items-center gap-1.5 pl-1 text-sm font-bold tracking-tight text-white">
          <span aria-hidden="true" className="text-lg leading-none text-cyan-300">⌁</span>
          <span className="max-lg:sr-only">OpenSeaWatch</span>
        </h1>
        <SearchBar vessels={vessels} ports={ports} onSelect={(hit) => {
          select(hit)
          setTarget({ latitude: hit.latitude, longitude: hit.longitude })
        }} />
        {statusPill}
      </header>
      {/* Details follow the header in tab order so keyboard users reach them straight after search. */}
      {selectedVessel && <VesselDrawer key={selectedMmsi} vessel={selectedVessel} mobile={isMobile}
        detail={detail} detailStatus={detailStatus} track={track} onClose={() => setSelection(null)} />}
      {selectedPort && (isMobile ? (
        <BottomSheet label="Port details" snaps={[0.26]} onClose={() => setSelection(null)}>
          <div className="flex items-start">
            <div className="flex-1">{portPanel}</div>
            <button type="button" className="close mr-2 mt-2" aria-label="Close port details"
              onClick={() => setSelection(null)}>×</button>
          </div>
        </BottomSheet>
      ) : (
        <aside className="glass dock-right dock-top fixed z-20 w-[min(24rem,calc(100vw-1.5rem))] rounded-2xl" aria-label="Port details">
          {portPanel}
        </aside>
      ))}
      {isMobile ? (
        <>
          <div className="dock-right fixed top-[calc(max(0.75rem,var(--sat))+4.25rem)] z-10">
            <div className="glass rounded-xl"><ZoomButtons map={map} vertical /></div>
          </div>
          {!drawerOpen && (
            <MobileToolbar panel={mobilePanel} onPanel={setMobilePanel} filters={categories.length}
              onRecognize={() => setRecognitionOpen(true)} replay={replayControls} />
          )}
          {!drawerOpen && mobilePanel === 'legend' && (
            <BottomSheet label="Legend" title="Legend" snaps={[0.5]} onClose={() => setMobilePanel(null)}>
              <div className="px-3 pb-2">
                <LegendList categories={categories} onCategories={setCategories} />
              </div>
            </BottomSheet>
          )}
          {!drawerOpen && mobilePanel === 'layers' && (
            <BottomSheet label="Layers" title="Layers" snaps={[0.46]} onClose={() => setMobilePanel(null)}>
              <div className="flex flex-col gap-3 px-4 pb-2">
                <MapSettings {...layerProps} />
                <p className="text-xs leading-5 text-slate-300">
                  Map data:{' '}
                  {attribution.map(({ text, href }) => (
                    <a key={href} href={href} className="mr-2 underline">{text}</a>
                  ))}
                  <a href="https://developer.barentswatch.no/docs/AIS/live-ais-api/" className="underline">
                    Data delivered by BarentsWatch · Norwegian Coastal Administration
                  </a>
                </p>
              </div>
            </BottomSheet>
          )}
          {snapshot && (
            <div className="glass dock-left fixed top-[calc(max(0.75rem,var(--sat))+4.25rem)] z-10 flex items-center gap-1.5 rounded-2xl p-1.5 text-xs">
              {snapshotNotice}
            </div>
          )}
        </>
      ) : (
        <>
          <CategoryLegend categories={categories} onCategories={setCategories}
            onRecognize={() => setRecognitionOpen(true)} replay={replayControls} />
          <LayerControls map={map} {...layerProps} />
        </>
      )}
      <ReplayBar open={replayOpen} onVessels={displayReplay} onStatus={setReplayUi} />
      <p className="pointer-events-none fixed inset-x-0 bottom-1 z-10 hidden justify-center px-2 md:flex">
        <span className="glass pointer-events-auto max-w-full truncate rounded-full px-3 py-0.5 text-[11px] leading-4 text-slate-100">
          {attribution.map(({ text, href }) => (
            <a key={href} href={href} className="mr-2 hover:underline">{text}</a>
          ))}
          <a href="https://developer.barentswatch.no/docs/AIS/live-ais-api/" className="hover:underline">
            Data delivered by BarentsWatch · Norwegian Coastal Administration
          </a>
        </span>
      </p>
      {recognitionOpen && <RecognitionModal onClose={() => setRecognitionOpen(false)} />}
    </main>
  )
}
