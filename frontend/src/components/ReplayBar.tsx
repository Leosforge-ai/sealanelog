import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL, REPLAY_OFFERED } from '../config'
import { useT } from '../i18n'
import { createReplayPoller } from '../utils/replayPoller'
import type { LiveVessel } from '../types/maritime'

interface Playback {
  configured: boolean
  active: boolean
  playing: boolean
  speed: number
  start: string | null
  end: string | null
  timestamp: string | null
  error: string | null
  vessels: LiveVessel[]
}

export default function ReplayBar({ open, onVessels, onStatus }: {
  open: boolean
  onVessels: (vessels: LiveVessel[] | null) => void
  onStatus: (status: { available: boolean; active: boolean }) => void
}) {
  const t = useT()
  const [state, setState] = useState<Playback>()
  const [speed, setSpeed] = useState(60)
  const [seek, setSeek] = useState<number>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const url = `${API_BASE_URL}/api/replay`
  const available = Boolean(state?.configured)
  const active = Boolean(state?.active)

  useEffect(() => {
    onStatus({ available, active })
  }, [available, active, onStatus])

  const poller = useRef<ReturnType<typeof createReplayPoller<Playback>>>(undefined)
  const keepPolling = open || Boolean(state?.playing) || active

  useEffect(() => {
    const instance = createReplayPoller<Playback>({
      url,
      onState: (result) => {
        setState(result)
        onVessels(result.active ? result.vessels : null)
      },
      onUnavailable: () => setState(undefined),
    })
    poller.current = instance
    if (REPLAY_OFFERED) void instance.probe()
    return () => {
      instance.stop()
      poller.current = undefined
    }
  }, [url, onVessels])

  useEffect(() => {
    poller.current?.setPolling(available && keepPolling)
  }, [available, keepPolling, url, onVessels])

  async function send(action: string, timestamp?: number, rate = speed) {
    setPending(true)
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, speed: rate, timestamp: timestamp === undefined
          ? undefined : new Date(timestamp).toISOString() }),
        signal: AbortSignal.timeout(4000),
      })
      if (!response.ok) throw new Error('Replay action failed.')
      const result: Playback = await response.json()
      setState(result)
      onVessels(result.active ? result.vessels : null)
      setError('')
    } catch {
      setError('Replay action failed.')
    } finally {
      setPending(false)
    }
  }

  // Phones: above the toolbar. Tablets and narrow windows: under the top dock. Wide desktop: bottom centre between the docks.
  const pill = 'glass fixed left-1/2 z-20 flex max-w-[calc(100vw-1.5rem)] -translate-x-1/2 items-center gap-2 rounded-2xl px-3 py-2 text-xs '
    + 'bottom-[calc(max(0.75rem,var(--sab))+4.75rem)] md:bottom-auto md:left-3 md:top-[calc(max(0.75rem,var(--sat))+5rem)] md:max-w-[calc(100vw-26.5rem)] md:translate-x-0 '
    + 'xl:bottom-8 xl:left-1/2 xl:top-auto xl:max-w-[calc(100vw-37rem)] xl:-translate-x-1/2'
  const control = 'rounded-full border border-white/20 px-3 py-1 text-xs font-medium hover:bg-white/10 disabled:opacity-50 tap:min-h-[44px] tap:px-4'
  if (!open || !state?.configured) return null
  if (state.error || !state.start || !state.end || !state.timestamp) {
    return <span role="status" className={pill}>{t(state.error ?? 'Loading replay…')}</span>
  }

  const start = Date.parse(state.start)
  const end = Date.parse(state.end)
  const position = seek ?? Date.parse(state.timestamp)
  const commitSeek = () => {
    if (seek === undefined) return
    void send('seek', seek)
    setSeek(undefined)
  }
  return (
    <div className={`${pill} flex-wrap justify-center sm:flex-nowrap`} role="group" aria-label={t('Historical replay')}>
      <button type="button" className={control} disabled={pending}
        onClick={() => void send(state.playing ? 'pause' : 'play')}>
        {state.playing ? t('Pause') : t('Play replay')}
      </button>
      {state.active && <button type="button" className={control} disabled={pending}
        onClick={() => void send('live')}>{t('Return to live')}</button>}
      <select aria-label={t('Replay speed')} className="glass-input rounded-md border border-white/20 px-1 py-0.5 tap:min-h-[44px]" value={speed} disabled={pending}
        onChange={(event) => {
          const rate = Number(event.currentTarget.value)
          setSpeed(rate)
          if (state.playing) void send('play', undefined, rate)
        }}>
        {[1, 10, 60, 300].map((rate) => <option key={rate} value={rate}>{rate}×</option>)}
      </select>
      <input type="range" aria-label={t('Replay time')} className="w-28 accent-cyan-400 tap:h-[44px]" min={start} max={end} step={Math.max(1, Math.floor((end - start) / 1000))}
        disabled={pending || start === end} value={position}
        aria-valuetext={new Date(position).toISOString()}
        onChange={(event) => setSeek(Number(event.currentTarget.value))}
        onPointerUp={commitSeek} onKeyUp={commitSeek} />
      <time className="font-mono tabular-nums text-slate-300" dateTime={new Date(position).toISOString()}>
        {new Date(position).toISOString().slice(0, 19).replace('T', ' ')} UTC
      </time>
      {error && <span role="status" className="text-amber-200">{t(error)}</span>}
    </div>
  )
}
