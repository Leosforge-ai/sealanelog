import { useEffect, useRef, useState } from 'react'
import { WS_URL } from '../config'
import { validCoordinates, type Bbox, type LiveFrame, type LiveVessel } from '../types/maritime'

export function useLiveVessels(bbox: Bbox, categories: string[]) {
  const [vessels, setVessels] = useState<LiveVessel[]>([])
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
    let retryTimer: number
    let timeout: number
    let retries = 0

    function reconnect() {
      window.clearTimeout(timeout)
      setStatus('Reconnecting')
      retryTimer = window.setTimeout(connect, Math.min(1_000 * 2 ** retries++, 15_000))
    }

    function connect() {
      let ws: WebSocket
      try {
        ws = new WebSocket(WS_URL)
      } catch {
        reconnect()
        return
      }
      socket.current = ws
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
        if (frame.type === 'snapshot') visible.clear()
        if (frame.type === 'snapshot' || frame.upserts.length || frame.removed.length) {
          for (const mmsi of frame.removed) visible.delete(mmsi)
          for (const vessel of frame.upserts) {
            if (vessel && Number.isInteger(vessel.mmsi) && validCoordinates(vessel)) {
              visible.set(vessel.mmsi, vessel)
            }
          }
          setVessels([...visible.values()])
        }
      }
      ws.onclose = reconnect
    }

    connect()
    return () => {
      window.clearTimeout(retryTimer)
      window.clearTimeout(timeout)
      if (socket.current) {
        socket.current.onclose = null
        socket.current.onmessage = null
        socket.current.onopen = null
        socket.current.close()
        socket.current = null
      }
    }
  }, [])

  return { vessels, status }
}
