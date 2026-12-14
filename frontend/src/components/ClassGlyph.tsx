import { cssColor, hullPaths } from '../utils/shipColors'
import { categoryClass, type Rgb } from '../utils/colourMode'

/** Hull silhouette for a category, in the active palette colour. Decorative: labels carry the meaning. */
export default function ClassGlyph({ category, color, size = 14, dim = false }: {
  category: string | null
  color: Rgb
  size?: number
  dim?: boolean
}) {
  const shipClass = categoryClass(category)
  return (
    <svg aria-hidden="true" focusable="false" width={size} height={size} viewBox="0 0 32 32" className="flex-none"
      style={{ opacity: dim ? 0.35 : 1 }}>
      <path d={hullPaths[shipClass]} fill={cssColor(color)} stroke="rgb(2 6 23 / 0.9)" strokeWidth="2" paintOrder="stroke" />
    </svg>
  )
}
