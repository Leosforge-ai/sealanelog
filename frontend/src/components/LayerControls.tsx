import type { Map as MapLibreMap } from 'maplibre-gl'
import { useEffect, useState } from 'react'
import { basemapOrder, basemaps, type BasemapId } from '../utils/basemaps'
import { categoryLabel, cssColor, shipColors } from '../utils/shipColors'

const chip = 'rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors'
const chipOn = 'border-cyan-400/60 bg-cyan-400/15 text-cyan-100'
const chipOff = 'border-white/10 text-slate-300 hover:bg-white/10'

function CursorPill({ map }: { map: MapLibreMap | null }) {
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
    <span data-testid="cursor-coords" className="min-w-32 rounded-full border border-white/10 px-2.5 py-1 text-center font-mono text-[11px] tabular-nums text-slate-200">
      {text}
    </span>
  )
}

interface Props {
  map: MapLibreMap | null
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

export default function LayerControls({
  map, basemap, onBasemap, seamarks, onSeamarks, ports, onPorts, vectors, onVectors, grid, onGrid, portStatus,
}: Props) {
  const toggles: [string, boolean, (value: boolean) => void, string][] = [
    ['Seamarks', seamarks, onSeamarks, 'OpenSeaMap seamarks'],
    ['Ports', ports, onPorts, 'Port markers'],
    ['Vectors', vectors, onVectors, '10-minute course vectors (zoom 8 and closer)'],
    ['Grid', grid, onGrid, 'Latitude/longitude graticule'],
  ]
  const button = 'grid size-7 place-items-center rounded-lg text-sm text-slate-200 hover:bg-white/10'
  return (
    <section aria-label="Map layers"
      className="glass fixed bottom-5 right-3 z-20 flex max-w-[calc(100vw-1.5rem)] flex-col items-end gap-2 rounded-2xl p-2">
      <div className="flex items-center gap-1.5">
        <CursorPill map={map} />
        <div className="flex items-center rounded-lg border border-white/10">
          <button type="button" className={button} aria-label="Zoom in" onClick={() => map?.zoomIn()}>+</button>
          <button type="button" className={button} aria-label="Zoom out" onClick={() => map?.zoomOut()}>−</button>
          <button type="button" className={button} aria-label="Reset north" title="Reset north"
            onClick={() => map?.resetNorth()}>⌖</button>
        </div>
      </div>
      <div className="flex flex-wrap justify-end gap-1.5">
        {toggles.map(([label, on, set, title]) => (
          <button type="button" key={label} title={title} aria-pressed={on}
            className={`${chip} ${on ? chipOn : chipOff}`} onClick={() => set(!on)}>{label}</button>
        ))}
      </div>
      {ports && portStatus && <p role="status" className="text-[11px] text-amber-300">{portStatus}</p>}
      <div role="group" aria-label="Basemap" className="flex rounded-lg border border-white/10 p-0.5">
        {basemapOrder.map((id) => (
          <button type="button" key={id} aria-pressed={basemap === id} data-basemap={id}
            className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              basemap === id ? 'bg-cyan-400/20 text-cyan-100' : 'text-slate-300 hover:bg-white/10'}`}
            onClick={() => onBasemap(id)}>{basemaps[id].label}</button>
        ))}
      </div>
    </section>
  )
}

interface LegendProps {
  categories: string[]
  onCategories: (categories: string[]) => void
  onRecognize: () => void
  replay: { available: boolean; open: boolean; active: boolean; toggle: () => void }
}

export function CategoryLegend({ categories, onCategories, onRecognize, replay }: LegendProps) {
  const [open, setOpen] = useState(true)
  const action = 'rounded-lg border border-white/10 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-white/10'
  return (
    <section aria-label="Vessel categories" className="glass fixed bottom-5 left-3 z-20 max-w-[calc(50vw-1rem)] rounded-2xl p-2 sm:max-w-none">
      <div className="flex items-center justify-between gap-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
          className="px-1 text-[11px] font-semibold uppercase tracking-wide text-slate-300">
          Legend {open ? '▾' : '▸'}
        </button>
        <div className="flex gap-1.5">
          {replay.available && (
            <button type="button" className={`${action} ${replay.open || replay.active ? chipOn : ''}`}
              aria-pressed={replay.open} onClick={replay.toggle}>Replay</button>
          )}
          <button type="button" className={action} onClick={onRecognize}>Recognize</button>
        </div>
      </div>
      {open && (
        <ul className="mt-1.5 grid grid-cols-2 gap-1">
          {Object.entries(shipColors).map(([category, color]) => {
            const active = !categories.length || categories.includes(category)
            return (
              <li key={category}>
                <button type="button" aria-pressed={categories.includes(category)}
                  className={`flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-[11px] hover:bg-white/10 ${
                    active ? 'text-slate-100' : 'text-slate-500'}`}
                  onClick={() => onCategories(categories.includes(category)
                    ? categories.filter((item) => item !== category) : [...categories, category])}>
                  <span className="size-2 flex-none rounded-full" style={{ backgroundColor: cssColor(color), opacity: active ? 1 : 0.3 }} />
                  {categoryLabel(category)}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {open && categories.length > 0 && (
        <button type="button" className="mt-1 w-full text-center text-[11px] text-cyan-300 hover:underline"
          onClick={() => onCategories([])}>Show all</button>
      )}
    </section>
  )
}
