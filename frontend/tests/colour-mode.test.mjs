import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transform } from 'esbuild'
import { readFile } from 'node:fs/promises'

const source = await readFile(new URL('../src/utils/colourMode.ts', import.meta.url), 'utf8')
const { code } = await transform(source, { loader: 'ts', format: 'esm' })
const mod = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
const {
  COLOUR_MODE_KEY, categoryClass, colourModeOrder, loadColourMode, palettes, saveColourMode,
  shipClassColor, shipClasses,
} = mod

// Colour-vision simulation (Machado et al. 2009, severity 1.0, applied in linear RGB) and CIE76 ΔE.
const matrices = {
  deuteranopia: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  protanopia: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  tritanopia: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
}
const linear = (c) => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }
function lab(rgb, matrix) {
  const l = rgb.map(linear)
  const [r, g, b] = matrix
    ? matrix.map((row) => Math.min(1, Math.max(0, row[0] * l[0] + row[1] * l[1] + row[2] * l[2]))) : l
  const f = (t) => t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116
  const fx = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047)
  const fy = f(0.2126 * r + 0.7152 * g + 0.0722 * b)
  const fz = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)]
}
const deltaE = (a, b, matrix) => Math.hypot(...lab(a, matrix).map((v, i) => v - lab(b, matrix)[i]))
function minPair(mode, matrix) {
  let min = { value: Infinity }
  for (let i = 0; i < shipClasses.length; i++) {
    for (let j = i + 1; j < shipClasses.length; j++) {
      const value = deltaE(palettes[mode].classes[shipClasses[i]], palettes[mode].classes[shipClasses[j]], matrix)
      if (value < min.value) min = { value, pair: `${shipClasses[i]}/${shipClasses[j]}` }
    }
  }
  return min
}

const storage = (initial = {}, failing = false) => {
  const data = { ...initial }
  globalThis.window = {
    localStorage: {
      getItem: (key) => { if (failing) throw new Error('blocked'); return key in data ? data[key] : null },
      setItem: (key, value) => { if (failing) throw new Error('blocked'); data[key] = String(value) },
    },
  }
  return data
}

test('maps every AIS category to one of the six visual classes', () => {
  const expected = {
    Cargo: 'cargo', Tanker: 'tanker', Passenger: 'passenger', HighSpeed: 'passenger', Fishing: 'fishing',
    Tug: 'service', Pleasure: 'other', Military: 'other', Other: 'other',
  }
  for (const [category, shipClass] of Object.entries(expected)) assert.equal(categoryClass(category), shipClass)
  assert.equal(categoryClass(null), 'other')
  assert.equal(categoryClass('Unheard-of'), 'other')
})

test('keeps the default palette identical to the original vessel colours', () => {
  assert.deepEqual(shipClassColor('off', 'Cargo'), [245, 158, 11])
  assert.deepEqual(shipClassColor('off', 'Tanker'), [239, 68, 68])
  assert.deepEqual(shipClassColor('off', 'HighSpeed'), [16, 185, 129])
  assert.deepEqual(shipClassColor('off', 'Tug'), [168, 85, 247])
})

test('every mode defines a valid, distinct colour per class and differs from the default', () => {
  for (const mode of colourModeOrder) {
    const colours = shipClasses.map((shipClass) => palettes[mode].classes[shipClass])
    for (const colour of colours) {
      assert.equal(colour.length, 3)
      assert.ok(colour.every((channel) => Number.isInteger(channel) && channel >= 0 && channel <= 255))
    }
    assert.equal(new Set(colours.map(String)).size, shipClasses.length, `${mode} repeats a colour`)
    if (mode !== 'off') assert.notDeepEqual(palettes[mode].classes, palettes.off.classes)
  }
})

test('red-green safe palette keeps classes apart under deuteranopia and protanopia', () => {
  for (const matrix of [matrices.deuteranopia, matrices.protanopia]) {
    const { value, pair } = minPair('red-green', matrix)
    assert.ok(value >= 22, `${pair} only ΔE ${value.toFixed(1)}`)
  }
})

test('blue-yellow safe palette keeps classes apart under tritanopia', () => {
  const { value, pair } = minPair('blue-yellow', matrices.tritanopia)
  assert.ok(value >= 22, `${pair} only ΔE ${value.toFixed(1)}`)
})

test('high contrast palette stays distinguishable under all three simulations', () => {
  for (const matrix of Object.values(matrices)) {
    const { value, pair } = minPair('contrast', matrix)
    assert.ok(value >= 15, `${pair} only ΔE ${value.toFixed(1)}`)
  }
})

test('the original palette fails the red-green check, which is why the modes exist', () => {
  assert.ok(minPair('off', matrices.deuteranopia).value < 22)
})

test('loads the default when nothing or garbage is stored', () => {
  storage()
  assert.equal(loadColourMode(), 'off')
  storage({ [COLOUR_MODE_KEY]: 'sepia' })
  assert.equal(loadColourMode(), 'off')
})

test('persists and restores each mode under osw_colour_mode', () => {
  assert.equal(COLOUR_MODE_KEY, 'osw_colour_mode')
  for (const mode of colourModeOrder) {
    const data = storage()
    saveColourMode(mode)
    assert.equal(data.osw_colour_mode, mode)
    assert.equal(loadColourMode(), mode)
  }
})

test('survives blocked storage on read and write', () => {
  storage({}, true)
  assert.doesNotThrow(() => saveColourMode('contrast'))
  assert.equal(loadColourMode(), 'off')
})
