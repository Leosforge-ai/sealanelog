const env = import.meta.env

export const API_BASE_URL = (env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')
export const WS_URL = env.VITE_WS_URL || API_BASE_URL.replace(/^http/, 'ws') + '/ws/live'
export const R2_PUBLIC_URL = env.VITE_R2_PUBLIC_URL || ''
export const CARTO_STYLE_URL = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json'
  + (env.VITE_CARTO_API_KEY ? '?key=' + encodeURIComponent(env.VITE_CARTO_API_KEY) : '')
