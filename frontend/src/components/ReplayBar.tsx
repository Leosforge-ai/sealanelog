import { useEffect, useState } from 'react'
import { API_BASE_URL } from '../config'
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

export default function ReplayBar({ onVessels }: {
  onVessels: (vessels: LiveVessel[] | null) => void
}) {
  const [state, setState] = useState<Playback>()
  const [speed, setSpeed] = useState(60)
  const [seek, setSeek] = useState<number>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const url = `${API_BASE_URL}/api/replay`

  useEffect(() => {
    let disposed = false
    async function update() {
      try {
        const response = await fetch(url, { signal: AbortSignal.timeout(3000) })
        if (!response.ok) return
        const result: Playback = await response.json()
        if (!disposed) {
          setState(result)
          onVessels(result.active ? result.vessels : null)
        }
      } catch {
        // Live and snapshot modes can run without the replay API.
      }
    }
    void update()
    const timer = window.setInterval(update, 1000)
    return () => {
      disposed = true
      window.clearInterval(timer)
    }
  }, [url, onVessels])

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

  if (!state?.configured) return null
  if (state.error || !state.start || !state.end || !state.timestamp) {
    return <span role="status">{state.error ?? 'Loading replay…'}</span>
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
    <div className="replay-controls" role="group" aria-label="Historical replay">
      <button type="button" disabled={pending}
        onClick={() => void send(state.playing ? 'pause' : 'play')}>
        {state.playing ? 'Pause' : 'Play replay'}
      </button>
      {state.active && <button type="button" disabled={pending}
        onClick={() => void send('live')}>Return to live</button>}
      <select aria-label="Replay speed" value={speed} disabled={pending}
        onChange={(event) => {
          const rate = Number(event.currentTarget.value)
          setSpeed(rate)
          if (state.playing) void send('play', undefined, rate)
        }}>
        {[1, 10, 60, 300].map((rate) => <option key={rate} value={rate}>{rate}×</option>)}
      </select>
      <input type="range" aria-label="Replay time" min={start} max={end} step={Math.max(1, Math.floor((end - start) / 1000))}
        disabled={pending || start === end} value={position}
        aria-valuetext={new Date(position).toISOString()}
        onChange={(event) => setSeek(Number(event.currentTarget.value))}
        onPointerUp={commitSeek} onKeyUp={commitSeek} />
      <time dateTime={new Date(position).toISOString()}>
        {new Date(position).toISOString().slice(0, 19).replace('T', ' ')} UTC
      </time>
      {error && <span role="status">{error}</span>}
    </div>
  )
}
