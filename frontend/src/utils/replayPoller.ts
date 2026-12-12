// Replay availability probe and polling, kept free of React so node:test can drive it.
export const UNAVAILABLE_STATUSES = [401, 403, 404]

export interface ReplayPollerOptions<T> {
  url: string
  fetchFn?: typeof fetch
  intervalMs?: number
  onState: (state: T) => void
  onUnavailable: () => void
}

export function createReplayPoller<T>({
  url, fetchFn = (...args) => fetch(...args), intervalMs = 1000, onState, onUnavailable,
}: ReplayPollerOptions<T>) {
  const controller = new AbortController()
  let unavailable = false
  let timer: ReturnType<typeof setInterval> | undefined

  const stopTimer = () => {
    if (timer !== undefined) clearInterval(timer)
    timer = undefined
  }

  async function poll() {
    if (unavailable || controller.signal.aborted) return
    try {
      const response = await fetchFn(url, {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(3000)]),
      })
      if (controller.signal.aborted) return
      if (UNAVAILABLE_STATUSES.includes(response.status)) {
        unavailable = true
        stopTimer()
        onUnavailable()
        return
      }
      if (!response.ok) return
      const result: T = await response.json()
      if (!controller.signal.aborted) onState(result)
    } catch {
      // Live and snapshot modes can run without the replay API.
    }
  }

  return {
    probe: poll,
    // Polls once a second only while the replay bar is open or playing.
    setPolling(enabled: boolean) {
      if (!enabled || unavailable) return stopTimer()
      if (timer === undefined) timer = setInterval(() => void poll(), intervalMs)
    },
    stop() {
      controller.abort()
      stopTimer()
    },
  }
}
