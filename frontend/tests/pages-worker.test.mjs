import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import worker from '../dist/_worker.js'

const request = (path, options) => new Request('https://map.example' + path, options)
const env = {
  API_ORIGIN: 'https://api.example',
  CF_ACCESS_CLIENT_ID: 'test-id',
  CF_ACCESS_CLIENT_SECRET: 'test-secret',
}

test('the production build copies the tracked worker exactly', async () => {
  const read = path => readFile(new URL(path, import.meta.url))
  assert.deepEqual(await read('../dist/_worker.js'), await read('../public/_worker.js'))
})

test('the proxy gates API reads and preserves the upstream WebSocket response', async t => {
  const upgraded = {
    status: 101, webSocket: {}, headers: new Headers({ 'set-cookie': 'CF_Authorization=jwt' }),
  }
  // Node's Response rejects status 101; the Workers runtime accepts it.
  const NativeResponse = globalThis.Response
  const sent = []
  t.mock.method(globalThis, 'Response', class extends NativeResponse {
    constructor(body, init) {
      if (init?.status === 101) {
        sent.push(init)
        super(null, { status: 200 })
      } else super(body, init)
    }
    static json(...args) { return NativeResponse.json(...args) }
  })
  const upstream = t.mock.method(globalThis, 'fetch', async (_url, options) =>
    options.headers.has('upgrade') ? upgraded : new Response(null, { status: 204 }))

  for (const path of ['/api/health', '/api/vessels', '/api/vessels/123',
    '/api/vessels/123/track?hours=24', '/api/vessels/123/history?hours=168',
    '/api/vessels/123/history?from=2026-12-01T00%3A00%3A00Z&to=2026-12-02T00%3A00%3A00Z', '/api/ports', '/api/ports/1/calls',
    '/api/anomalies', '/api/voyages', '/api/analysis/ports/UN:NLAAA', '/api/analysis/lanes/UN:NLAAA/WPI:22']) {
    assert.equal((await worker.fetch(request(path), env)).status, 204)
    assert.equal(String(upstream.mock.calls.at(-1).arguments[0]), env.API_ORIGIN + path)
  }

  for (const [path, method] of [['/api', 'GET'], ['/api/replay', 'GET'],
    ['/api/voyages/context', 'GET'], ['/api/voyages/context/', 'GET'],
    ['/api/vessels/%2e%2e%2fvoyages/context', 'GET'],
    ['/api/ports', 'POST'], ['/api/health', 'HEAD'], ['/ws/live', 'GET']]) {
    const response = await worker.fetch(request(path, { method }), env)
    assert.equal(response.status, 403)
    assert.deepEqual(await response.json(), { error: 'Forbidden' })
  }
  assert.equal(upstream.mock.callCount(), 12)
  const context = request('/api/voyages/context')
  assert.equal((await worker.fetch(context, { ...env, ALLOW_PUBLIC_VOYAGES_CONTEXT: true })).status, 403)
  assert.equal((await worker.fetch(context, { ...env, ALLOW_PUBLIC_VOYAGES_CONTEXT: 'true' })).status, 403)
  assert.equal((await worker.fetch(request('/api/health'), {})).status, 503)

  const response = await worker.fetch(request('/ws/live?bbox=1,2,3,4', {
    headers: {
      Upgrade: 'websocket', Origin: 'https://map.example',
      'CF-Access-Client-Id': 'caller-id', 'CF-Access-Client-Secret': 'caller-secret',
    },
  }), env)
  const [url, options] = upstream.mock.calls.at(-1).arguments
  assert.equal(String(url), 'https://api.example/ws/live?bbox=1,2,3,4')
  assert.equal(options.headers.get('upgrade'), 'websocket')
  assert.equal(options.headers.get('origin'), 'https://map.example')
  assert.equal(options.headers.get('cf-access-client-id'), 'test-id')
  assert.equal(options.headers.get('cf-access-client-secret'), 'test-secret')
  assert.equal(options.redirect, 'manual')
  assert.equal(sent.length, 1)
  assert.deepEqual(Object.keys(sent[0]).sort(), ['status', 'webSocket'])
  assert.equal(sent[0].webSocket, upgraded.webSocket)
  assert.equal(sent[0].headers, undefined)
})

test('the proxy strips upstream cookies and Access tokens from every HTTP response', async t => {
  t.mock.method(globalThis, 'fetch', async url => {
    const status = new URL(url).pathname === '/api/ports' ? 500 : 200
    const headers = new Headers({ 'content-type': 'application/json', 'cf-access-jwt-assertion': 'jwt' })
    headers.append('set-cookie', 'CF_Authorization=test; Path=/')
    headers.append('set-cookie', 'other=1')
    return new Response('{"ok":true}', { status, headers })
  })

  for (const [path, status] of [['/api/health', 200], ['/api/ports', 500]]) {
    const response = await worker.fetch(request(path), env)
    assert.equal(response.status, status)
    assert.equal(response.headers.has('set-cookie'), false)
    assert.equal(response.headers.get('set-cookie'), null)
    assert.equal(response.headers.has('cf-access-jwt-assertion'), false)
    assert.equal(response.headers.get('content-type'), 'application/json')
    assert.equal(await response.text(), '{"ok":true}')
  }
})

test('analysis reads are proxied, cached at the edge by URL, and stripped of cookies', async t => {
  const stored = new Map()
  globalThis.caches = {
    default: {
      async match(key) { return stored.get(key.url)?.clone() },
      async put(key, response) {
        assert.equal(response.headers.has('set-cookie'), false)
        stored.set(key.url, response)
      },
    },
  }
  t.after(() => { delete globalThis.caches })
  const upstream = t.mock.method(globalThis, 'fetch', async () => {
    const headers = new Headers({
      'content-type': 'application/json', 'cache-control': 'public, s-maxage=3600', etag: '"a"',
    })
    headers.append('set-cookie', 'CF_Authorization=test; Path=/')
    return new Response('{"summary":1}', { status: 200, headers })
  })
  const waited = []
  const ctx = { waitUntil: promise => waited.push(promise) }
  const path = '/api/analysis/summary?window=7d&variant=cleared'
  const first = await worker.fetch(request(path, { headers: { cookie: 'a=b' } }), env, ctx)
  assert.equal(first.status, 200)
  assert.equal(first.headers.has('set-cookie'), false)
  assert.equal(await first.text(), '{"summary":1}')
  await Promise.all(waited)
  assert.equal(String(upstream.mock.calls[0].arguments[0]), env.API_ORIGIN + path)
  assert.equal(upstream.mock.calls[0].arguments[1].headers.has('cookie'), false)
  const second = await worker.fetch(request(path), env, ctx)
  assert.equal(await second.text(), '{"summary":1}')
  assert.equal(upstream.mock.callCount(), 1)
  assert.deepEqual([...stored.keys()], ['https://map.example' + path])
  // Another query is another cache entry.
  await worker.fetch(request('/api/analysis/summary?window=30d'), env, ctx)
  assert.equal(upstream.mock.callCount(), 2)

  for (const blocked of ['/api/analysis', '/api/analysis/', '/api/analysis/summary/x',
    '/api/analysis/%2e%2e', '/api/analysis/../voyages/context', '/api/replay',
    '/api/voyages/context']) {
    const response = await worker.fetch(request(blocked), env, ctx)
    assert.equal(response.status, 403, blocked)
    assert.equal(response.headers.has('set-cookie'), false)
  }
  const post = await worker.fetch(request('/api/analysis/summary', { method: 'POST' }), env, ctx)
  assert.equal(post.status, 403)
  assert.equal(upstream.mock.callCount(), 2)
})

test('missing HTML routes use the SPA while assets retain their status', async () => {
  const ASSETS = {
    async fetch(input) {
      const path = new URL(input.url).pathname
      return path === '/index.html' ? new Response('SPA') : new Response(null, { status: 404 })
    },
  }
  const page = await worker.fetch(request('/map/fleet', { headers: { Accept: 'text/html' } }), { ASSETS })
  assert.equal(await page.text(), 'SPA')
  assert.equal((await worker.fetch(request('/missing.js'), { ASSETS })).status, 404)
})

test('_routes.json sends only /api and /ws to the worker and ships in dist', async () => {
  const read = path => readFile(new URL(path, import.meta.url), 'utf8')
  const built = JSON.parse(await read('../dist/_routes.json'))
  assert.deepEqual(built, JSON.parse(await read('../public/_routes.json')))
  assert.equal(built.version, 1)
  assert.deepEqual(built.include, ['/api/*', '/ws/*'])
  assert.deepEqual(built.exclude, [])
})

const contactEnv = {
  ...env,
  TURNSTILE_SECRET_KEY: 'ts-secret', EMAIL_API_TOKEN: 'mail-token', EMAIL_ACCOUNT_ID: 'acct1',
  CONTACT_FROM: 'noreply@example.org', CONTACT_TO: 'owner@example.org',
}
const contactRequest = (body, headers = {}) => request('/api/contact', {
  method: 'POST',
  headers: { origin: 'https://map.example', 'content-type': 'application/json', ...headers },
  body: typeof body === 'string' ? body : JSON.stringify(body),
})
const goodForm = { name: 'Ada', email: 'ada@example.com', message: 'Hello, a question about a port.', website: '', token: 'tok' }

test('the contact form checks the bot token, then sends one email and stores nothing', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([String(url), options])
    if (String(url).includes('siteverify')) return Response.json({ success: true, hostname: 'map.example' })
    return Response.json({ success: true, result: { message_id: 'm1' } })
  })
  const response = await worker.fetch(contactRequest(goodForm), contactEnv)
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { ok: true })
  assert.equal(calls.length, 2)
  assert.equal(calls[0][0], 'https://challenges.cloudflare.com/turnstile/v0/siteverify')
  const verify = new URLSearchParams(String(calls[0][1].body))
  assert.equal(verify.get('secret'), 'ts-secret')
  assert.equal(verify.get('response'), 'tok')
  assert.equal(verify.has('remoteip'), false)
  assert.equal(calls[1][0], 'https://api.cloudflare.com/client/v4/accounts/acct1/email/sending/send')
  assert.equal(calls[1][1].headers.authorization, 'Bearer mail-token')
  const mail = JSON.parse(calls[1][1].body)
  assert.equal(mail.from, 'noreply@example.org')
  assert.equal(mail.to, 'owner@example.org')
  assert.equal(mail.reply_to, 'ada@example.com')
  assert.match(mail.text, /Email: ada@example\.com/)
  assert.match(mail.text, /a question about a port/)
  assert.doesNotMatch(mail.subject, /[\r\n]/)
})

test('the contact form rejects bad requests without sending anything', async t => {
  const upstream = t.mock.method(globalThis, 'fetch', async url =>
    String(url).includes('siteverify') ? Response.json({ success: false }) : Response.json({ success: true }))
  const status = async (req, e = contactEnv) => (await worker.fetch(req, e)).status

  assert.equal(await status(request('/api/contact')), 405)
  assert.equal(await status(contactRequest(goodForm, { origin: 'https://evil.example' })), 403)
  assert.equal(await status(contactRequest(goodForm, { 'content-type': 'text/plain' })), 415)
  assert.equal(await status(contactRequest('not json')), 400)
  assert.equal(await status(contactRequest({ ...goodForm, email: 'nope' })), 400)
  assert.equal(await status(contactRequest({ ...goodForm, message: 'short' })), 400)
  assert.equal(await status(contactRequest({ ...goodForm, token: '' })), 400)
  assert.equal(await status(contactRequest({ ...goodForm, message: 'x'.repeat(9000) })), 413)
  assert.equal(await status(contactRequest(goodForm), env), 503)
  assert.equal(upstream.mock.callCount(), 0)

  // A failed bot check never reaches the email API.
  assert.equal(await status(contactRequest(goodForm)), 403)
  assert.equal(upstream.mock.callCount(), 1)

  // The hidden honeypot field looks like success but sends nothing.
  assert.equal(await status(contactRequest({ ...goodForm, website: 'http://spam.example' })), 200)
  assert.equal(upstream.mock.callCount(), 1)
})

test('the contact form reports a failing email service as a 424, not a 5xx the edge would replace', async t => {
  t.mock.method(globalThis, 'fetch', async url => String(url).includes('siteverify')
    ? Response.json({ success: true, hostname: 'map.example' }) : Response.json({ success: false }, { status: 403 }))
  assert.equal((await worker.fetch(contactRequest(goodForm), contactEnv)).status, 424)
  t.mock.method(globalThis, 'fetch', async () => { throw new Error('network') })
  assert.equal((await worker.fetch(contactRequest(goodForm), contactEnv)).status, 424)
})

test('the public health check hides the storage, feed and privacy details', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    status: 'ok', lake_mode: 'r2', lake_base_uri: 'r2://secret-bucket', live_vessel_count: 123,
    active_feeds: ['barentswatch'], privacy_dropped: { military: 1 }, port_count: 5, mrv_vessel_count: 7,
  }))
  const response = await worker.fetch(request('/api/health'), env)
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { status: 'ok', live_vessel_count: 123 })
})
