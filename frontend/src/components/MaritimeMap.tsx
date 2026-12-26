import { splitTrack, type Repair } from "../utils/legs"
import { PathStyleExtension } from "@deck.gl/extensions"
import { useT } from '../i18n'
import type { Layer } from '@deck.gl/core'
import { IconLayer, LineLayer, PathLayer, ScatterplotLayer } from '@deck.gl/layers'
import { MapboxOverlay } from '@deck.gl/mapbox'
import { Map } from 'maplibre-gl'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Bbox, Coordinates, LiveVessel, Port, TrackPoint } from '../types/maritime'
import { graticule, graticulePaint, installOverlays, styleFor, type BasemapId } from '../utils/basemaps'
import { useTheme } from '../hooks/useTheme'
import type { Theme } from '../utils/colourMode'
import { useColourMode } from '../hooks/useColourMode'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { categoryClass, shipClasses, type ColourMode } from '../utils/colourMode'
import { categoryLabel, cssColor, hullPaths, mooredColor, shipColor } from '../utils/shipColors'
import { isStale, lastSeenText, motion } from '../utils/lastSeen'
import ClassGlyph from './ClassGlyph'

// One mask icon per visual class plus the hollow ring used for moored vessels.
const iconMapping = Object.fromEntries([...shipClasses, 'ring'].map((name, index) =>
  [name, { x: index * 32, y: 0, width: 32, height: 32, mask: true }]))

function markerAtlas() {
  const canvas = document.createElement('canvas')
  canvas.width = 32 * (shipClasses.length + 1)
  canvas.height = 32
  const context = canvas.getContext('2d')!
  context.fillStyle = '#fff'
  context.strokeStyle = '#fff'
  shipClasses.forEach((shipClass, index) => {
    context.save()
    context.translate(index * 32, 0)
    context.fill(new Path2D(hullPaths[shipClass]))
    context.restore()
  })
  // Hollow ring for moored and anchored vessels.
  context.lineWidth = 5
  context.beginPath()
  context.arc(shipClasses.length * 32 + 16, 16, 9, 0, 2 * Math.PI)
  context.stroke()
  return canvas.toDataURL()
}

const iconAtlas = markerAtlas()
// Map furniture drawn by deck.gl, per theme: the casing is the ground colour of the panels, the ink the text colour.
const furniture = {
  dark: {
    port: [79, 142, 243, 190], portLine: [185, 208, 255], casing: [10, 11, 12], glow: [79, 142, 243, 70],
    track: [185, 208, 255, 245], ring: [236, 235, 231],
  },
  light: {
    port: [44, 96, 200, 210], portLine: [255, 255, 255], casing: [255, 255, 255], glow: [44, 96, 200, 60],
    track: [26, 66, 150, 255], ring: [22, 23, 26],
  },
} as const satisfies Record<Theme, Record<string, readonly number[]>>

const alpha = (color: ArrayLike<number>, a: number): [number, number, number, number] => [color[0], color[1], color[2], a]
const position = ({ longitude, latitude }: Coordinates): [number, number] => [longitude, latitude]
// A vessel in a stay is drawn at the stay's centre, not where its last report swung to.
const vesselPosition = (vessel: LiveVessel): [number, number] =>
  vessel.stay_latitude != null && vessel.stay_longitude != null
    ? [vessel.stay_longitude, vessel.stay_latitude] : [vessel.longitude, vessel.latitude]
const isMoored = (vessel: LiveVessel) => motion(vessel) !== 'underway'
// Opacity of a vessel whose last report is over 3 hours old: its position is only the last known one.
const STALE_ALPHA = 0.35
const CLOCK_MS = 60_000
const course = (vessel: LiveVessel) => vessel.heading != null && vessel.heading <= 360
  ? vessel.heading : vessel.cog ?? 0

function viewport(map: Map): Bbox {
  const bounds = map.getBounds()
  const west = bounds.getWest()
  const east = bounds.getEast()
  const wrap = (longitude: number) => ((longitude + 180) % 360 + 360) % 360 - 180
  const [left, right] = east - west >= 360 ? [-180, 180] : [wrap(west), wrap(east)]
  return [left, Math.max(-90, bounds.getSouth()), right, Math.min(90, bounds.getNorth())]
}

// Level-of-detail bucket: 0 dots, 1 hull icons, 2 icons + vectors, 3 large icons.
const lodFor = (zoom: number) => zoom < 6 ? 0 : zoom < 8 ? 1 : zoom < 11 ? 2 : 3
const VECTOR_MINUTES = 10

interface Vector { from: [number, number]; to: [number, number]; color: [number, number, number] }

const courseVector = (mode: ColourMode) => (vessel: LiveVessel): Vector => {
  const distanceDeg = (vessel.sog ?? 0) * (VECTOR_MINUTES / 60) / 60
  const radians = course(vessel) * Math.PI / 180
  const { latitude, longitude } = vessel
  const cosLat = Math.max(0.05, Math.cos(latitude * Math.PI / 180))
  return {
    from: [longitude, latitude],
    to: [longitude + distanceDeg * Math.sin(radians) / cosLat, latitude + distanceDeg * Math.cos(radians)],
    color: shipColor(vessel.category, mode),
  }
}

interface Hover { x: number; y: number; vessel?: LiveVessel; port?: Port }

interface Props {
  vessels: LiveVessel[]
  ports: Port[]
  repairs?: Repair[]
  track: TrackPoint[]
  selectedMmsi: number | undefined
  basemap: BasemapId
  seamarks: boolean
  grid: boolean
  vectors: boolean
  target: Coordinates | null
  /** Replay timestamps are historic, so wall-clock staleness does not apply. */
  replay?: boolean
  onViewport: (bbox: Bbox) => void
  onVessel: (vessel: LiveVessel) => void
  onPort: (port: Port) => void
  onMap: (map: Map | null) => void
}

export default function MaritimeMap({
  vessels, ports, track, repairs = [], selectedMmsi, basemap, seamarks, grid, vectors, target, replay = false,
  onViewport, onVessel, onPort, onMap,
}: Props) {
  const t = useT()
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<Map | null>(null)
  const overlay = useRef<MapboxOverlay | null>(null)
  const syncRef = useRef<() => void>(() => {})
  const { theme } = useTheme()
  const options = useRef({ basemap, seamarks, grid, calm: false, theme })
  const shownStyle = useRef(styleFor(basemap, theme))
  const [mapError, setMapError] = useState('')
  const { mode } = useColourMode()
  const paint = furniture[theme]
  // High contrast flips with the theme: white on black at night, black on white by day.
  const hc = theme === 'light' ? { fill: [0, 0, 0, 230], line: [255, 255, 255], glow: [255, 255, 255, 200], track: [0, 0, 0, 255] } : { fill: [255, 255, 255, 230], line: [0, 0, 0], glow: [0, 0, 0, 200], track: [255, 255, 255, 255] }
  const [lod, setLod] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), CLOCK_MS)
    return () => window.clearInterval(timer)
  }, [])
  // Touch screens have no hover: a tap must not leave a tooltip stranded over the drawer.
  const canHover = useMediaQuery('(hover: hover)')
  const callbacks = useRef({ onViewport, onVessel, onPort, onMap })
  callbacks.current = { onViewport, onVessel, onPort, onMap }
  options.current = { basemap, seamarks, grid, calm: selectedMmsi !== undefined, theme }

  useEffect(() => {
    let map: Map
    try {
      map = new Map({
        container: container.current!,
        style: styleFor(options.current.basemap, options.current.theme),
        center: [22.8, 59.8],
        zoom: 5.2,
        maxPitch: 0,
        attributionControl: false,
      })
    } catch {
      setMapError('WebGL is unavailable. Use search to look up vessels and ports.')
      return
    }

    mapRef.current = map
    map.touchZoomRotate.disableRotation()
    const refreshGrid = () => {
      const source = map.getSource('graticule') as { setData?: (data: GeoJSON.GeoJSON) => void } | undefined
      if (!options.current.grid || !source?.setData) return
      const bounds = map.getBounds()
      source.setData(graticule(bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth(), map.getZoom()))
    }
    const syncOverlays = () => {
      const visibility = (id: string, visible: boolean) => {
        if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none')
      }
      visibility('seamarks', options.current.seamarks)
      visibility('graticule', options.current.grid)
      // A selected vessel's track reads better over quieter seamarks.
      if (map.getLayer('seamarks')) map.setPaintProperty('seamarks', 'raster-opacity', options.current.calm ? 0.4 : 1)
      refreshGrid()
    }
    syncRef.current = syncOverlays
    const sendViewport = () => callbacks.current.onViewport(viewport(map))
    sendViewport()
    setLod(lodFor(map.getZoom()))
    map.on('moveend', () => {
      sendViewport()
      refreshGrid()
    })
    map.on('zoom', () => setLod((previous) => {
      const next = lodFor(map.getZoom())
      return next === previous ? previous : next
    }))
    map.on('style.load', () => {
      try {
        installOverlays(map, options.current.basemap, options.current.theme)
        syncOverlays()
        setMapError('')
      } catch (error) {
        console.warn('Basemap overlays', error instanceof Error ? error.message : error)
      }
    })
    map.on('error', ({ error }) => {
      if (!map.getStyle()?.layers?.length) setMapError('The basemap could not be loaded.')
      console.warn('MapLibre', error.message)
    })
    const deck = new MapboxOverlay({ layers: [], pickingRadius: window.matchMedia('(pointer: coarse)').matches ? 16 : 4 })
    map.addControl(deck)
    overlay.current = deck
    callbacks.current.onMap(map)

    return () => {
      callbacks.current.onMap(null)
      map.remove()
      overlay.current = null
      mapRef.current = null
    }
  }, [])

  // Re-installs seamarks, graticule and bathymetry on the fresh style; deck.gl lives outside it.
  useEffect(() => {
    const map = mapRef.current
    const style = styleFor(basemap, theme)
    if (!map || shownStyle.current === style) return
    shownStyle.current = style
    map.setStyle(style, { diff: false })
  }, [basemap, theme])

  // The graticule keeps its layer when only the theme changes (Chart, Satellite); its lines must still suit the ground.
  useEffect(() => {
    const map = mapRef.current
    if (!map?.getLayer('graticule')) return
    for (const [property, value] of Object.entries(graticulePaint(theme))) map.setPaintProperty('graticule', property, value)
  }, [theme])

  useEffect(() => {
    syncRef.current()
  }, [seamarks, grid, selectedMmsi])

  useEffect(() => {
    if (target) {
      const map = mapRef.current
      map?.flyTo({ center: position(target), zoom: Math.max(map.getZoom(), 9) })
    }
  }, [target])

  const heavy = useMemo<Layer[]>(() => {
    const stale = (vessel: LiveVessel) => !replay && isStale(vessel.ts, clock)
    const fade = (vessel: LiveVessel, a: number) => stale(vessel) ? Math.round(a * STALE_ALPHA) : a
    const pick = (info: { object?: LiveVessel | Port | null; x: number; y: number }) =>
      setHover(!canHover ? null : info.object ? { x: info.x, y: info.y, vessel: 'mmsi' in info.object ? info.object : undefined,
        port: 'mmsi' in info.object ? undefined : info.object } : null)
    const layers: Layer[] = [
      new ScatterplotLayer<Port>({
        id: 'ports',
        data: ports,
        getPosition: position,
        getRadius: 4,
        radiusUnits: 'pixels',
        getFillColor: mode === 'contrast' ? hc.fill as [number, number, number, number] : [...paint.port] as [number, number, number, number],
        getLineColor: mode === 'contrast' ? hc.line as [number, number, number] : [...paint.portLine] as [number, number, number],
        stroked: true,
        lineWidthUnits: 'pixels',
        getLineWidth: 1,
        pickable: true,
        onHover: pick,
        onClick: ({ object }) => object && callbacks.current.onPort(object),
      }),
    ]
    if (lod >= 2 && vectors) {
      layers.push(new LineLayer<Vector>({
        id: 'vessel-vectors',
        data: vessels.filter((vessel) => !isMoored(vessel) && !stale(vessel) && (vessel.sog ?? 0) > 0.5)
          .map(courseVector(mode)),
        getSourcePosition: (vector) => vector.from,
        getTargetPosition: (vector) => vector.to,
        getColor: (vector) => alpha(vector.color, mode === 'contrast' ? 230 : 150),
        getWidth: mode === 'contrast' ? 2.5 : 1.5,
        widthUnits: 'pixels',
      }))
    }
    if (lod === 0) {
      layers.push(new ScatterplotLayer<LiveVessel>({
        id: 'vessel-dots',
        data: vessels,
        getPosition: vesselPosition,
        getRadius: mode === 'contrast' ? 3.4 : 2.6,
        radiusUnits: 'pixels',
        radiusMinPixels: 2,
        getFillColor: (vessel) => alpha(shipColor(vessel.category, mode), fade(vessel, 255)),
        updateTriggers: { getFillColor: [mode, theme, clock, replay], getLineColor: [clock, replay] },
        stroked: true,
        getLineColor: (vessel) => [...paint.casing, fade(vessel, 200)] as [number, number, number, number],
        getLineWidth: 0.7,
        lineWidthUnits: 'pixels',
        pickable: true,
        onHover: pick,
        onClick: ({ object }) => object && callbacks.current.onVessel(object),
      }))
    } else {
      const size = lod === 3 ? 26 : lod === 2 ? 20 : 16
      const icon = (vessel: LiveVessel) => isMoored(vessel) ? 'ring' : categoryClass(vessel.category)
      // Dark halo keeps the hulls legible on the light Chart and bright Satellite basemaps.
      layers.push(new IconLayer<LiveVessel>({
        id: 'vessel-halo',
        data: vessels,
        iconAtlas,
        iconMapping,
        getPosition: vesselPosition,
        getIcon: icon,
        getAngle: (vessel) => -course(vessel),
        getColor: (vessel) => [...paint.casing, fade(vessel, mode === 'contrast' ? 255 : 190)] as [number, number, number, number],
        getSize: size + (mode === 'contrast' ? 6 : 4),
        sizeUnits: 'pixels',
        updateTriggers: { getColor: [mode, theme, clock, replay] },
      }))
      layers.push(new IconLayer<LiveVessel>({
        id: 'vessel-icons',
        data: vessels,
        iconAtlas,
        iconMapping,
        getPosition: vesselPosition,
        getIcon: icon,
        getAngle: (vessel) => -course(vessel),
        getColor: (vessel) => isMoored(vessel)
          ? alpha(mooredColor(mode), fade(vessel, 230)) : alpha(shipColor(vessel.category, mode), fade(vessel, 255)),
        getSize: size,
        sizeUnits: 'pixels',
        updateTriggers: { getColor: [mode, theme, clock, replay] },
        pickable: true,
        onHover: pick,
        onClick: ({ object }) => object && callbacks.current.onVessel(object),
      }))
    }
    return layers
  }, [vessels, ports, lod, vectors, mode, theme, canHover, clock, replay])

  const hoverMmsi = hover?.vessel?.mmsi
  const rings = useMemo(() => vessels.filter((vessel) =>
    vessel.mmsi === selectedMmsi || vessel.mmsi === hoverMmsi),
  [vessels, selectedMmsi, hoverMmsi])

  const { observed, gaps } = useMemo(() => splitTrack(track, repairs), [track, repairs])
  const compose = useRef<(phase: number) => void>(() => {})
  compose.current = (phase) => {
    const pulse = 0.5 + 0.5 * Math.sin(phase / 380)
    overlay.current?.setProps({
      layers: [
        // Drawn first: the real track always lies above an estimate.
        new PathLayer({
          id: 'estimated-route', data: gaps, getPath: g => g.path,
          getColor: mode === 'contrast' ? hc.track as [number, number, number, number] : [...paint.track] as [number, number, number, number], getWidth: 4, widthUnits: 'pixels',
          extensions: [new PathStyleExtension({ dash: true })], getDashArray: [3, 2],
        }),
        new PathLayer<TrackPoint[]>({
          id: 'vessel-track-glow',
          data: observed.filter(part => part.length > 1),
          getPath: (points) => points.map(([longitude, latitude]): [number, number] => [longitude, latitude]),
          getColor: mode === 'contrast' ? hc.glow as [number, number, number, number] : [...paint.glow] as [number, number, number, number],
          getWidth: 7,
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
        }),
        new PathLayer<TrackPoint[]>({
          id: 'vessel-track-casing',
          data: observed.filter(part => part.length > 1),
          getPath: (points) => points.map(([longitude, latitude]): [number, number] => [longitude, latitude]),
          getColor: [...paint.casing, 215] as [number, number, number, number],
          getWidth: mode === 'contrast' ? 6 : 5,
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
        }),
        new PathLayer<TrackPoint[]>({
          id: 'vessel-track',
          data: observed.filter(part => part.length > 1),
          getPath: (points) => points.map(([longitude, latitude]): [number, number] => [longitude, latitude]),
          getColor: mode === 'contrast' ? hc.track as [number, number, number, number] : [...paint.track] as [number, number, number, number],
          getWidth: mode === 'contrast' ? 3.2 : 2.4,
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
        }),
        ...heavy,
        new ScatterplotLayer<LiveVessel>({
          id: 'vessel-rings',
          data: rings,
          getPosition: vesselPosition,
          getRadius: (vessel) => vessel.mmsi === selectedMmsi ? 15 + pulse * 4 : 13,
          radiusUnits: 'pixels',
          filled: false,
          stroked: true,
          getLineColor: (vessel) => [...paint.ring, vessel.mmsi === selectedMmsi ? 140 + pulse * 115 : 230] as [number, number, number, number],
          lineWidthUnits: 'pixels',
          getLineWidth: 2,
          updateTriggers: { getRadius: [phase], getLineColor: [phase] },
        }),
      ],
    })
  }

  useEffect(() => {
    compose.current(0)
  }, [heavy, rings, track, repairs, selectedMmsi, mode, theme])

  useEffect(() => {
    if (!selectedMmsi || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let frame = 0
    let last = 0
    const tick = (now: number) => {
      if (now - last > 50) {
        last = now
        compose.current(now)
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [selectedMmsi])

  const { vessel, port } = canHover ? hover ?? {} : {}
  return (
    <>
      <div className="fixed inset-0" data-testid="map">
        <div ref={container} className="size-full" role="region" aria-label={t('Maritime map')} />
      </div>
      {gaps.length > 0 && (
        <p className="glass pointer-events-none fixed left-1/2 top-[calc(max(0.75rem,var(--sat))+4.25rem)] z-20 max-w-[calc(100vw-7rem)] -translate-x-1/2 rounded-xl px-3 py-1.5 text-center text-sm">
          – – – {t('Estimated sea route through missing AIS data')}
        </p>
      )}
      {hover && (vessel || port) && (
        <div role="tooltip" data-testid="hover-tooltip"
          className="glass pointer-events-none fixed z-30 max-w-64 rounded-xl px-3 py-2 text-xs leading-5"
          style={{ left: Math.min(hover.x + 14, window.innerWidth - 270), top: Math.max(8, hover.y - 10) }}>
          {vessel ? (
            <>
              <p className="truncate text-sm font-semibold text-ink">{vessel.name || `MMSI ${vessel.mmsi}`}</p>
              <p className="flex items-center gap-1.5 text-ink">
                <ClassGlyph category={vessel.category} color={shipColor(vessel.category, mode)} size={13} />
                <span style={{ color: cssColor(shipColor(vessel.category, mode)) }}>{t(categoryLabel(vessel.category ?? 'Other'))}</span>
                <span aria-hidden="true">·</span> {vessel.flag_iso2 ?? '—'}
              </p>
              <p className="mt-1 tabular-nums font-mono text-ink">
                {t('SOG')} {vessel.sog != null ? vessel.sog.toFixed(1) : '—'} kn · {t('COG')} {vessel.cog != null ? `${vessel.cog.toFixed(0)}°` : '—'}
              </p>
              <p className="truncate text-ink-2">{t('Dest.')} {vessel.destination || '—'}</p>
              {!replay && isStale(vessel.ts, clock) && (
                <p className="text-modelled">{lastSeenText(vessel.ts, clock, t)} · {t('last known position')}</p>
              )}
            </>
          ) : (
            <>
              <p className="text-sm font-semibold text-ink">{port!.name}</p>
              <p className="text-ink">{[port!.unlocode, port!.country_code].filter(Boolean).join(' · ')}</p>
            </>
          )}
        </div>
      )}
      {mapError && <p role="status" className="glass fixed bottom-24 left-1/2 z-20 max-w-[90%] -translate-x-1/2 rounded-xl px-3 py-2">{t(mapError)}</p>}
    </>
  )
}
