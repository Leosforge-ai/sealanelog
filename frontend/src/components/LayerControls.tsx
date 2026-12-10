import { shipColors } from '../utils/shipColors'

interface Props {
  categories: string[]
  onCategories: (categories: string[]) => void
  seamarks: boolean
  onSeamarks: (visible: boolean) => void
  ports: boolean
  onPorts: (visible: boolean) => void
  portStatus: string
}

export default function LayerControls({
  categories, onCategories, seamarks, onSeamarks, ports, onPorts, portStatus,
}: Props) {
  return (
    <details className="layers">
      <summary>Map layers</summary>
      <fieldset>
        <legend>Vessel categories</legend>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className="pill" aria-pressed={!categories.length}
            onClick={() => onCategories([])}>All vessels</button>
          {Object.entries(shipColors).map(([category, color]) => (
            <button type="button" key={category} className="pill" aria-pressed={categories.includes(category)}
              onClick={() => onCategories(categories.includes(category)
                ? categories.filter((item) => item !== category) : [...categories, category])}>
              <span className="dot" style={{ backgroundColor: `rgb(${color.join(',')})` }} />
              {category === 'HighSpeed' ? 'High speed' : category}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset className="toggles">
        <legend>Overlays</legend>
        <label><input type="checkbox" checked={seamarks} onChange={(e) => onSeamarks(e.target.checked)} /> Seamarks</label>
        <label><input type="checkbox" checked={ports} onChange={(e) => onPorts(e.target.checked)} /> Ports</label>
        {ports && portStatus && <p role="status" className="muted">{portStatus}</p>}
      </fieldset>
    </details>
  )
}
