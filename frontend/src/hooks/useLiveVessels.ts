import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL, R2_PUBLIC_URL, WS_URL } from '../config'
import { validCoordinates, type Bbox, type LiveFrame, type LiveVessel } from '../types/maritime'

function validVessel(vessel: LiveVessel): boolean {
  return Boolean(vessel && Number.isInteger(vessel.mmsi) && validCoordinates(vessel))
}

export function useLiveVessels(bbox: Bbox, categories: string[]) {
  const [vessels, setVessels] = useState<LiveVessel[]>([])
  const [snapshot, setSnapshot] = useState<LiveVessel[] | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState<'Connecting' | 'Live' | 'Reconnecting'>('Connecting')
  const subscription = JSON.stringify({
    action: 'subscribe', bbox, categories: categories.length ? categories : undefined,
  })
  const latestSubscription = useRef(subscription)
  const socket = useRef<WebSocket | null>(null)

  useEffect(() => {
    latestSubscription.current = subscription
    const debounce = window.setTimeout(() => {
      if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(subscription)
    }, 180)
    return () => window.clearTimeout(debounce)
  }, [subscription])

  useEffect(() => {
    const lifetime = new AbortController()
    let retryTimer: number
    let timeout: number
    let healthTimer: number
    let retries = 0
    let snapshotRequest = 0

    function closeSocket() {
      if (!socket.current) return
      socket.current.onclose = null
      socket.current.onmessage = null
      socket.current.onopen = null
      socket.current.close()
      socket.current = null
    }

    async function loadSnapshot() {
      const request = ++snapshotRequest
      try {
        const signal = AbortSignal.any([lifetime.signal, AbortSignal.timeout(5_000)])
        const response = await fetch(
          R2_PUBLIC_URL.replace(/\/$/, '') + '/live/latest_snapshot.json', { signal },
        )
        if (!response.ok) return
        const frame: LiveFrame = await response.json()
        if (!lifetime.signal.aborted && request === snapshotRequest
          && frame?.type === 'snapshot' && Array.isArray(frame.upserts)) {
          setSnapshot(frame.upserts.filter(validVessel))
        }
      } catch {
        // The next connection failure can retry the snapshot.
      }
    }

    function reconnect() {
      window.clearTimeout(timeout)
      window.clearTimeout(healthTimer)
      closeSocket()
      setStatus('Reconnecting')
      if (R2_PUBLIC_URL) void loadSnapshot()
      retryTimer = window.setTimeout(connect, Math.min(1_000 * 2 ** retries++, 15_000))
    }

    async function apiIsAvailable() {
      try {
        const signal = AbortSignal.any([lifetime.signal, AbortSignal.timeout(4_000)])
        const response = await fetch(API_BASE_URL + '/api/health', { signal, cache: 'no-store' })
        return response.ok && Boolean(response.headers.get('content-type')?.includes('application/json'))
      } catch {
        return false
      }
    }

    async function checkHealth(ws: WebSocket) {
      const available = await apiIsAvailable()
      if (socket.current !== ws) return
      if (available) healthTimer = window.setTimeout(() => void checkHealth(ws), 30_000)
      else reconnect()
    }

    async function connect() {
      const available = !R2_PUBLIC_URL || await apiIsAvailable()
      if (lifetime.signal.aborted) return
      if (!available) {
        reconnect()
        return
      }
      let ws: WebSocket
      try {
        ws = new WebSocket(WS_URL)
      } catch {
        reconnect()
        return
      }
      socket.current = ws
      if (R2_PUBLIC_URL) healthTimer = window.setTimeout(() => void checkHealth(ws), 30_000)
      const visible = new Map<number, LiveVessel>()
      const armTimeout = () => {
        window.clearTimeout(timeout)
        timeout = window.setTimeout(() => ws.close(), 10_000)
      }
      armTimeout()
      ws.onopen = () => ws.send(latestSubscription.current)
      ws.onmessage = ({ data }) => {
        let frame: LiveFrame
        try {
          frame = JSON.parse(data)
          if (!frame || !['snapshot', 'delta'].includes(frame.type)
            || !Array.isArray(frame.upserts) || !Array.isArray(frame.removed)
            || frame.upserts.length + frame.removed.length > 5_000) return
        } catch {
          return
        }
        armTimeout()
        retries = 0
        setStatus('Live')
        snapshotRequest++
        setSnapshot(null)
        if (frame.type === 'snapshot') visible.clear()
        if (frame.type === 'snapshot' || frame.upserts.length || frame.removed.length) {
          for (const mmsi of frame.removed) visible.delete(mmsi)
          for (const vessel of frame.upserts) {
            if (validVessel(vessel)) {
              visible.set(vessel.mmsi, vessel)
            }
          }
          setVessels([...visible.values()])
        }
      }
      ws.onclose = reconnect
    }

    void connect()
    return () => {
      lifetime.abort()
      window.clearTimeout(retryTimer)
      window.clearTimeout(timeout)
      window.clearTimeout(healthTimer)
      closeSocket()
    }
  }, [attempt])

  return {
    vessels: snapshot
      ? snapshot.filter(({ category }) => !categories.length || categories.includes(category ?? ''))
      : vessels,
    status: snapshot ? 'Snapshot Mode (R2)' : status,
    retryLive: () => setAttempt((previous) => previous + 1),
  }
}
