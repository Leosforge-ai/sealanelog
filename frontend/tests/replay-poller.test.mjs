import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transform } from 'esbuild'
import { readFile } from 'node:fs/promises'

const source = await readFile(new URL('../src/utils/replayPoller.ts', import.meta.url), 'utf8')
const { code } = await transform(source, { loader: 'ts', format: 'esm' })
const { createReplayPoller } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))

const setup = (status, body = { configured: true, active: false, playing: false }) => {
  const calls = []
  const states = []
  let unavailable = 0
  const poller = createReplayPoller({
    url: '/api/replay', intervalMs: 10,
    fetchFn: async (url) => {
      calls.push(url)
      return new Response(status === 200 ? JSON.stringify(body) : null, { status })
    },
    onState: (state) => states.push(state),
    onUnavailable: () => { unavailable += 1 },
  })
  return { poller, calls, states, unavailable: () => unavailable }
}
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

for (const status of [401, 403, 404]) {
  test(`a ${status} probe marks replay unavailable and halts polling after one request`, async () => {
    const { poller, calls, unavailable } = setup(status)
    await poller.probe()
    poller.setPolling(true)
    await wait(80)
    poller.stop()
    assert.equal(calls.length, 1)
    assert.equal(unavailable(), 1)
  })
}

test('a 403 that arrives while the interval runs clears it', async () => {
  const { poller, calls } = setup(403)
  poller.setPolling(true)
  await wait(80)
  poller.stop()
  assert.equal(calls.length, 1)
})

test('an available replay API polls only while the bar is open or playing', async () => {
  const { poller, calls, states } = setup(200)
  await poller.probe()
  await wait(50)
  assert.equal(calls.length, 1, 'no background polling while closed')
  poller.setPolling(true)
  await wait(65)
  const open = calls.length
  assert.ok(open >= 4, `polled while open (${open})`)
  poller.setPolling(false)
  await wait(50)
  assert.equal(calls.length, open, 'polling stops when closed')
  assert.equal(states.length, open)
  poller.stop()
})

test('stop aborts further requests', async () => {
  const { poller, calls } = setup(200)
  poller.setPolling(true)
  poller.stop()
  await poller.probe()
  await wait(40)
  assert.equal(calls.length, 0)
})
