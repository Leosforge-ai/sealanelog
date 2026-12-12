const env = import.meta.env

// Dev falls back to the local API; production defaults to the page's own origin so
// a missing variable can never point browsers at localhost.
const isLocalUrl = (url: string) => /^(https?|wss?):\/\/(localhost|127\.0\.0\.1)(:|\/|$)/.test(url)
const configured = (value: string | undefined) => (env.PROD && value && isLocalUrl(value) ? '' : value || '')

export const API_BASE_URL = (configured(env.VITE_API_BASE_URL) || (env.DEV ? 'http://localhost:8007' : '')).replace(/\/$/, '')

function defaultWsUrl(): string {
  if (API_BASE_URL) return API_BASE_URL.replace(/^http/, 'ws') + '/ws/live'
  const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${window.location.host}/ws/live`
}

export const WS_URL = configured(env.VITE_WS_URL) || defaultWsUrl()
export const R2_PUBLIC_URL = env.VITE_R2_PUBLIC_URL || ''
export const CARTO_STYLE_URL = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json'
  + (env.VITE_CARTO_API_KEY ? '?key=' + encodeURIComponent(env.VITE_CARTO_API_KEY) : '')
