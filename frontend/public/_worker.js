const apiPaths = new Set([
  '/api/health', '/api/vessels', '/api/ports', '/api/anomalies', '/api/voyages',
])

const forwardedHeaders = [
  'accept', 'origin', 'if-none-match', 'if-modified-since',
  'connection', 'upgrade', 'sec-websocket-key', 'sec-websocket-version',
  'sec-websocket-protocol', 'sec-websocket-extensions',
]

const contactLimits = { name: 100, email: 200, message: 2000, body: 8192 }
const emailPattern = /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/

// Analysis aggregates are the same for every visitor and change every 6 h: cached at the edge
// by URL alone (never by request headers), for as long as the backend's Cache-Control allows.
const analysisPath = /^\/api\/analysis\/[a-z]+$/

const jsonReply = (body, status) => Response.json(body, { status, headers: { 'cache-control': 'no-store' } })

// Contact form (upstream failures use 424/408, not 5xx: the edge swaps worker 5xx replies for its own error page): Turnstile check, then one email through the Cloudflare Email Service REST API.
// Nothing is stored or logged here; the message only travels to the operator's mailbox.
async function handleContact(request, env) {
  if (request.method !== 'POST') return jsonReply({ error: 'Method not allowed' }, 405)
  if (request.headers.get('origin') !== new URL(request.url).origin) return jsonReply({ error: 'Forbidden' }, 403)
  if (!request.headers.get('content-type')?.toLowerCase().startsWith('application/json')) {
    return jsonReply({ error: 'Unsupported media type' }, 415)
  }
  if (!env.TURNSTILE_SECRET_KEY || !env.EMAIL_API_TOKEN || !env.EMAIL_ACCOUNT_ID
      || !env.CONTACT_FROM || !env.CONTACT_TO) {
    return jsonReply({ error: 'Contact form is not configured' }, 503)
  }

  const raw = await request.text()
  if (raw.length > contactLimits.body) return jsonReply({ error: 'Message too long' }, 413)
  let form
  try { form = JSON.parse(raw) } catch { return jsonReply({ error: 'Invalid request' }, 400) }
  const text = (value, max) => typeof value === 'string' ? value.trim().slice(0, max) : ''
  const name = text(form?.name, contactLimits.name)
  const email = text(form?.email, contactLimits.email)
  const message = text(form?.message, contactLimits.message)
  const token = text(form?.token, 2048)
  // The hidden field is only ever filled by programs: answer as if it worked, send nothing.
  if (text(form?.website, 200)) return jsonReply({ ok: true }, 200)
  if (!emailPattern.test(email) || message.length < 10 || !token) return jsonReply({ error: 'Invalid request' }, 400)

  let stage = 'verify'
  try {
    const check = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ secret: env.TURNSTILE_SECRET_KEY, response: token }),
      signal: AbortSignal.timeout(8000),
    })
    const verdict = await check.json()
    if (!verdict.success || (verdict.hostname && verdict.hostname !== new URL(request.url).hostname)) {
      return jsonReply({ error: 'Bot check failed' }, 403)
    }
    stage = 'send'
    const send = await fetch(
      `https://api.cloudflare.com/client/v4/accounts/${env.EMAIL_ACCOUNT_ID}/email/sending/send`,
      {
        method: 'POST',
        headers: { authorization: `Bearer ${env.EMAIL_API_TOKEN}`, 'content-type': 'application/json' },
        body: JSON.stringify({
          from: env.CONTACT_FROM,
          to: env.CONTACT_TO,
          reply_to: email,
          subject: 'Contact form message',
          text: `Name: ${name || '(not given)'}\nEmail: ${email}\n\n${message}\n`,
        }),
        signal: AbortSignal.timeout(8000),
      },
    )
    if (!send.ok) {
      // Only the numeric Cloudflare error code is returned, so a failure can be traced without exposing details.
      const code = (await send.json().catch(() => null))?.errors?.[0]?.code
      return jsonReply({ error: 'Message could not be sent', stage, upstream: send.status, code }, 424)
    }
  } catch (error) {
    const timedOut = error?.name === 'TimeoutError'
    return jsonReply({ error: 'Message could not be sent', stage, kind: error?.name, timeout: timedOut }, timedOut ? 408 : 424)
  }
  return jsonReply({ ok: true }, 200)
}

export default {
  async fetch(request, env, ctx) {
    const { pathname, search } = new URL(request.url)
    if (pathname === '/api/contact') return handleContact(request, env)
    const isApi = pathname === '/api' || pathname.startsWith('/api/')
    const isSocket = pathname === '/ws/live'
    if (isApi || isSocket) {
      const isUpgrade = request.headers.get('upgrade')?.toLowerCase() === 'websocket'
      const isAnalysis = analysisPath.test(pathname)
      const allowedApi = apiPaths.has(pathname) || isAnalysis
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

      const cache = isAnalysis && !isUpgrade ? globalThis.caches?.default : undefined
      const cacheKey = new Request(new URL(pathname + search, request.url).toString())
      if (cache) {
        const hit = await cache.match(cacheKey)
        if (hit) return hit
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
        // The public health check says only whether the service is up and how many vessels it sees;
        // the full report (storage, feeds, privacy counters) stays on the API itself.
        if (pathname === '/api/health' && response.status === 200) {
          const health = await response.clone().json().catch(() => null)
          if (typeof health?.status === 'string') {
            return jsonReply({ status: health.status, live_vessel_count: health.live_vessel_count }, 200)
          }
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
        const reply = new Response(response.body, {
          status: response.status, statusText: response.statusText, headers: clean,
        })
        if (cache && response.status === 200) {
          const stored = cache.put(cacheKey, reply.clone())
          if (ctx?.waitUntil) ctx.waitUntil(stored)
          else await stored
        }
        return reply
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
