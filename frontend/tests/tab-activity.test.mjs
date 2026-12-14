import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transform } from 'esbuild'
import { readFile } from 'node:fs/promises'

const source = await readFile(new URL('../src/utils/tabActivity.ts', import.meta.url), 'utf8')
const { code } = await transform(source, { loader: 'ts', format: 'esm' })
const { createVisibilityGate, shouldProbeHealth, replayOffered } =
  await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// A real EventTarget with a settable visibilityState, standing in for document.
const tab = (state = 'visible') => {
  const target = new EventTarget()
  target.visibilityState = state
  const set = (next) => {
    target.visibilityState = next
    target.dispatchEvent(new Event('visibilitychange'))
  }
  return { target, set }
}
const record = (target, longMs) => {
  const events = []
  const gate = createVisibilityGate(target, {
    longMs,
    onHidden: () => events.push('hidden'),
    onLongHidden: () => events.push('long'),
    onVisible: (long) => events.push(long ? 'visible-after-long' : 'visible'),
  })
  return { events, gate }
}

test('a short hidden spell pauses then resumes without a long-hidden close', async () => {
  const { target, set } = tab()
  const { events, gate } = record(target, 40)
  set('hidden')
  assert.equal(gate.isHidden(), true)
  set('visible')
  await wait(80)
  gate.dispose()
  assert.deepEqual(events, ['hidden', 'visible'])
})

test('staying hidden past the limit fires once and the return reports it', async () => {
  const { target, set } = tab()
  const { events, gate } = record(target, 30)
  set('hidden')
  await wait(90)
  set('visible')
  gate.dispose()
  assert.deepEqual(events, ['hidden', 'long', 'visible-after-long'])
})

test('a tab that starts hidden still reaches the long-hidden state', async () => {
  const { target, set } = tab('hidden')
  const { events, gate } = record(target, 30)
  await wait(80)
  set('visible')
  gate.dispose()
  assert.deepEqual(events, ['long', 'visible-after-long'])
})

test('dispose stops all events', async () => {
  const { target, set } = tab()
  const { events, gate } = record(target, 20)
  set('hidden')
  gate.dispose()
  await wait(60)
  set('visible')
  assert.deepEqual(events, ['hidden'])
})

test('health is not probed while frames flow, hidden, or only briefly quiet', () => {
  const base = { hidden: false, connected: true, lastFrameAt: 1_000, silenceMs: 10_000 }
  assert.equal(shouldProbeHealth({ ...base, now: 1_500 }), false)
  assert.equal(shouldProbeHealth({ ...base, now: 11_000 }), false)
  assert.equal(shouldProbeHealth({ ...base, now: 31_000, hidden: true }), false)
  assert.equal(shouldProbeHealth({ ...base, now: 31_000, hidden: true, connected: false }), false)
})

test('health is probed once the stream is silent past the timeout or after a disconnect', () => {
  const base = { hidden: false, connected: true, lastFrameAt: 1_000, silenceMs: 10_000 }
  assert.equal(shouldProbeHealth({ ...base, now: 11_001 }), true)
  assert.equal(shouldProbeHealth({ ...base, now: 1_100, connected: false }), true)
})

test('replay is probed in dev or when explicitly offered, never by default in production', () => {
  assert.equal(replayOffered({ DEV: true }), true)
  assert.equal(replayOffered({ DEV: false }), false)
  assert.equal(replayOffered({}), false)
  assert.equal(replayOffered({ DEV: false, VITE_REPLAY_OFFERED: 'true' }), true)
  assert.equal(replayOffered({ DEV: false, VITE_REPLAY_OFFERED: 'false' }), false)
})
