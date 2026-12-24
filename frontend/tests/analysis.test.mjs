import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build } from 'esbuild'

async function load(name) {
  const { outputFiles } = await build({
    entryPoints: [new URL('../src/analysis/' + name + '.ts', import.meta.url).pathname],
    bundle: true, format: 'esm', write: false,
  })
  return import('data:text/javascript;base64,' + Buffer.from(outputFiles[0].text).toString('base64'))
}

const { binLabels, binOf, heatThresholds, cellPolygon, formatTonnes, formatShare } = await load('format')
const { CIVIDIS, rgb } = await load('palette')

test('density bins ignore invalid values and collapse ties, including at the boundary', () => {
  const thresholds = heatThresholds([0, NaN, 1, 1, 4, 4, 4, 10, 10])
  assert.deepEqual(thresholds, [1, 4, 10])
  assert.deepEqual([0, 1, 4, 10, 30].map(v => binOf(v, thresholds)), [0, 1, 2, 3, 3])
  assert.deepEqual(binLabels(thresholds), ['< 1', '1–4', '4–10', '≥ 10'])
  assert.deepEqual(heatThresholds([]), [])
})

test('map cells use longitude first and cividis gets lighter at each step', () => {
  assert.deepEqual(cellPolygon(60, -4, 1), [[-4,60],[-3,60],[-3,61],[-4,61],[-4,60]])
  const luminance = CIVIDIS.map(rgb).map(([r,g,b]) => 0.2126*r + 0.7152*g + 0.0722*b)
  assert.ok(luminance.every((v,i) => !i || v > luminance[i-1]))
})

test('units and missing values stay distinct in both languages', () => {
  assert.equal(formatTonnes(1250), '1.25 kt')
  assert.equal(formatTonnes(1250, 'de'), '1,25 kt')
  assert.equal(formatTonnes(null), '–')
  assert.equal(formatTonnes(0), '0 t')
  assert.match(formatShare(0.25), /^25\s*%$/)
})

test('both languages warn about likely overestimation and compare berth shares', async () => {
  const { copy } = await load('copy')
  assert.match(copy.en.emissionsCaveat, /likely overestimated/)
  assert.match(copy.de.emissionsCaveat, /wahrscheinlich überschätzt/)
  for (const { emissionsCaveat } of Object.values(copy)) {
    assert.match(emissionsCaveat, /17–58 ?%.*5–12 ?%/)
  }
})
