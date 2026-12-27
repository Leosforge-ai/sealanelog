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

test('paths without a file keep the 404 of Pages (404.html), for pages and assets alike', async () => {
  const ASSETS = {
    async fetch(input) {
      const path = new URL(input.url).pathname
      return path === '/about' ? new Response('About') : new Response('Not found page', { status: 404 })
    },
  }
  const missing = await worker.fetch(request('/map/fleet', { headers: { Accept: 'text/html' } }), { ASSETS })
  assert.equal(missing.status, 404)
  assert.equal(await missing.text(), 'Not found page')
  assert.equal(await (await worker.fetch(request('/about', { headers: { Accept: 'text/html' } }), { ASSETS })).text(), 'About')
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

test('the public health check hides the storage, feed and privacy details', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    status: 'ok', lake_mode: 'r2', lake_base_uri: 'r2://secret-bucket', live_vessel_count: 123,
    active_feeds: ['barentswatch'], privacy_dropped: { military: 1 }, port_count: 5, mrv_vessel_count: 7,
  }))
  const response = await worker.fetch(request('/api/health'), env)
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { status: 'ok', live_vessel_count: 123 })
})
