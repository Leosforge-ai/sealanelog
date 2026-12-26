import type { Leg, LegsResponse } from "./utils/legs"
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Map as MapLibreMap } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { logos } from './assets/logos'
import { useTheme } from './hooks/useTheme'
import BottomSheet from './components/BottomSheet'
import MaritimeMap from './components/MaritimeMap'
import LegalLinks from './components/LegalLinks'
import LayerControls, {
  CategoryLegend, DocsLink, LegendList, MapSettings, MobileToolbar, ZoomButtons, type MobilePanel,
} from './components/LayerControls'
import ReplayBar from './components/ReplayBar'
import RecognitionModal from './components/RecognitionModal'
import SearchBar from './components/SearchBar'
import VesselDrawer from './components/VesselDrawer'
import PortInferences from './components/PortInferences'
import { basemaps, loadBasemap, saveBasemap, seamarkAttribution, type BasemapId } from './utils/basemaps'
import { API_BASE_URL, RECOGNITION_OFFERED } from './config'
import { useColourMode } from './hooks/useColourMode'
import { useCompactDock, useIsMobile } from './hooks/useMediaQuery'
import { useLiveVessels } from './hooks/useLiveVessels'
import { badgeStyle } from './utils/shipColors'
import { PRODUCT_NAME } from './brand'
import { useT } from './i18n'
import { dockIsCollapsed } from './utils/routes'
import { createVisibilityGate } from './utils/tabActivity'
import { DEFAULT_WINDOW, historyQuery, type HistoryTrack, type TrackWindow } from './utils/trackWindow'
import {
  validCoordinates, type Bbox, type Coordinates, type LiveVessel, type Port, type TrackPoint, type VesselDetail,
} from './types/maritime'

// The map chunk (MapLibre + deck.gl) loads after the HUD has painted.

const validTrack = (points: TrackPoint[] | undefined) => (points ?? []).filter(([longitude, latitude, timestamp]) =>
  validCoordinates({ longitude, latitude }) && Number.isFinite(Date.parse(timestamp)))

export default function App() {
  const t = useT()
  const isMobile = useIsMobile()
  const compactDock = useCompactDock()
  const { palette } = useColourMode()
  const { theme } = useTheme()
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
  // null = automatic: folded while a drawer is open on touch screens and short windows.
  const [dockChoice, setDockChoice] = useState<boolean | null>(null)
  const [selection, setSelection] = useState<LiveVessel | Port | null>(null)
  const [detailRequest, setDetailRequest] = useState<{
    mmsi: number
    replay: boolean
    data: VesselDetail | null
    status: string
  }>()
  const [windowChoice, setWindowChoice] = useState<{ mmsi: number, window: TrackWindow }>()
  const [historyRequest, setHistoryRequest] = useState<{
    mmsi: number
    query: string
    data: HistoryTrack | null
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
  // A vessel found by search may no longer be streamed (unheard too long): draw it at its last known position.
  const mapVessels = useMemo(() => selectedVessel && !vessels.some(({ mmsi }) => mmsi === selectedVessel.mmsi)
    ? [...vessels, selectedVessel] : vessels, [vessels, selectedVessel])
  const request = detailRequest?.mmsi === selectedMmsi && detailRequest?.replay === replayActive
    ? detailRequest : undefined
  const detail = request?.data ?? null
  const detailStatus = request?.status ?? 'Loading vessel details…'
  const [repairData, setRepairData] = useState<{mmsi: number, legs: Leg[]}>()
  useEffect(() => {
    if (!selectedMmsi || replayActive) return
    const controller = new AbortController()
    fetch(`${API_BASE_URL}/api/vessels/${selectedMmsi}/legs`, {signal: controller.signal})
      .then(response => response.json())
      .then((body: LegsResponse) => setRepairData({mmsi: selectedMmsi, legs: body.legs.filter(l => l.repaired)}))
      .catch(() => { if (!controller.signal.aborted) setRepairData(undefined) })
    return () => controller.abort()
  }, [selectedMmsi, replayActive])
  const repairedLegs = !replayActive && repairData && repairData.mmsi === selectedMmsi ? repairData.legs : []
  const track = useMemo(() => validTrack(detail?.track), [detail])
  // Each vessel opens on the 24 h track; longer windows come from history (not during replay).
  const trackWindow = !replayActive && windowChoice && windowChoice.mmsi === selectedMmsi ? windowChoice.window : DEFAULT_WINDOW
  const historyParams = historyQuery(trackWindow)
  const history = historyParams && historyRequest && historyRequest.mmsi === selectedMmsi && historyRequest.query === historyParams
    ? historyRequest : undefined
  // The map and the distance use the cleaned track: a ship swinging at anchor draws no path.
  const path = useMemo(() => historyParams ? validTrack(history?.data?.cleaned_track)
    : detail?.cleaned_track ? validTrack(detail.cleaned_track) : track, [historyParams, history, detail, track])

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

  useEffect(() => {
    if (!selectedMmsi || !historyParams) return
    const mmsi = selectedMmsi
    const query = historyParams
    const controller = new AbortController()
    async function loadHistory() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20_000)])
        const response = await fetch(`${API_BASE_URL}/api/vessels/${mmsi}/history?${query}`, { signal })
        if (!response.ok) throw new Error(String(response.status))
        const result: HistoryTrack = await response.json()
        if (result.mmsi !== mmsi || !Array.isArray(result.cleaned_track) || typeof result.positions !== 'number') {
          throw new Error('Expected a vessel track')
        }
        if (!controller.signal.aborted) setHistoryRequest({ mmsi, query, data: result, status: '' })
      } catch {
        if (!controller.signal.aborted) setHistoryRequest({ mmsi, query, data: null, status: 'Track unavailable.' })
      }
    }
    // A preset ends now and is refreshed every minute; a custom range is fixed.
    const live = query.startsWith('hours=')
    let timer: number | undefined
    let requested = false
    const start = () => {
      if (requested && !live) return
      requested = true
      void loadHistory()
      if (live) timer = window.setInterval(loadHistory, 60_000)
    }
    const stop = () => {
      window.clearInterval(timer)
      timer = undefined
    }
    const gate = createVisibilityGate(document, {
      onHidden: stop, onLongHidden: () => {}, onVisible: start,
    })
    if (!gate.isHidden()) start()
    return () => {
      gate.dispose()
      stop()
      controller.abort()
    }
  }, [selectedMmsi, historyParams])

  const snapshot = !replayActive && status === 'Snapshot Mode (R2)'
  const live = !replayActive && status === 'Live'
  const attribution = [...basemaps[basemap].attribution, ...(seamarks ? [seamarkAttribution] : [])]
  // Credits the data licences require wherever the data is shown.
  const dataCredits = [
    {
      text: t('Data delivered by BarentsWatch · Norwegian Coastal Administration'),
      href: 'https://developer.barentswatch.no/docs/AIS/live-ais-api/',
    },
    {
      text: t('Hong Kong port calls: Marine Department, HKSAR Government, via DATA.GOV.HK'),
      href: 'https://data.gov.hk/en-data/dataset/hk-md-mardep-vessel-arrivals-and-departures',
    },
  ]

  const layerProps = {
    basemap,
    onBasemap: (id: BasemapId) => {
      saveBasemap(id)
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
        {t('Snapshot Mode (R2)')}
      </span>
      <button type="button" className="rounded-full border border-line-strong px-2.5 py-0.5 text-ink hover:bg-sunken tap:min-h-[44px] tap:px-4"
        onClick={retryLive}>{t('Retry Live')}</button>
    </>
  )
  const statusPill = (
    <div className="flex flex-none items-center gap-1.5 text-xs" aria-label={t('AIS feed status')}>
      {snapshot && !isMobile ? snapshotNotice : (
        <span role="status" className="flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-ink">
          <span aria-hidden="true" className="size-2 rounded-full motion-safe:animate-pulse"
            style={{ backgroundColor: `rgb(${(live ? palette.ok : palette.warn).join(' ')})` }} />
          {replayActive ? t('Replay') : snapshot ? t('Snapshot') : t(status)}
        </span>
      )}
      <span className="font-mono tabular-nums text-ink" title={t('Vessels in view')}>
        {vessels.length.toLocaleString()}<span className="sr-only"> {t('vessels')}</span>
      </span>
    </div>
  )
  const drawerOpen = Boolean(selectedVessel || selectedPort)
  const dockCollapsed = dockIsCollapsed(dockChoice, drawerOpen, compactDock)
  useEffect(() => setDockChoice(null), [drawerOpen])
  const portPanel = selectedPort && (
    <>
      <div className="inspector-heading">
        <h2>{selectedPort.name}</h2>
        {!isMobile && <button type="button" className="close" aria-label={t('Close port details')}
          onClick={() => setSelection(null)}>×</button>}
      </div>
      <div className="vessel-tags">
        {selectedPort.unlocode && <span>{selectedPort.unlocode}</span>}
        <span>{selectedPort.country_code}</span>
      </div>
      <PortInferences port={selectedPort} />
    </>
  )

  const vesselDrawer = selectedVessel && (
    <VesselDrawer key={selectedMmsi} vessel={selectedVessel} mobile={isMobile} replay={replayActive}
      repairedLegs={repairedLegs} detail={detail} detailStatus={detailStatus} track={track} path={path} trackWindow={trackWindow}
      onTrackWindow={(window) => setWindowChoice({ mmsi: selectedVessel.mmsi, window })}
      trackSummary={historyParams ? history?.data ?? null : null}
      trackStatus={historyParams ? history?.status || (history ? '' : 'Loading track…') : ''}
      onClose={() => setSelection(null)} />
  )

  return (
    <main className="fixed inset-0 overflow-hidden">
        <MaritimeMap vessels={mapVessels} ports={showPorts ? ports : []}
          repairs={repairedLegs.flatMap(l => l.segments ?? [])} track={selectedVessel ? path : []} selectedMmsi={selectedMmsi}
          basemap={basemap} seamarks={seamarks} grid={grid} vectors={vectors} replay={replayActive}
          target={target} onViewport={setBbox} onVessel={select} onPort={select} onMap={setMap} />
      <header className={`glass dock-left dock-top fixed z-20 flex items-center gap-2 rounded-2xl p-2 max-md:right-[max(0.75rem,var(--sar))] md:w-[min(34rem,calc(100vw-1.5rem))] ${
        drawerOpen ? 'md:max-lg:w-[calc(100vw-26.5rem)]' : ''}`}>
        <h1 className="flex-none">
          <a href="/about" title={t('About {name}', { name: PRODUCT_NAME })}
            className="flex items-center rounded-lg px-1 tap:min-h-[44px] tap:min-w-[44px] tap:justify-center">
            {/* The lockup where there is room, the small mark (drawn for 16 to 32 px) where there is not. */}
            <img src={logos[theme].lockup} alt={PRODUCT_NAME} height="24" className={`h-6 w-auto flex-none ${drawerOpen ? 'max-lg:hidden' : 'max-md:hidden'}`} />
            <img src={logos[theme].markSmall} alt={PRODUCT_NAME} width="28" height="28" className={`size-7 flex-none ${drawerOpen ? 'lg:hidden' : 'md:hidden'}`} />
          </a>
        </h1>
        <SearchBar vessels={vessels} ports={ports} onSelect={(hit) => {
          select(hit)
          setTarget({ latitude: hit.latitude, longitude: hit.longitude })
        }} />
        {statusPill}
        <DocsLink />
      </header>
      {/* Details follow the header in tab order so keyboard users reach them straight after search. */}
      {isMobile ? (
        <>
          {selectedVessel && vesselDrawer}
          {selectedPort && (
            <BottomSheet label={t('Port details')} snaps={[0.26]} onClose={() => setSelection(null)}>
              <div className="flex items-start">
                <div className="flex-1">{portPanel}</div>
                <button type="button" className="close mr-2 mt-2" aria-label={t('Close port details')}
                  onClick={() => setSelection(null)}>×</button>
              </div>
            </BottomSheet>
          )}
        </>
      ) : (
        // One rail: the drawer above, the layer dock below. They share the column, so they cannot overlap.
        <div className="dock-right dock-top dock-bottom pointer-events-none fixed z-20 flex w-[min(26rem,calc(100vw-1.5rem))] flex-col items-end gap-2 md:max-lg:w-[24rem]">
          {selectedVessel && vesselDrawer}
          {selectedPort && (
            <aside className="glass pointer-events-auto w-full flex-none rounded-2xl" aria-label={t('Port details')}>
              {portPanel}
            </aside>
          )}
          <LayerControls map={map} {...layerProps} collapsed={dockCollapsed}
            onToggle={() => setDockChoice(!dockCollapsed)} />
        </div>
      )}
      {isMobile ? (
        <>
          <div className="dock-right fixed top-[calc(max(0.75rem,var(--sat))+4.25rem)] z-10">
            <div className="glass rounded-xl"><ZoomButtons map={map} vertical /></div>
          </div>
          {!drawerOpen && (
            <MobileToolbar panel={mobilePanel} onPanel={setMobilePanel} filters={categories.length}
              onRecognize={RECOGNITION_OFFERED ? () => setRecognitionOpen(true) : undefined} replay={replayControls} />
          )}
          {!drawerOpen && mobilePanel === 'legend' && (
            <BottomSheet label={t('Legend')} title={t('Legend')} snaps={[0.5]} onClose={() => setMobilePanel(null)}>
              <div className="px-3 pb-2">
                <LegendList categories={categories} onCategories={setCategories} />
              </div>
            </BottomSheet>
          )}
          {!drawerOpen && mobilePanel === 'layers' && (
            <BottomSheet label={t('Layers')} title={t('Layers')} snaps={[0.56]} onClose={() => setMobilePanel(null)}>
              <div className="flex flex-col gap-3 px-4 pb-2">
                <MapSettings {...layerProps} />
                <p className="text-xs leading-5 text-ink-2">
                  {t('Map data:')}{' '}
                  {attribution.map(({ text, href }) => (
                    <a key={href} href={href} className="mr-2 underline">{text}</a>
                  ))}
                  {dataCredits.map(({ text, href }) => (
                    <a key={href} href={href} className="mr-2 underline">{text}</a>
                  ))}
                </p>
                <p className="text-xs leading-5 text-ink-2">
                  <LegalLinks className="[&_a]:inline-block [&_a]:min-h-[44px] [&_a]:py-3 [&_a]:underline" />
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
            onRecognize={RECOGNITION_OFFERED ? () => setRecognitionOpen(true) : undefined} replay={replayControls} />
        </>
      )}
      <ReplayBar open={replayOpen} onVessels={displayReplay} onStatus={setReplayUi} />
      <p className="pointer-events-none fixed inset-x-0 bottom-1 z-10 hidden justify-center px-2 md:flex">
        <span className="glass pointer-events-auto max-w-[calc(100vw-1.5rem)] rounded-2xl px-3 py-0.5 text-center text-[11px] leading-4 text-ink">
          <LegalLinks className="mr-3" />
          {attribution.map(({ text, href }) => (
            <a key={href} href={href} className="mr-2 hover:underline">{text}</a>
          ))}
          {dataCredits.map(({ text, href }) => (
            <a key={href} href={href} className="mr-2 last:mr-0 hover:underline">{text}</a>
          ))}
        </span>
      </p>
      {RECOGNITION_OFFERED && recognitionOpen && <RecognitionModal onClose={() => setRecognitionOpen(false)} />}
    </main>
  )
}
