const apiPaths = new Set([
  '/api/health', '/api/vessels', '/api/ports', '/api/anomalies', '/api/voyages',
])

const forwardedHeaders = [
  'accept', 'origin', 'if-none-match', 'if-modified-since',
  'connection', 'upgrade', 'sec-websocket-key', 'sec-websocket-version',
  'sec-websocket-protocol', 'sec-websocket-extensions',
]

// Contact form (docs/CONTACT_FORM_STANDARD.md): a plain HTML form posts here, Turnstile is checked, then one email goes out through the Cloudflare Email Service REST API.
// Nothing is stored or logged. Every outcome is a 303 redirect to a static page of the app (/contact/sent, /contact/error?code=N), never a 5xx the edge would replace.
// Pages settings: SEALANELOG_EMAIL_API_KEY (secret, Email Sending only; the older name EMAIL_API_TOKEN is read if it is missing),
// SEALANELOG_TURNSTILE_SECRET_KEY (secret; the older name TURNSTILE_SECRET_KEY is read if it is missing), EMAIL_ACCOUNT_ID.
const ACCENT = '#4f8ef3' // the Cut mark colour of this site, the small accent of the mail
const SITE = 'SeaLaneLog'
const FROM = 'noreply@contact-form.leosforge.xyz' // the one sending domain of all Leosforge sites (docs/CONTACT_FORM_STANDARD.md)
const TO = 'contact@leosforge.xyz'
const FIELDS = new Set(['name', 'email', 'message', 'website', 'cf-turnstile-response'])
const MAX_BODY = 24576 // 2,000 characters percent-encoded as 3-byte UTF-8, plus the other fields and the token
const MAX = { name: 100, email: 254, message: 2000, token: 2048 }
const MIN_MESSAGE = 10
const TIMEOUT_MS = 8000
const address = /^[^\s@<>"',;]+@[^\s@<>"',;]+\.[^\s@<>"',;]+$/
// The message may hold line breaks and tabs; name and email may not hold any control character.
const control = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/
const strict = /[\u0000-\u001f\u007f-\u009f]/

// --- Mail format (docs/CONTACT_FORM_STANDARD.md, "Sending", Body): one text part and one simple HTML part, the same in every Leosforge form. ---
// No images, no remote resources, no tracking; every visitor input is HTML-escaped; the message keeps its line breaks.
const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
const LANGUAGES = { de: 'Deutsch', en: 'English' }
const berlinTime = (date) => new Intl.DateTimeFormat('de-DE', { timeZone: 'Europe/Berlin', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(date) + ' (Europe/Berlin)'

function mailContent({ site, accent, host, name, email, lang, message, when = new Date() }) {
  const rows = [['Name', name || '(keine Angabe / not given)'], ['E-Mail', email]]
  if (LANGUAGES[lang]) rows.push(['Sprache', LANGUAGES[lang]])
  rows.push(['Zeit', berlinTime(when)])
  const footer = [`Gesendet über das Kontaktformular auf ${host}. Antworten geht an den Absender (Reply-To).`, 'Die Seite speichert diese Nachricht nicht. Nach Erledigung löschen, spätestens 3 Monate nach dem letzten Kontakt (siehe /datenschutz).']
  const width = Math.max(...rows.map(([label]) => label.length)) + 2
  const text = [`${site} Kontaktformular`, '='.repeat(`${site} Kontaktformular`.length), '',
    ...rows.map(([label, value]) => `${`${label}:`.padEnd(width)}${value}`), '', 'Nachricht', '---------', message, '', '--', ...footer].join('\n')

  const wrap = 'word-break:break-word;overflow-wrap:anywhere'
  const cell = 'padding:4px 0;font:15px/1.5 Arial,Helvetica,sans-serif'
  const fields = rows.map(([label, value]) => `<tr><td class="mu" style="${cell};color:#6b6c70;width:86px;vertical-align:top">${label}</td><td class="tx" style="${cell};color:#17181a;${wrap}">${label === 'E-Mail' && !/[?%]/.test(value) ? `<a href="mailto:${escapeHtml(value)}" style="color:#1a5fd0">${escapeHtml(value)}</a>` : escapeHtml(value)}</td></tr>`).join('')
  const html = `<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark"><title>${escapeHtml(site)} Kontaktformular</title>
<style>:root{color-scheme:light dark;supported-color-schemes:light dark}@media (prefers-color-scheme:dark){.bg{background:#111214!important}.card{background:#1b1c1f!important}.tx{color:#ececec!important}.mu{color:#a6a7ab!important}.msg{background:#26272b!important;color:#ececec!important}a{color:#8ab4ff!important}}</style></head>
<body class="bg" style="margin:0;padding:0;background:#f4f4f2"><table role="presentation" class="bg" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f2"><tr><td align="center" style="padding:20px 12px">
<table role="presentation" class="card" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;table-layout:fixed;background:#ffffff;border-top:5px solid ${accent};border-radius:6px">
<tr><td style="padding:20px 24px 8px"><div class="tx" style="font:bold 20px/1.3 Arial,Helvetica,sans-serif;color:#17181a">${escapeHtml(site)}</div><div class="mu" style="font:14px/1.4 Arial,Helvetica,sans-serif;color:#6b6c70">Neue Nachricht über das Kontaktformular</div></td></tr>
<tr><td style="padding:8px 24px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed">${fields}</table></td></tr>
<tr><td style="padding:8px 24px 4px"><div class="mu" style="font:bold 13px/1.4 Arial,Helvetica,sans-serif;color:#6b6c70;text-transform:uppercase;letter-spacing:.06em;padding-bottom:6px">Nachricht</div><div class="msg" style="background:#f4f4f2;border-left:4px solid ${accent};padding:12px 14px;font:16px/1.55 Arial,Helvetica,sans-serif;color:#17181a;white-space:pre-wrap;${wrap}">${escapeHtml(message).replace(/\n/g, '<br>')}</div></td></tr>
<tr><td class="mu" style="padding:16px 24px 20px;font:12px/1.5 Arial,Helvetica,sans-serif;color:#6b6c70">${footer.map(escapeHtml).join('<br>')}</td></tr>
</table></td></tr></table></body></html>`
  return { text, html }
}
// --- end of the mail format ---

function redirect(request, ok, code) {
  const page = ok ? '/contact/sent' : `/contact/error?code=${code}`
  return new Response(null, {
    status: 303,
    headers: { location: new URL(page, request.url).toString(), 'cache-control': 'no-store' },
  })
}

// Reads at most `limit` bytes; null when the body is longer or not valid UTF-8.
async function readBody(request, limit) {
  const declared = Number(request.headers.get('content-length'))
  if (Number.isFinite(declared) && declared > limit) return null
  const reader = request.body?.getReader()
  if (!reader) return ''
  const chunks = []
  let size = 0
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit) { await reader.cancel().catch(() => {}); return null }
      chunks.push(value)
    }
  } catch { return null } // the client dropped the connection mid-upload
  const bytes = new Uint8Array(size)
  let at = 0
  for (const chunk of chunks) { bytes.set(chunk, at); at += chunk.byteLength }
  try { return new TextDecoder('utf-8', { fatal: true }).decode(bytes) } catch { return null }
}

// Failure codes (in the address of the error page, never a 5xx): 400 invalid fields, 403 bot check failed or wrong
// origin, 408 timeout, 413 too large or not UTF-8, 415 not a form post, 424 no usable answer from a service,
// 412 not configured, or Cloudflare's own API error code (four digits or more).
async function handleContact(request, env) {
  if (request.method !== 'POST') return new Response('Method not allowed', { status: 405, headers: { allow: 'POST' } })
  if (request.headers.get('origin') !== new URL(request.url).origin) return redirect(request, false, 403)
  if (!request.headers.get('content-type')?.toLowerCase().startsWith('application/x-www-form-urlencoded')) {
    return redirect(request, false, 415)
  }
  const raw = await readBody(request, MAX_BODY)
  if (raw === null) return redirect(request, false, 413)
  const form = new URLSearchParams(raw)

  const token = env.SEALANELOG_EMAIL_API_KEY || env.EMAIL_API_TOKEN
  const secret = (env.SEALANELOG_TURNSTILE_SECRET_KEY || env.TURNSTILE_SECRET_KEY)
  const account = env.EMAIL_ACCOUNT_ID
  if (!/^[!-~]+$/.test(token ?? '') || !/^[!-~]+$/.test(secret ?? '') || !/^[0-9a-f]{32}$/.test(account ?? '')) {
    return redirect(request, false, 412)
  }
  const keys = [...form.keys()]
  if (new Set(keys).size !== keys.length || keys.some(key => !FIELDS.has(key))) return redirect(request, false, 400)
  // The hidden field is only ever filled by programs: answer as if it worked, send nothing.
  if (form.get('website')) return redirect(request, true)

  const name = (form.get('name') ?? '').trim()
  const email = (form.get('email') ?? '').trim()
  const message = (form.get('message') ?? '').replace(/\r\n?/g, '\n').trim()
  const challenge = form.get('cf-turnstile-response') ?? ''
  if (message.length < MIN_MESSAGE || message.length > MAX.message || control.test(message)
      || name.length > MAX.name || strict.test(name)
      || !email || email.length > MAX.email || strict.test(email) || !address.test(email)) return redirect(request, false, 400)

  // No token (the widget was not solved, or was drawn again just before sending) is a failed bot check, not bad input.
  if (!challenge || challenge.length > MAX.token) return redirect(request, false, 403)

  try {
    const check = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ secret, response: challenge }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    const verdict = await check.json().catch(() => null)
    if (!verdict) return redirect(request, false, 424)
    // Siteverify names the hostname the widget was solved on; an answer without this site's hostname is refused too.
    if (verdict.success !== true || verdict.hostname !== new URL(request.url).hostname) {
      return redirect(request, false, 403)
    }
    const send = await fetch(`https://api.cloudflare.com/client/v4/accounts/${account}/email/sending/send`, {
      method: 'POST',
      headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
      body: JSON.stringify({
        from: FROM,
        to: TO,
        reply_to: email,
        subject: `${SITE} Kontaktformular`,
        ...mailContent({ site: SITE, accent: ACCENT, host: new URL(request.url).hostname, name, email, lang: null, message }),
      }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    if (!send.ok) {
      const code = (await send.json().catch(() => null))?.errors?.[0]?.code
      return redirect(request, false, Number.isSafeInteger(code) && code >= 1000 ? code : 424)
    }
  } catch (error) {
    return redirect(request, false, error?.name === 'TimeoutError' ? 408 : 424)
  }
  return redirect(request, true)
}

// Analysis aggregates are the same for every visitor and change every 6 h: cached at the edge
// by URL alone (never by request headers), for as long as the backend's Cache-Control allows.
const analysisPath = /^\/api\/analysis\/[a-z]+$/

const jsonReply = (body, status) => Response.json(body, { status, headers: { 'cache-control': 'no-store' } })

export default {
  async fetch(request, env, ctx) {
    const { pathname, search } = new URL(request.url)
    if (pathname === '/api/contact') return handleContact(request, env)
    const isApi = pathname === '/api' || pathname.startsWith('/api/')
    const isSocket = pathname === '/ws/live'
    if (isApi || isSocket) {
      const isUpgrade = request.headers.get('upgrade')?.toLowerCase() === 'websocket'
      const isAnalysis = analysisPath.test(pathname)
        || /^\/api\/analysis\/(?:ports\/[\w:-]+|lanes\/[\w:-]+\/[\w:-]+)$/.test(pathname)
      const allowedApi = apiPaths.has(pathname) || isAnalysis
        || /^\/api\/(vessels|ports)\/[a-z\d_./-]+$/i.test(pathname)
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
