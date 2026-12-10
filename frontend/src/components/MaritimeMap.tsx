import { IconLayer, PathLayer, ScatterplotLayer } from '@deck.gl/layers'
import { MapboxOverlay } from '@deck.gl/mapbox'
import { Map, NavigationControl } from 'maplibre-gl'
import { useEffect, useRef, useState } from 'react'
import { CARTO_STYLE_URL } from '../config'
import type { Bbox, Coordinates, LiveVessel, Port, TrackPoint } from '../types/maritime'
import { shipColor } from '../utils/shipColors'

const iconMapping = {
  chevron: { x: 0, y: 0, width: 32, height: 32, mask: true },
  dot: { x: 32, y: 0, width: 32, height: 32, mask: true },
}

function markerAtlas() {
  const canvas = document.createElement('canvas')
  canvas.width = 64
  canvas.height = 32
  const context = canvas.getContext('2d')!
  context.fillStyle = '#fff'
  context.beginPath()
  context.moveTo(16, 2)
  context.lineTo(27, 28)
  context.lineTo(16, 22)
  context.lineTo(5, 28)
  context.closePath()
  context.fill()
  context.beginPath()
  context.arc(48, 16, 10, 0, 2 * Math.PI)
  context.fill()
  return canvas.toDataURL()
}

const iconAtlas = markerAtlas()
const position = ({ longitude, latitude }: Coordinates): [number, number] => [longitude, latitude]

function viewport(map: Map): Bbox {
  const bounds = map.getBounds()
  const west = bounds.getWest()
  const east = bounds.getEast()
  const wrap = (longitude: number) => ((longitude + 180) % 360 + 360) % 360 - 180
  const [left, right] = east - west >= 360 ? [-180, 180] : [wrap(west), wrap(east)]
  return [left, Math.max(-90, bounds.getSouth()), right, Math.min(90, bounds.getNorth())]
}

interface Props {
  vessels: LiveVessel[]
  ports: Port[]
  track: TrackPoint[]
  selectedMmsi: number | undefined
  seamarks: boolean
  target: Coordinates | null
  onViewport: (bbox: Bbox) => void
  onVessel: (vessel: LiveVessel) => void
  onPort: (port: Port) => void
}

export default function MaritimeMap({
  vessels, ports, track, selectedMmsi, seamarks, target, onViewport, onVessel, onPort,
}: Props) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<Map | null>(null)
  const overlay = useRef<MapboxOverlay | null>(null)
  const [styleReady, setStyleReady] = useState(false)
  const [mapError, setMapError] = useState('')

  useEffect(() => {
    let map: Map
    try {
      map = new Map({
        container: container.current!,
        style: CARTO_STYLE_URL,
        center: [22.8, 59.8],
        zoom: 5.2,
        maxPitch: 0,
        dragRotate: false,
      })
    } catch {
      setMapError('WebGL is unavailable. Use search to look up vessels and ports.')
      return
    }

    mapRef.current = map
    map.touchZoomRotate.disableRotation()
    const sendViewport = () => onViewport(viewport(map))
    sendViewport()
    map.on('moveend', sendViewport)
    map.on('style.load', () => {
      map.addSource('seamarks', {
        type: 'raster',
        tiles: ['https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png'],
        tileSize: 256,
        maxzoom: 18,
        attribution: '© <a href="https://www.openseamap.org/">OpenSeaMap</a>',
      })
      map.addLayer({
        id: 'seamarks', type: 'raster', source: 'seamarks', layout: { visibility: 'none' },
      })
      setStyleReady(true)
      setMapError('')
    })
    map.on('error', ({ error }) => {
      if (!map.getStyle()?.layers?.length) setMapError('The CARTO basemap could not be loaded.')
      console.warn('MapLibre', error.message)
    })
    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right')
    const deck = new MapboxOverlay({
      getTooltip: ({ object }) => {
        if (!object) return null
        return 'mmsi' in object ? object.name || String(object.mmsi) : object.name
      },
    })
    map.addControl(deck)
    overlay.current = deck

    return () => {
      map.remove()
      overlay.current = null
      mapRef.current = null
    }
  }, [onViewport])

  useEffect(() => {
    if (styleReady) mapRef.current?.setLayoutProperty('seamarks', 'visibility', seamarks ? 'visible' : 'none')
  }, [seamarks, styleReady])

  useEffect(() => {
    if (target) {
      const map = mapRef.current
      map?.flyTo({ center: position(target), zoom: Math.max(map.getZoom(), 9) })
    }
  }, [target])

  useEffect(() => {
    const halos = vessels.filter((vessel) => vessel.sanctioned || vessel.mmsi === selectedMmsi)
    overlay.current?.setProps({
      layers: [
        new PathLayer<TrackPoint[]>({
          id: 'vessel-track',
          data: track.length > 1 ? [track] : [],
          getPath: (points) => points.map(([longitude, latitude]): [number, number] => [longitude, latitude]),
          getColor: [100, 222, 243, 220],
          getWidth: 2,
          widthUnits: 'pixels',
          wrapLongitude: true,
        }),
        new ScatterplotLayer<Port>({
          id: 'ports',
          data: ports,
          getPosition: position,
          getRadius: 4,
          radiusUnits: 'pixels',
          getFillColor: [127, 176, 236, 160],
          getLineColor: [161, 206, 253],
          stroked: true,
          lineWidthUnits: 'pixels',
          getLineWidth: 1,
          pickable: true,
          onClick: ({ object }) => object && onPort(object),
        }),
        new ScatterplotLayer<LiveVessel>({
          id: 'vessel-halos',
          data: halos,
          getPosition: position,
          getRadius: 12,
          radiusUnits: 'pixels',
          filled: false,
          stroked: true,
          getLineColor: (vessel) => vessel.sanctioned ? [250, 81, 217] : [218, 246, 255],
          lineWidthUnits: 'pixels',
          getLineWidth: 1.5,
        }),
        new IconLayer<LiveVessel>({
          id: 'vessels',
          data: vessels,
          iconAtlas,
          iconMapping,
          getPosition: position,
          getIcon: (vessel) => vessel.sog !== null && vessel.sog <= 0.5 ? 'dot' : 'chevron',
          getAngle: (vessel) => -(vessel.heading ?? vessel.cog ?? 0),
          getColor: (vessel) => shipColor(vessel.category),
          getSize: 17,
          pickable: true,
          onClick: ({ object }) => object && onVessel(object),
        }),
      ],
    })
  }, [vessels, ports, track, selectedMmsi, onVessel, onPort])

  return (
    <>
      <div ref={container} className="maritime-map" aria-label="Maritime map" />
      {mapError && <p role="status" className="map-error panel">{mapError}</p>}
    </>
  )
}
