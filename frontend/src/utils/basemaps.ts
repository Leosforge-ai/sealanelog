import type { Map as MapLibreMap, StyleSpecification } from 'maplibre-gl'
import { readMigrated, type Theme } from './colourMode'

export type BasemapId = 'navy' | 'chart' | 'satellite'

export interface Basemap {
  id: BasemapId
  label: string
  style: string | StyleSpecification
  attribution: { text: string; href: string }[]
}

const STORAGE_KEY = 'sln_basemap'
const LEGACY_STORAGE_KEY = 'osw_basemap'
export const SEAMARKS_URL = 'https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png'
const GEBCO_URL = 'https://wms.gebco.net/mapserv?service=WMS&request=GetMap&version=1.3.0&layers=GEBCO_LATEST'
  + '&styles=&format=image/png&transparent=true&crs=EPSG:3857&bbox={bbox-epsg-3857}&width=256&height=256'
const EOX_URL = 'https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg'

const openFreeMap = { text: '© OpenStreetMap · OpenFreeMap', href: 'https://openfreemap.org/' }
const openSeaMap = { text: 'OpenSeaMap', href: 'https://www.openseamap.org/' }

export const basemaps: Record<BasemapId, Basemap> = {
  navy: {
    id: 'navy',
    label: 'Navy',
    style: 'https://tiles.openfreemap.org/styles/fiord',
    attribution: [openFreeMap],
  },
  chart: {
    id: 'chart',
    label: 'Chart',
    style: 'https://tiles.openfreemap.org/styles/positron',
    attribution: [{ text: 'GEBCO', href: 'https://www.gebco.net/' }, openFreeMap],
  },
  satellite: {
    id: 'satellite',
    label: 'Satellite',
    style: {
      version: 8,
      sources: {
        eox: {
          type: 'raster',
          tiles: [EOX_URL],
          tileSize: 256,
          maxzoom: 13,
          attribution: 'Sentinel-2 cloudless by EOX — CC BY-NC-SA 4.0',
        },
      },
      layers: [{ id: 'eox', type: 'raster', source: 'eox' }],
    },
    attribution: [{
      text: 'Sentinel-2 cloudless by EOX — CC BY-NC-SA 4.0', href: 'https://s2maps.eu/',
    }],
  },
}

export const basemapOrder: BasemapId[] = ['navy', 'chart', 'satellite']
export const seamarkAttribution = openSeaMap

export function loadBasemap(): BasemapId {
  try {
    const value = readMigrated(STORAGE_KEY, LEGACY_STORAGE_KEY)
    if (value && value in basemaps) return value as BasemapId
  } catch {
    // Storage can be blocked; fall back to the default.
  }
  return 'navy'
}

export function saveBasemap(id: BasemapId) {
  try {
    window.localStorage.setItem(STORAGE_KEY, id)
  } catch {
    // Persistence is a convenience only.
  }
}

type AnyLayer = { id: string; type: string; 'source-layer'?: string }

function safely(action: () => void) {
  try {
    action()
  } catch {
    // A layer or property missing from a given style version must not break the map.
  }
}

// Brand neutrals for land and a deep blue sea. Land stays clearly lighter than water (about 1.7:1),
// so the coast reads without hue, a light shoreline adds an edge, and water labels pass 4.5:1 on the sea.
// Towns, woods and parks are a shade darker than land, so every ship-class mark keeps 3:1 on all of them (tested).
export const navyColours = {
  land: '#363740', landuse: '#2f3036', water: '#060c17', waterway: '#0e1c33',
  shoreline: '#6d7078', parkOutline: '#52535a', waterName: '#8aaad6',
}

// The light theme's Navy: the Positron style under the same overrides, in light neutrals and a pale blue sea. The sea is the
// lighter-blue ground, land and towns are a little darker or lighter neutrals, and a dark shoreline (3:1 on both) draws the edge,
// because lightness alone separates sea from land by only 1.1:1. Every ship-class mark keeps 3:1 on all four (tested), and sea
// labels pass 4.5:1 on the sea.
export const lightColours = {
  land: '#f0eee8', landuse: '#e3e1da', water: '#c9dcef', waterway: '#c2d8ee',
  shoreline: '#5c7391', parkOutline: '#c9c7bf', waterName: '#2f4f80',
}

/** The style a basemap loads in a theme. Only Navy changes: dark Fiord at night, Positron by day. */
export const styleFor = (id: BasemapId, theme: Theme) =>
  id === 'navy' && theme === 'light' ? basemaps.chart.style : basemaps[id].style

// Deepens water, tones land and hides road/building/POI clutter below zoom 11 on the Fiord style.
export function applyNavyOverrides(map: MapLibreMap, theme: Theme = 'dark') {
  const colours = theme === 'light' ? lightColours : navyColours
  const layers = (map.getStyle()?.layers ?? []) as AnyLayer[]
  const has = (id: string) => Boolean(map.getLayer(id))
  const paint = (id: string, property: string, value: string) => {
    if (has(id)) safely(() => map.setPaintProperty(id, property, value))
  }
  paint('background', 'background-color', colours.land)
  paint('water', 'fill-color', colours.water)
  // A thin contrasting shoreline, so the coast is a drawn edge and not only a change of lightness.
  paint('water', 'fill-outline-color', colours.shoreline)
  paint('waterway', 'line-color', colours.waterway)
  for (const id of ['landuse_residential', 'landcover_wood', 'landcover_ice_shelf', 'park']) {
    paint(id, 'fill-color', colours.landuse)
  }
  paint('park_outline', 'line-color', colours.parkOutline)
  paint('water_name', 'text-color', colours.waterName)
  if (theme === 'light') {
    for (const id of ['water_name_point_label', 'water_name_line_label']) paint(id, 'text-color', colours.waterName)
  }
  const clutter = new Set(['transportation', 'transportation_name', 'building', 'aeroway', 'poi', 'housenumber'])
  for (const layer of layers) {
    const sourceLayer = layer['source-layer']
    if (layer.type === 'background' || !sourceLayer || !clutter.has(sourceLayer)) continue
    if (layer.id === 'road_pier' || layer.id === 'road_area_pier') continue
    safely(() => map.setLayerZoomRange(layer.id, 11, 24))
  }
}

// English place names only: the OpenFreeMap styles print the English and the local name on two lines.
const ENGLISH_NAME = ['coalesce', ['get', 'name:en'], ['get', 'name_en'], ['get', 'name:latin'], ['get', 'name']]

export function applyEnglishLabels(map: MapLibreMap) {
  const layers = (map.getStyle()?.layers ?? []) as AnyLayer[]
  for (const layer of layers) {
    if (layer.type !== 'symbol') continue
    let field: unknown
    try { field = map.getLayoutProperty(layer.id, 'text-field') } catch { continue }
    if (field === undefined || !JSON.stringify(field).includes('name')) continue
    safely(() => map.setLayoutProperty(layer.id, 'text-field', ENGLISH_NAME))
  }
}

export function installOverlays(map: MapLibreMap, basemap: BasemapId, theme: Theme = 'dark') {
  if (basemap === 'navy') applyNavyOverrides(map, theme)
  if (basemap !== 'satellite') applyEnglishLabels(map)
  if (basemap === 'chart' && !map.getSource('gebco')) {
    map.addSource('gebco', {
      type: 'raster',
      tiles: [GEBCO_URL],
      tileSize: 256,
      attribution: '© GEBCO',
    })
    // Slot the bathymetry under labels so place names stay readable.
    const firstSymbol = map.getStyle().layers.find(({ type }) => type === 'symbol')?.id
    map.addLayer({
      id: 'gebco', type: 'raster', source: 'gebco', paint: { 'raster-opacity': 0.78 },
    }, firstSymbol)
  }
  if (!map.getSource('seamarks')) {
    map.addSource('seamarks', {
      type: 'raster', tiles: [SEAMARKS_URL], tileSize: 256, maxzoom: 18,
      attribution: '© <a href="https://www.openseamap.org/">OpenSeaMap</a>',
    })
    map.addLayer({
      id: 'seamarks', type: 'raster', source: 'seamarks', layout: { visibility: 'none' },
    })
  }
  if (!map.getSource('graticule')) {
    map.addSource('graticule', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } })
    map.addLayer({
      id: 'graticule', type: 'line', source: 'graticule', layout: { visibility: 'none' },
      paint: graticulePaint(theme),
    })
  }
}

// Grey lines at about a quarter opacity: light on the dark map, dark on the light one.
export const graticulePaint = (theme: Theme) => ({
  'line-color': theme === 'light' ? '#3c3d42' : '#a6a7ab', 'line-opacity': theme === 'light' ? 0.35 : 0.28, 'line-width': 0.7,
})

// Straight meridians and parallels. GeoJSON order is [longitude, latitude].
export function graticule(west: number, south: number, east: number, north: number, zoom: number) {
  const step = zoom < 3 ? 30 : zoom < 5 ? 10 : zoom < 7 ? 5 : zoom < 9 ? 1 : zoom < 11 ? 0.25 : 0.05
  const features: GeoJSON.Feature<GeoJSON.LineString>[] = []
  const line = (coordinates: [number, number][]) => features.push({
    type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates },
  })
  const [lonMin, lonMax] = east - west >= 360 ? [-180, 180] : [west, east]
  const lat0 = Math.max(-85, south)
  const lat1 = Math.min(85, north)
  for (let lon = Math.ceil(lonMin / step) * step; lon <= lonMax && features.length < 400; lon += step) {
    line([[lon, lat0], [lon, lat1]])
  }
  for (let lat = Math.ceil(lat0 / step) * step; lat <= lat1 && features.length < 800; lat += step) {
    line([[lonMin, lat], [lonMax, lat]])
  }
  return { type: 'FeatureCollection', features } satisfies GeoJSON.FeatureCollection
}
