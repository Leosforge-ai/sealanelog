import { useId, useState, type FormEvent } from 'react'
import { useT } from '../i18n'
import {
  customWindow, MAX_WINDOW_MS, toLocalInput, windowChoices, windowKinds, type TrackWindow, type TrackWindowKind,
} from '../utils/trackWindow'

interface Props {
  value: TrackWindow
  onChange: (window: TrackWindow) => void
}

/** 24h, 7d, 30d or a custom range within the last 30 days. */
export default function TrackWindowPicker({ value, onChange }: Props) {
  const t = useT()
  const ids = useId()
  const [custom, setCustom] = useState(value.kind === 'custom')
  const [from, setFrom] = useState(() => toLocalInput(value.kind === 'custom' ? Date.parse(value.from) : Date.now() - 86_400_000))
  const [to, setTo] = useState(() => toLocalInput(value.kind === 'custom' ? Date.parse(value.to) : Date.now()))
  const [error, setError] = useState('')
  const now = Date.now()
  const choose = (kind: TrackWindowKind) => {
    setError('')
    if (kind === 'custom') {
      setCustom(true)
      return
    }
    setCustom(false)
    onChange({ kind })
  }
  const apply = (event: FormEvent) => {
    event.preventDefault()
    const result = customWindow(from, to, Date.now())
    if (typeof result === 'string') {
      setError(t(result))
    } else {
      setError('')
      onChange(result)
    }
  }
  const input = 'glass-input min-w-0 rounded-lg border border-white/20 px-2 py-1 text-xs text-slate-50 tap:min-h-[44px] tap:text-sm'
  return (
    <div className="mt-4">
      <div className="window-picker" role="group" aria-label={t('Track window')}>
        {windowKinds.map((kind) => {
          const checked = kind === 'custom' ? custom : !custom && value.kind === kind
          return (
            <button type="button" key={kind} aria-pressed={checked} onClick={() => choose(kind)}>
              {t(windowChoices[kind])}
            </button>
          )
        })}
      </div>
      {custom && (
        <form className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5 text-xs" onSubmit={apply} noValidate>
          <label htmlFor={`${ids}-from`} className="muted">{t('Start')}</label>
          <input id={`${ids}-from`} type="datetime-local" className={input} value={from} required
            min={toLocalInput(now - MAX_WINDOW_MS + 60_000)} max={toLocalInput(now)} onChange={(event) => setFrom(event.target.value)} />
          <label htmlFor={`${ids}-to`} className="muted">{t('End')}</label>
          <input id={`${ids}-to`} type="datetime-local" className={input} value={to} required
            min={toLocalInput(now - MAX_WINDOW_MS + 60_000)} max={toLocalInput(now)} onChange={(event) => setTo(event.target.value)} />
          <span className="col-span-2 flex items-center justify-between gap-2">
            <span className="muted text-[11px]">{t('Up to the last 30 days, in your time zone.')}</span>
            <button type="submit" className="pill flex-none">{t('Show track')}</button>
          </span>
          {error && <p role="alert" className="col-span-2 text-amber-200">{error}</p>}
        </form>
      )}
    </div>
  )
}
