import { useEffect, useRef, useState, type ReactNode } from 'react'
import * as Plot from '@observablehq/plot'
import { useT } from '../i18n'
import { useTheme } from '../hooks/useTheme'
import { INK, MUTED } from './palette'
export { DataTable, type Column } from './Table'

/** An Observable Plot chart that follows its container's width. */
export function PlotChart({ make, label, height }: {
  make: (width: number) => Plot.PlotOptions
  label: string
  height?: number
}) {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const { theme } = useTheme()
  useEffect(() => {
    const element = box.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const element = box.current
    if (!element || width === 0) return
    const chart = Plot.plot({
      width,
      height,
      style: { background: 'transparent', color: INK, fontSize: '12px', overflow: 'visible' },
      ...make(width),
    })
    chart.setAttribute('role', 'img')
    chart.setAttribute('aria-label', label)
    element.replaceChildren(chart)
    return () => chart.remove()
  }, [make, width, height, label, theme])
  return <div ref={box} className="an-chart" />
}

/** A titled figure with its definition, a chart/table switch and its source line. */
export function Figure({ title, definition, chart, table, source, badges, empty }: {
  title: string
  definition: ReactNode
  chart?: ReactNode
  table: ReactNode
  source: ReactNode
  badges?: ReactNode
  empty?: boolean
}) {
  const t = useT()
  const [asTable, setAsTable] = useState(false)
  return (
    <figure className="an-card">
      <div className="an-card-head">
        <h3>{title}{badges}</h3>
        {chart && !empty && (
          <button type="button" className="an-switch" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
            {asTable ? t('Show chart') : t('Show table')}
          </button>
        )}
      </div>
      <p className="an-definition">{definition}</p>
      {empty ? <p className="an-empty">{t('No cell with at least five ships in this period.')}</p>
        : asTable || !chart ? table : chart}
      <figcaption className="an-source">{source}</figcaption>
    </figure>
  )
}

export function Badge({ kind }: { kind: 'modelled' | 'inferred' | 'reported' }) {
  const t = useT()
  const text = kind === 'modelled' ? t('modelled') : kind === 'inferred' ? t('inferred') : t('reported')
  return <span className={`an-badge an-badge-${kind}`}>{text}</span>
}

export const axis = { color: MUTED, fontSize: 11 }
