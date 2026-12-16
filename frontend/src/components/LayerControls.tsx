import type { Map as MapLibreMap } from 'maplibre-gl'
import { useEffect, useState, type ReactNode } from 'react'
import { useColourMode } from '../hooks/useColourMode'
import { basemapOrder, basemaps, type BasemapId } from '../utils/basemaps'
import { colourModeLabels, colourModeOrder, isColourMode } from '../utils/colourMode'
import { categories, categoryLabel, cssColor, mooredColor, shipColor } from '../utils/shipColors'
import ClassGlyph from './ClassGlyph'
import { useT } from '../i18n'

const chip = 'rounded-full border px-3 py-1 text-xs font-medium transition-colors tap:min-h-[44px] tap:px-4 tap:text-sm'
const chipOn = 'border-cyan-300/70 bg-cyan-400/20 text-cyan-50'
const chipOff = 'border-white/15 text-slate-200 hover:bg-white/10'

function CursorPill({ map }: { map: MapLibreMap | null }) {
  const t = useT()
  const [cursor, setCursor] = useState<{ latitude: number; longitude: number }>()
  useEffect(() => {
    if (!map) return
    const move = ({ lngLat }: { lngLat: { lat: number; lng: number } }) =>
      setCursor({ latitude: lngLat.lat, longitude: ((lngLat.lng + 540) % 360) - 180 })
    map.on('mousemove', move)
    return () => { map.off('mousemove', move) }
  }, [map])
  const text = cursor
    ? `${Math.abs(cursor.latitude).toFixed(2)}°${cursor.latitude >= 0 ? 'N' : 'S'}, `
      + `${Math.abs(cursor.longitude).toFixed(2)}°${cursor.longitude >= 0 ? 'E' : 'W'}`
    : '—'
  return (
    <span data-testid="cursor-coords" aria-label={t('Cursor coordinates')}
      className="min-w-32 rounded-full border tap:hidden border-white/15 px-2.5 py-1 text-center font-mono text-xs tabular-nums text-slate-100">
      {text}
    </span>
  )
}

export function ZoomButtons({ map, vertical = false }: { map: MapLibreMap | null; vertical?: boolean }) {
  const t = useT()
  const button = 'grid size-8 place-items-center rounded-lg text-base text-slate-100 hover:bg-white/10 tap:size-[44px] tap:text-xl'
  return (
    <div role="group" aria-label={t('Zoom')} className={`flex items-center rounded-xl border border-white/15 ${vertical ? 'flex-col' : ''}`}>
      <button type="button" className={button} aria-label={t('Zoom in')} onClick={() => map?.zoomIn()}>+</button>
      <button type="button" className={button} aria-label={t('Zoom out')} onClick={() => map?.zoomOut()}>−</button>
      {!vertical && (
        <button type="button" className={button} aria-label={t('Reset north')} title={t('Reset north')}
          onClick={() => map?.resetNorth()}>⌖</button>
      )}
    </div>
  )
}

function ColourVisionSelect() {
  const t = useT()
  const { mode, setMode } = useColourMode()
  return (
    <label className="flex items-center justify-between gap-3 text-xs font-medium text-slate-200 tap:text-sm">
      {t('Colour vision')}
      <select value={mode} className="glass-input min-w-0 rounded-lg border border-white/20 px-2 py-1 text-xs text-slate-50 tap:min-h-[44px] tap:text-sm"
        title={t('Swaps vessel colours for a colour-blind-safe palette')}
        onChange={(event) => { if (isColourMode(event.target.value)) setMode(event.target.value) }}>
        {colourModeOrder.map((id) => <option key={id} value={id}>{t(colourModeLabels[id])}</option>)}
      </select>
    </label>
  )
}

interface SettingsProps {
  basemap: BasemapId
  onBasemap: (id: BasemapId) => void
  seamarks: boolean
  onSeamarks: (visible: boolean) => void
  ports: boolean
  onPorts: (visible: boolean) => void
  vectors: boolean
  onVectors: (visible: boolean) => void
  grid: boolean
  onGrid: (visible: boolean) => void
  portStatus: string
}

/** Basemap, overlay toggles and colour vision: shared by the desktop dock and the mobile Layers sheet. */
export function MapSettings({
  basemap, onBasemap, seamarks, onSeamarks, ports, onPorts, vectors, onVectors, grid, onGrid, portStatus,
}: SettingsProps) {
  const t = useT()
  const toggles: [string, boolean, (value: boolean) => void, string][] = [
    [t('Seamarks'), seamarks, onSeamarks, t('OpenSeaMap seamarks')],
    [t('Ports'), ports, onPorts, t('Port markers')],
    [t('Vectors'), vectors, onVectors, t('10-minute course vectors (zoom 8 and closer)')],
    [t('Grid'), grid, onGrid, t('Latitude/longitude graticule')],
  ]
  return (
    <>
      <div role="group" aria-label={t('Overlays')} className="flex flex-wrap justify-end gap-1.5 tap:justify-start tap:gap-2">
        {toggles.map(([label, on, set, title]) => (
          <button type="button" key={label} title={title} aria-pressed={on}
            className={`${chip} ${on ? chipOn : chipOff}`} onClick={() => set(!on)}>{label}</button>
        ))}
      </div>
      {ports && portStatus && <p role="status" className="text-xs text-amber-200">{t(portStatus)}</p>}
      <div role="group" aria-label={t('Basemap')} className="flex rounded-xl border border-white/15 p-0.5">
        {basemapOrder.map((id) => (
          <button type="button" key={id} aria-pressed={basemap === id} data-basemap={id}
            className={`flex-1 rounded-lg px-3 py-1 text-xs font-medium transition-colors tap:min-h-[44px] tap:text-sm ${
              basemap === id ? 'bg-cyan-400/25 text-cyan-50' : 'text-slate-200 hover:bg-white/10'}`}
            onClick={() => onBasemap(id)}>{t(basemaps[id].label)}</button>
        ))}
      </div>
      <ColourVisionSelect />
    </>
  )
}

/**
 * Bottom of the right rail. The rail stacks the vessel drawer above it, so the two can never
 * overlap; `collapsed` folds the dock to zoom buttons plus a layers toggle to give the drawer room.
 */
export default function LayerControls({ map, collapsed, onToggle, ...settings }: SettingsProps & {
  map: MapLibreMap | null
  collapsed: boolean
  onToggle: () => void
}) {
  const t = useT()
  return (
    <section aria-label={t('Map layers')}
      className={`glass pointer-events-auto mt-auto flex max-w-full flex-none flex-col gap-2 rounded-2xl p-2.5 ${
        collapsed ? '' : 'w-[20.5rem]'}`}>
      <div className="flex items-center justify-between gap-1.5 tap:justify-end">
        {!collapsed && <CursorPill map={map} />}
        <ZoomButtons map={map} />
        <button type="button" aria-expanded={!collapsed} aria-controls="map-layer-settings"
          aria-label={collapsed ? t('Show map layer settings') : t('Hide map layer settings')}
          title={collapsed ? t('Layers, basemap and colour vision') : t('Hide layer settings')}
          className={`grid size-8 flex-none place-items-center rounded-lg border tap:size-[44px] ${collapsed ? chipOff : chipOn}`}
          onClick={onToggle}>{toolbarIcons.layers}</button>
      </div>
      <div id="map-layer-settings" hidden={collapsed} className="flex flex-col gap-2">
        <MapSettings {...settings} />
      </div>
    </section>
  )
}

interface LegendProps {
  categories: string[]
  onCategories: (categories: string[]) => void
}

export function LegendList({ categories: selected, onCategories, dense = false }: LegendProps & { dense?: boolean }) {
  const t = useT()
  const { mode, palette } = useColourMode()
  return (
    <>
      <ul className={`grid gap-1 ${dense ? 'grid-cols-2 tap:grid-cols-3' : 'grid-cols-2'}`}>
        {categories.map((category) => {
          const active = !selected.length || selected.includes(category)
          return (
            <li key={category}>
              <button type="button" aria-pressed={selected.includes(category)}
                className={`flex w-full items-center gap-2 rounded-lg px-2 py-1 text-left text-xs hover:bg-white/10 ${
                  dense ? 'tap:min-h-[40px] tap:text-[13px]' : 'tap:min-h-[44px] tap:text-sm'} ${
                  active ? 'text-slate-50' : 'text-slate-400'}`}
                onClick={() => onCategories(selected.includes(category)
                  ? selected.filter((item) => item !== category) : [...selected, category])}>
                <ClassGlyph category={category} color={shipColor(category, mode)} size={16} dim={!active} />
                {t(categoryLabel(category))}
              </button>
            </li>
          )
        })}
      </ul>
      <p className="mt-1 flex items-center gap-2 px-2 py-1 text-xs text-slate-200 tap:text-sm"
        title={t('Shown as a ring when zoomed in, at the centre of its stay: reported at anchor or moored below 2 knots, lying in a stay, or 0.5 knots or less')}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 32 32" className="flex-none">
          <circle cx="16" cy="16" r="9" fill="none" stroke={cssColor(mooredColor(mode))} strokeWidth="5" />
        </svg>
        {t('At anchor, berthed or stopped')}
      </p>
      <p className="flex items-center gap-2 px-2 py-1 text-xs text-slate-200 tap:text-sm"
        title={t('Drawn faded at its last known position, without a course vector. Not shown after 24 hours, or 7 days if it was stationary.')}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 32 32" className="flex-none">
          <circle cx="16" cy="16" r="7" fill={cssColor(shipColor('Cargo', mode))} fillOpacity="0.35" />
        </svg>
        {t('No report for over 3 hours')}
      </p>
      {selected.length > 0 && (
        <button type="button" className="mt-1 w-full rounded-lg py-1 text-center text-xs font-medium hover:underline tap:min-h-[44px] tap:text-sm"
          style={{ color: `rgb(${palette.info.join(' ')})` }} onClick={() => onCategories([])}>{t('Show all')}</button>
      )}
    </>
  )
}

interface DesktopLegendProps extends LegendProps {
  onRecognize?: () => void
  replay: { available: boolean; open: boolean; active: boolean; toggle: () => void }
}

export function CategoryLegend({ categories: selected, onCategories, onRecognize, replay }: DesktopLegendProps) {
  const t = useT()
  const [open, setOpen] = useState(true)
  const action = 'rounded-lg border border-white/15 px-2.5 py-1 text-xs font-medium text-slate-100 hover:bg-white/10 tap:min-h-[44px]'
  return (
    <section aria-label={t('Vessel categories')} className="glass dock-left dock-bottom fixed z-20 w-56 rounded-2xl p-2.5 tap:w-[23rem] tap:max-w-[calc(100vw-1.5rem)]">
      <div className="flex items-center justify-between gap-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
          className="whitespace-nowrap rounded px-1 text-xs font-semibold uppercase tracking-wide text-slate-200 tap:min-h-[44px]">
          {t('Legend')} <span aria-hidden="true">{open ? '▾' : '▸'}</span>
        </button>
        <div className="flex gap-1.5">
          {replay.available && (
            <button type="button" className={`${action} ${replay.open || replay.active ? chipOn : ''}`}
              aria-pressed={replay.open} onClick={replay.toggle}>{t('Replay')}</button>
          )}
          {onRecognize && <button type="button" className={action} onClick={onRecognize}>{t('Recognize')}</button>}
        </div>
      </div>
      {open && <div className="mt-2"><LegendList dense categories={selected} onCategories={onCategories} /></div>}
    </section>
  )
}

const icon = 'size-5'
const toolbarIcons: Record<string, ReactNode> = {
  legend: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" /></svg>,
  layers: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 13 9 5 9-5" /></svg>,
  recognize: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M4 8h3l2-3h6l2 3h3v11H4V8Z" /><circle cx="12" cy="13" r="3.5" /></svg>,
  docs: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z" /><path d="M4 19a2 2 0 0 1 2-2h13" /><path d="M9 8h6" /></svg>,
  replay: <svg aria-hidden="true" viewBox="0 0 24 24" className={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5M12 7v5l3 2" /></svg>,
}

export type MobilePanel = 'legend' | 'layers' | null

/** Phone toolbar: legend, layers, docs, recognize and replay collapsed into one thumb-reach row. */
export function MobileToolbar({ panel, onPanel, filters, onRecognize, replay }: {
  panel: MobilePanel
  onPanel: (panel: MobilePanel) => void
  filters: number
  onRecognize?: () => void
  replay: { available: boolean; open: boolean; active: boolean; toggle: () => void }
}) {
  const t = useT()
  const item = 'relative flex min-h-[48px] flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-2 text-[11px] font-medium text-slate-100 hover:bg-white/10'
  const on = 'bg-cyan-400/20 text-cyan-50'
  return (
    <nav aria-label={t('Map tools')}
      className="glass dock-left dock-right fixed bottom-[max(0.75rem,var(--sab))] z-20 flex gap-1 rounded-2xl p-1">
      <button type="button" className={`${item} ${panel === 'legend' || filters ? on : ''}`} aria-expanded={panel === 'legend'}
        onClick={() => onPanel(panel === 'legend' ? null : 'legend')}>
        {toolbarIcons.legend}{t('Legend')}{filters > 0 && <span className="absolute right-2 top-1 rounded-full bg-cyan-300 px-1 text-[10px] font-bold text-slate-950">{filters}</span>}
      </button>
      <button type="button" className={`${item} ${panel === 'layers' ? on : ''}`} aria-expanded={panel === 'layers'}
        onClick={() => onPanel(panel === 'layers' ? null : 'layers')}>{toolbarIcons.layers}{t('Layers')}</button>
      <a href="/about" className={item}>{toolbarIcons.docs}{t('Docs')}</a>
      {onRecognize && <button type="button" className={item} onClick={onRecognize}>{toolbarIcons.recognize}{t('Recognize')}</button>}
      {replay.available && (
        <button type="button" className={`${item} ${replay.open || replay.active ? on : ''}`} aria-pressed={replay.open}
          onClick={replay.toggle}>{toolbarIcons.replay}{t('Replay')}</button>
      )}
    </nav>
  )
}

/** Visible way into the documentation (the About page) from the desktop map header. */
export function DocsLink() {
  const t = useT()
  return (
    <a href="/about" title={t('Documentation: sources, coverage and limits')}
      className="hidden flex-none items-center gap-1.5 rounded-lg border border-white/20 px-2.5 py-1.5 text-xs font-medium text-slate-100 hover:bg-white/10 md:inline-flex">
      {toolbarIcons.docs}{t('Docs')}
    </a>
  )
}
