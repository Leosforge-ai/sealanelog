import { useT } from '../i18n'
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'

interface Props {
  label: string
  /** Visible heights as fractions of the viewport, ascending. */
  snaps: number[]
  initial?: number
  title?: string
  onClose: () => void
  children: ReactNode
}

const FLING = 0.5 // px/ms

/**
 * Mobile bottom sheet. Only the grab handle takes drags (touch-action: none), so panning the map
 * above the sheet and scrolling the sheet body never compete with the resize gesture.
 */
export default function BottomSheet({ label, snaps, initial = 0, title, onClose, children }: Props) {
  const t = useT()
  const [index, setIndex] = useState(initial)
  const [viewport, setViewport] = useState(window.innerHeight)
  const [drag, setDrag] = useState<number | null>(null)
  const gesture = useRef<{ startY: number; startVisible: number; lastY: number; lastTime: number; velocity: number }>(null)
  const handle = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const resize = () => setViewport(window.innerHeight)
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [])

  // Hand focus back to whatever opened the sheet, so keyboard and switch users keep their place.
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    if (title) handle.current?.focus()
    return () => { if (opener?.isConnected) opener.focus() }
  }, [title])

  const heights = snaps.map((snap) => Math.round(snap * viewport))
  const full = heights[heights.length - 1]
  const visible = drag ?? heights[index]

  function settle(target: number, velocity: number) {
    let next = heights.reduce((best, height, i) =>
      Math.abs(height - target) < Math.abs(heights[best] - target) ? i : best, 0)
    if (Math.abs(velocity) > FLING) next = Math.min(heights.length - 1, Math.max(0, index + (velocity < 0 ? 1 : -1)))
    if (target < heights[0] * 0.6 || (velocity > FLING * 2 && index === 0)) onClose()
    else setIndex(next)
  }

  const down = (event: PointerEvent<HTMLButtonElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId)
    gesture.current = { startY: event.clientY, startVisible: heights[index], lastY: event.clientY, lastTime: event.timeStamp, velocity: 0 }
  }
  const move = (event: PointerEvent<HTMLButtonElement>) => {
    const g = gesture.current
    if (!g) return
    const dt = Math.max(1, event.timeStamp - g.lastTime)
    g.velocity = (event.clientY - g.lastY) / dt
    g.lastY = event.clientY
    g.lastTime = event.timeStamp
    setDrag(Math.min(full, Math.max(0, g.startVisible - (event.clientY - g.startY))))
  }
  const up = (event: PointerEvent<HTMLButtonElement>) => {
    const g = gesture.current
    gesture.current = null
    if (!g) return
    const moved = Math.abs(event.clientY - g.startY)
    const target = drag ?? g.startVisible
    setDrag(null)
    if (moved < 6) setIndex((index + 1) % heights.length) // a tap cycles the snap points
    else settle(target, g.velocity)
  }
  const key = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Escape') { event.stopPropagation(); onClose() }
    else if (event.target === handle.current && event.key === 'ArrowUp') { event.preventDefault(); setIndex(Math.min(heights.length - 1, index + 1)) }
    else if (event.target === handle.current && event.key === 'ArrowDown') { event.preventDefault(); setIndex(Math.max(0, index - 1)) }
  }

  return (
    <section role="dialog" aria-label={label} onKeyDown={key}
      className="glass sheet fixed inset-x-0 bottom-0 z-30 flex flex-col rounded-t-3xl border-b-0"
      style={{ height: full, transform: `translateY(${full - visible}px)`, transition: drag === null ? undefined : 'none' }}>
      <button ref={handle} type="button" aria-label={t('Resize {name}. Arrow keys or tap change height', { name: label })}
        className="grid h-[44px] flex-none touch-none place-items-center rounded-t-3xl"
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { gesture.current = null; setDrag(null) }}>
        <span aria-hidden="true" className="h-1.5 w-11 rounded-full bg-slate-400/70" />
      </button>
      {title && (
        <div className="flex items-center justify-between px-4 pb-1">
          <h2 className="text-base font-bold text-white">{title}</h2>
          <button type="button" className="close" aria-label={t('Close {name}', { name: title })} onClick={onClose}>×</button>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain" style={{ paddingBottom: `calc(${full - visible + 12}px + env(safe-area-inset-bottom))` }}>
        {children}
      </div>
    </section>
  )
}
