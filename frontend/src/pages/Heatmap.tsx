import { useEffect, useMemo, useRef, useState } from 'react'
import { Map as MapLibreMap, NavigationControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { MapboxOverlay } from '@deck.gl/mapbox'
import { LineLayer, PolygonLayer, TextLayer } from '@deck.gl/layers'
import PageShell from './PageShell'
import { useLang, useT } from '../i18n'
import { analysisUrl, useAnalysis, type Heatmap as HeatData, type Lanes, type Meta, type Variant } from '../analysis/api'
import { DataTable } from '../analysis/Table'
import { binLabels, binOf, cellPolygon, formatNumber, formatTonnes, heatThresholds, type Lang } from '../analysis/format'
import { BAR, CIVIDIS, inkOn, rgb } from '../analysis/palette'
import { copy } from '../analysis/copy'
import { applyNavyOverrides, basemaps, styleFor } from '../utils/basemaps'
import { useTheme } from '../hooks/useTheme'

type Metric = 'ship_hours' | 'co2_kg' | 'positions'
const METRIC_INDEX: Record<Metric, number> = { ship_hours: 2, positions: 3, co2_kg: 4 }
type Cell = HeatData['cells'][number]

/** Cells of 1° below zoom 5, of 0.2° from zoom 5; values are printed in cells from zoom 6 (0.2°) or 3 (1°) as bin numbers. */
export const cellForZoom = (zoom: number) => (zoom < 5 ? 1 : 0.2)
const labelZoom = (cell: number) => (cell === 1 ? 3 : 5.8)

export default function Heatmap() {
  const t = useT()
  const { lang } = useLang() as { lang: Lang }
  const text = copy[lang]
  const meta = useAnalysis<Meta>(analysisUrl('meta'))
  const [windowId, setWindowId] = useState('7d')
  const [chosenVariant, setVariant] = useState<Variant | null>(null)
  const variant: Variant = chosenVariant ?? meta.data?.default_variant ?? 'cleared'
  const [metric, setMetric] = useState<Metric>('ship_hours')
  const [showLanes, setShowLanes] = useState(false)
  const [zoom, setZoom] = useState(3.6)
  const cell = cellForZoom(zoom)
  const ready = Boolean(meta.data)
  const heat = useAnalysis<HeatData>(ready ? analysisUrl('heatmap', { window: windowId, variant, cell }) : null)
  const lanes = useAnalysis<Lanes>(ready && showLanes
    ? analysisUrl('lanes', { window: windowId, variant, limit: 200 }) : null)
  const { theme } = useTheme()
  const container = useRef<HTMLDivElement>(null)
  const overlay = useRef<MapboxOverlay | null>(null)
  const [mapError, setMapError] = useState('')

  const cells = useMemo(() => heat.data?.cells ?? [], [heat.data])
  const index = METRIC_INDEX[metric]
  const thresholds = useMemo(() => heatThresholds(cells.map((c) => c[index])), [cells, index])
  const labels = binLabels(thresholds, lang)
  const format = (value: number) => (formatNumber(value, lang))

  useEffect(() => {
    let map: MapLibreMap
    try {
      map = new MapLibreMap({
        container: container.current!, style: styleFor('navy', theme), center: [16, 62], zoom: 3.6,
        maxPitch: 0, attributionControl: { compact: true, customAttribution: basemaps.navy.attribution.map((a) => a.text).join(' · ') },
      })
    } catch {
      setMapError(t('The map needs WebGL. The table below lists the busiest cells.'))
      return
    }
    // The same brand land and sea as the live map's Navy basemap.
    map.on('style.load', () => applyNavyOverrides(map, theme))
    map.addControl(new NavigationControl({ showCompass: false }))
    map.touchZoomRotate.disableRotation()
    map.on('zoomend', () => setZoom(map.getZoom()))
    const deck = new MapboxOverlay({ layers: [], pickingRadius: 4 })
    map.addControl(deck)
    overlay.current = deck
    return () => {
      overlay.current = null
      map.remove()
    }
  }, [t, theme])

  useEffect(() => {
    const deck = overlay.current
    if (!deck) return
    const deg = heat.data?.cell_deg ?? cell
    const colour = (c: Cell) => rgb(CIVIDIS[Math.min(CIVIDIS.length - 1, binOf(c[index], thresholds))])
    const fullLabels = 512 * 2 ** zoom * deg / 360 >= 62
    const layers = [
      new PolygonLayer<Cell>({
        id: 'heat-cells', data: cells, pickable: true, filled: true, stroked: zoom >= 5,
        getPolygon: (c) => cellPolygon(c[0], c[1], deg),
        getFillColor: (c) => [...colour(c), 245],
        getLineColor: theme === 'light' ? [22, 23, 26, 70] : [255, 255, 255, 60], lineWidthMinPixels: 1,
        updateTriggers: { getFillColor: [index, thresholds.join(), theme] },
      }),
      ...(zoom >= labelZoom(deg) ? [new TextLayer<Cell>({
        id: 'heat-values', data: cells,
        getPosition: (c) => [(c[1] + 0.5) * deg, (c[0] + 0.5) * deg],
        getText: (c) => fullLabels ? format(c[index]) : String(1 + binOf(c[index], thresholds)),
        getColor: (c) => rgb(inkOn(binOf(c[index], thresholds))),
        getSize: 11, fontFamily: 'system-ui, sans-serif',
        updateTriggers: { getText: [index, lang, fullLabels, thresholds.join()], getColor: [index, thresholds.join(), theme] },
      })] : []),
      ...(showLanes && lanes.data ? [new LineLayer({
        id: 'lanes', data: lanes.data.lanes, pickable: true,
        getSourcePosition: (lane) => [Number(lane.a_longitude), Number(lane.a_latitude)],
        getTargetPosition: (lane) => [Number(lane.b_longitude), Number(lane.b_latitude)],
        getColor: [...rgb(BAR), 230], updateTriggers: { getColor: [theme] }, getWidth: (lane) => Math.max(1.5, Math.sqrt(lane.legs) / 2),
        widthUnits: 'pixels',
      })] : []),
    ]
    deck.setProps({
      layers,
      getTooltip: ({ object, layer }) => {
        if (!object) return null
        if (layer?.id === 'lanes') {
          const lane = object as Lanes['lanes'][number]
          return { text: `${lane.a_name} – ${lane.b_name}\n${t('Legs')}: ${formatNumber(lane.legs, lang)} · ${t('Ships')}: ${formatNumber(lane.ships, lang)}` }
        }
        const c = object as Cell
        const lat = c[0] * deg
        const lon = c[1] * deg
        return {
          text: `${lat.toFixed(1)}° – ${(lat + deg).toFixed(1)}°, ${lon.toFixed(1)}° – ${(lon + deg).toFixed(1)}°\n`
            + `${t('Ship-hours')}: ${formatNumber(c[2], lang)}\n${t('Positions')}: ${formatNumber(c[3], lang)}\n`
            + `${t('Modelled CO₂')}: ${formatTonnes(c[4] / 1000, lang)}\n${t('Different ships')}: ${formatNumber(c[5], lang)}`,
        }
      },
    })
  }, [cells, index, thresholds, zoom, showLanes, lanes.data, heat.data, cell, lang, t, metric, theme]) // format follows metric and lang

  const windows = (meta.data?.windows ?? []).filter((w) => meta.data?.heat_windows.includes(w.id))
  const top = useMemo(() => [...cells].sort((a, b) => b[index] - a[index]).slice(0, 20), [cells, index])
  const metricText = metric === 'ship_hours' ? text.heatHours : metric === 'co2_kg' ? text.heatCo2 : text.heatPositions

  return (
    <PageShell title={t('Heat map and lane map')} path="/analysis/heatmap" wide>
      <h1>{t('Heat map and lane map')}</h1>
      <p className="lead">{text.heatLead}</p>
      <div className="an-filters" role="group" aria-label={t('Filters')}>
        <label>{t('Period')}
          <select value={windowId} onChange={(event) => setWindowId(event.target.value)}>
            {windows.map((w) => <option key={w.id} value={w.id}>{w.id === '7d' ? t('Last 7 days') : w.id === '30d' ? t('Last 30 days') : w.id}</option>)}
          </select>
        </label>
        <label>{t('Measure')}
          <select value={metric} onChange={(event) => setMetric(event.target.value as Metric)}>
            <option value="ship_hours">{t('Ship-hours')}</option>
            <option value="co2_kg">{t('Modelled CO₂')}</option>
            <option value="positions">{t('Positions')}</option>
          </select>
        </label>
        {(meta.data?.variants.length ?? 0) > 1 && (
          <label>{t('Sources')}
            <select value={variant} onChange={(event) => setVariant(event.target.value as Variant)}>
              <option value="cleared">{t('Cleared for commercial use only')}</option>
              <option value="all">{t('All sources (includes non-commercial data)')}</option>
            </select>
          </label>
        )}
        <label className="an-check"><input type="checkbox" checked={showLanes} onChange={(event) => setShowLanes(event.target.checked)} /> {t('Show lanes')}</label>
      </div>
      {variant === 'all' && heat.data?.licence_notice && (
        <div className="an-banner" role="note"><b>{t('Includes data not cleared for commercial use.')}</b> {text.allSources} {heat.data.licence_notice}</div>
      )}
      {variant === 'cleared' && <p className="an-note">{t('Sources cleared for commercial use only.')}</p>}
      {(meta.error || heat.error || (showLanes && lanes.error)) && <p className="warn">{t('The analysis could not be loaded.')}</p>}
      <div className="an-map-wrap">
        <div ref={container} className="an-map" role="region" aria-label={t('Heat map and lane map')} />
        {mapError && <p className="warn">{mapError}</p>}
        <div className="an-legend" aria-label={t('Legend')}>
          <b>{metric === 'ship_hours' ? t('Ship-hours') : metric === 'co2_kg' ? t('Modelled CO₂ (kg)') : t('Positions')}</b>
          <ol>
            {labels.map((label, i) => (
              <li key={label}><span className="an-swatch" style={{ background: CIVIDIS[Math.min(CIVIDIS.length - 1, i)], color: inkOn(i) }} aria-hidden="true">{i + 1}</span>{label}</li>
            ))}
          </ol>
          <small>{t('Cell')}: {cell === 1 ? '1°' : '0.2°'} · {t('cells shown')}: {formatNumber(cells.length, lang)} · {t('hidden (under five ships)')}: {formatNumber(heat.data?.suppressed_cells ?? 0, lang)}</small>
        </div>
      </div>
      {heat.data && <p className="an-note">{t('Period')} (UTC) · {heat.data.window.start.slice(0, 10)} ≤ {t('Day')} &lt; {heat.data.window.end.slice(0, 10)}</p>}
      <p>{metricText}</p>
      <p>{text.heatRules}</p>
      {showLanes && <p>{text.heatLanes}</p>}
      <h2>{t('Busiest cells')}</h2>
      <DataTable caption={t('Busiest cells')} rows={top} columns={[
        { key: 'lat', label: t('Latitude'), value: (c) => `${(c[0] * (heat.data?.cell_deg ?? cell)).toFixed(1)}°`, numeric: true },
        { key: 'lon', label: t('Longitude'), value: (c) => `${(c[1] * (heat.data?.cell_deg ?? cell)).toFixed(1)}°`, numeric: true },
        { key: 'h', label: t('Ship-hours'), value: (c) => formatNumber(c[2], lang), numeric: true },
        { key: 'p', label: t('Positions'), value: (c) => formatNumber(c[3], lang), numeric: true },
        { key: 'co2', label: t('Modelled CO₂'), value: (c) => formatTonnes(c[4] / 1000, lang), numeric: true },
        { key: 's', label: t('Different ships'), value: (c) => formatNumber(c[5], lang), numeric: true },
      ]} />
      <h3>{t('Sources and credits')}</h3>
      <ul>
        {(heat.data?.sources ?? []).map((source) => <li key={source.key}><b>{source.name}</b>: {source.credit}</li>)}
        {basemaps.navy.attribution.map((a) => <li key={a.text}><b>{t('Basemap')}</b>: {a.text}</li>)}
      </ul>
    </PageShell>
  )
}
