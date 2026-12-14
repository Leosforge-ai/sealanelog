const apiPaths = new Set([
  '/api/health', '/api/vessels', '/api/ports', '/api/anomalies', '/api/voyages',
])

const forwardedHeaders = [
  'accept', 'origin', 'if-none-match', 'if-modified-since',
  'connection', 'upgrade', 'sec-websocket-key', 'sec-websocket-version',
  'sec-websocket-protocol', 'sec-websocket-extensions',
]

export default {
  async fetch(request, env) {
    const { pathname, search } = new URL(request.url)
    const isApi = pathname === '/api' || pathname.startsWith('/api/')
    const isSocket = pathname === '/ws/live'
    if (isApi || isSocket) {
      const isUpgrade = request.headers.get('upgrade')?.toLowerCase() === 'websocket'
      const allowedApi = apiPaths.has(pathname)
        || /^\/api\/(vessels|ports)\/[a-z\d_./-]+$/i.test(pathname)
        || (pathname === '/api/voyages/context' && env.ALLOW_PUBLIC_VOYAGES_CONTEXT === 'true')
      if (request.method !== 'GET' || (isSocket ? !isUpgrade : !allowedApi || isUpgrade)) {
        return Response.json({ error: 'Forbidden' }, { status: 403 })
      }

      const origin = URL.parse(env.API_ORIGIN ?? '')
      if (!origin || origin.protocol !== 'https:' || origin.username || origin.password
          || !env.CF_ACCESS_CLIENT_ID || !env.CF_ACCESS_CLIENT_SECRET) {
        return Response.json({ error: 'Backend proxy is not configured' }, { status: 503 })
      }

      origin.pathname = pathname
      origin.search = search
      origin.hash = ''
      const headers = new Headers()
      for (const name of forwardedHeaders) {
        const value = request.headers.get(name)
        if (value !== null) headers.set(name, value)
      }
      headers.set('CF-Access-Client-Id', env.CF_ACCESS_CLIENT_ID)
      headers.set('CF-Access-Client-Secret', env.CF_ACCESS_CLIENT_SECRET)

      // Access credentials must stay on the configured origin.
      try {
        const response = await fetch(origin, { headers, redirect: 'manual' })
        if (response.status >= 300 && response.status < 400 && response.status !== 304) {
          return Response.json({ error: 'Unexpected backend redirect' }, { status: 502 })
        }
        // A clean 101 keeps the live stream working without any upstream headers: the Access
        // Set-Cookie from the handshake must never reach the browser.
        if (response.status === 101 || response.webSocket) {
          return new Response(null, { status: 101, webSocket: response.webSocket })
        }
        // Never leak upstream cookies or Access tokens to browsers.
        const clean = new Headers(response.headers)
        clean.delete('set-cookie')
        clean.delete('cf-access-jwt-assertion')
        return new Response(response.body, {
          status: response.status, statusText: response.statusText, headers: clean,
        })
      } catch {
        return Response.json({ error: 'Backend unavailable' }, { status: 502 })
      }
    }

    const asset = await env.ASSETS.fetch(request)
    if (asset.status === 404 && ['GET', 'HEAD'].includes(request.method)
        && request.headers.get('accept')?.includes('text/html')) {
      return env.ASSETS.fetch(new Request(new URL('/index.html', request.url), request))
    }
    return asset
  },
}
