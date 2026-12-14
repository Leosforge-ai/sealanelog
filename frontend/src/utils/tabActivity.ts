// Tab visibility and health-probe rules, kept free of React so node:test can drive them.
export const HIDDEN_CLOSE_MS = 60_000
export const STREAM_SILENCE_MS = 10_000

export interface VisibilityTarget {
  visibilityState: string
  addEventListener(type: 'visibilitychange', listener: () => void): void
  removeEventListener(type: 'visibilitychange', listener: () => void): void
}

export interface VisibilityGateOptions {
  onHidden: () => void
  // Fires once if the tab stays hidden for longMs.
  onLongHidden: () => void
  // longHidden is true when onLongHidden already fired for this hidden spell.
  onVisible: (longHidden: boolean) => void
  longMs?: number
}

export function createVisibilityGate(target: VisibilityTarget, options: VisibilityGateOptions) {
  const { onHidden, onLongHidden, onVisible, longMs = HIDDEN_CLOSE_MS } = options
  let timer: ReturnType<typeof setTimeout> | undefined
  let longHidden = false
  let wasHidden = target.visibilityState === 'hidden'

  const arm = () => {
    timer = setTimeout(() => {
      timer = undefined
      longHidden = true
      onLongHidden()
    }, longMs)
  }
  const change = () => {
    const hidden = target.visibilityState === 'hidden'
    if (hidden === wasHidden) return
    wasHidden = hidden
    if (hidden) {
      onHidden()
      arm()
      return
    }
    if (timer !== undefined) clearTimeout(timer)
    timer = undefined
    const wasLong = longHidden
    longHidden = false
    onVisible(wasLong)
  }
  target.addEventListener('visibilitychange', change)
  if (wasHidden) arm()
  return {
    isHidden: () => target.visibilityState === 'hidden',
    dispose() {
      target.removeEventListener('visibilitychange', change)
      if (timer !== undefined) clearTimeout(timer)
      timer = undefined
    },
  }
}

// /api/health is only worth a worker call when the stream cannot vouch for the API:
// after a disconnect, or once frames have been silent past the stream timeout.
export function shouldProbeHealth(state: {
  hidden: boolean
  connected: boolean
  lastFrameAt: number
  now: number
  silenceMs?: number
}): boolean {
  if (state.hidden) return false
  if (!state.connected) return true
  return state.now - state.lastFrameAt > (state.silenceMs ?? STREAM_SILENCE_MS)
}

// Photo recognition is hidden in production builds, because the public proxy blocks /api/recognize.
// Local dev always shows it; a deployment that serves the endpoint sets VITE_RECOGNITION_OFFERED=true.
export function recognitionOffered(env: { DEV?: boolean; VITE_RECOGNITION_OFFERED?: string }): boolean {
  return Boolean(env.DEV) || env.VITE_RECOGNITION_OFFERED === 'true'
}

// Replay is probed in local dev, where the API allows it. Production builds only probe
// when the deployment explicitly offers replay, so a page load makes no 403 call.
export function replayOffered(env: { DEV?: boolean; VITE_REPLAY_OFFERED?: string }): boolean {
  return Boolean(env.DEV) || env.VITE_REPLAY_OFFERED === 'true'
}
