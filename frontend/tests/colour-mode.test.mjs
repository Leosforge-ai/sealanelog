import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transform } from 'esbuild'
import { readFile } from 'node:fs/promises'

const source = await readFile(new URL('../src/utils/colourMode.ts', import.meta.url), 'utf8')
const { code } = await transform(source, { loader: 'ts', format: 'esm' })
const mod = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
const {
  COLOUR_MODE_KEY, categoryClass, hullPaths, colourModeOrder, loadColourMode, palettes, saveColourMode,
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
// CIEDE2000 (Sharma et al. reference formulation).
function ciede2000(l1, l2) {
  const [L1, a1, b1] = l1, [L2, a2, b2] = l2, rad = Math.PI / 180
  const C1 = Math.hypot(a1, b1), C2 = Math.hypot(a2, b2), Cb = (C1 + C2) / 2
  const G = 0.5 * (1 - Math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
  const a1p = (1 + G) * a1, a2p = (1 + G) * a2, C1p = Math.hypot(a1p, b1), C2p = Math.hypot(a2p, b2)
  const hue = (b, a) => { const x = Math.atan2(b, a) / rad; return x < 0 ? x + 360 : x }
  const h1 = hue(b1, a1p), h2 = hue(b2, a2p)
  const dL = L2 - L1, dC = C2p - C1p
  let dh = h2 - h1
  if (C1p * C2p === 0) dh = 0; else if (dh > 180) dh -= 360; else if (dh < -180) dh += 360
  const dH = 2 * Math.sqrt(C1p * C2p) * Math.sin(dh / 2 * rad)
  const Lb = (L1 + L2) / 2, Cpb = (C1p + C2p) / 2
  let hb = h1 + h2
  if (C1p * C2p !== 0) hb = Math.abs(h1 - h2) <= 180 ? hb / 2 : (hb + (hb < 360 ? 360 : -360)) / 2
  const T = 1 - 0.17 * Math.cos((hb - 30) * rad) + 0.24 * Math.cos(2 * hb * rad)
    + 0.32 * Math.cos((3 * hb + 6) * rad) - 0.2 * Math.cos((4 * hb - 63) * rad)
  const dt = 30 * Math.exp(-(((hb - 275) / 25) ** 2)), Rc = 2 * Math.sqrt(Cpb ** 7 / (Cpb ** 7 + 25 ** 7))
  const Sl = 1 + 0.015 * (Lb - 50) ** 2 / Math.sqrt(20 + (Lb - 50) ** 2), Sc = 1 + 0.045 * Cpb, Sh = 1 + 0.015 * Cpb * T
  const Rt = -Math.sin(2 * dt * rad) * Rc
  return Math.sqrt((dL / Sl) ** 2 + (dC / Sc) ** 2 + (dH / Sh) ** 2 + Rt * (dC / Sc) * (dH / Sh))
}
const deltaE = (a, b, matrix) => ciede2000(lab(a, matrix), lab(b, matrix))
const CLEAR = 10 // ΔE2000 at or above which two simulated colours count as clearly different
const sims = { normal: null, ...matrices }
const pairs = shipClasses.flatMap((a, i) => shipClasses.slice(i + 1).map((b) => [a, b]))
const glyphKey = (shipClass) => hullPaths[shipClass].replace(/\s+/g, ' ')
const colourOf = (mode, name) => palettes[mode].classes[name]
const delta = (mode, a, b, sim) => deltaE(colourOf(mode, a), colourOf(mode, b), sims[sim])
// A pair is distinguishable when the glyph differs, or the colour differs clearly under every simulation.
const distinguishable = (mode, a, b) => glyphKey(a) !== glyphKey(b)
  || Object.keys(sims).every((sim) => delta(mode, a, b, sim) >= CLEAR)

const storage = (initial = {}, failing = false) => {
  const data = { ...initial }
  globalThis.window = {
    localStorage: {
      getItem: (key) => { if (failing) throw new Error('blocked'); return key in data ? data[key] : null },
      setItem: (key, value) => { if (failing) throw new Error('blocked'); data[key] = String(value) },
      removeItem: (key) => { if (failing) throw new Error('blocked'); delete data[key] },
    },
  }
  return data
}

test('maps every AIS category to its own visual class', () => {
  const expected = {
    Cargo: 'Cargo', Tanker: 'Tanker', Passenger: 'Passenger', HighSpeed: 'HighSpeed', Fishing: 'Fishing',
    Tug: 'Tug', Other: 'Other',
  }
  for (const [category, shipClass] of Object.entries(expected)) assert.equal(categoryClass(category), shipClass)
  assert.equal(categoryClass(null), 'Other')
  assert.equal(categoryClass('Unheard-of'), 'Other')
  assert.equal(categoryClass('Pleasure'), 'Other')
  assert.equal(categoryClass('Military'), 'Other')
})

test('keeps the default palette identical to the original vessel colours', () => {
  assert.deepEqual(shipClassColor('off', 'Cargo'), [245, 158, 11])
  assert.deepEqual(shipClassColor('off', 'Tanker'), [239, 68, 68])
  assert.notDeepEqual(shipClassColor('off', 'HighSpeed'), shipClassColor('off', 'Passenger'))
  assert.deepEqual(shipClassColor('off', 'Passenger'), [16, 185, 129])
  assert.deepEqual(shipClassColor('off', 'Tug'), [175, 96, 250])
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

test('every category has its own glyph', () => {
  assert.equal(shipClasses.length, 7)
  assert.equal(new Set(shipClasses.map(glyphKey)).size, shipClasses.length)
})

test('no two categories share both colour and glyph in any mode', () => {
  for (const mode of colourModeOrder) {
    for (const [a, b] of pairs) {
      const sameColour = String(colourOf(mode, a)) === String(colourOf(mode, b))
      assert.ok(!(sameColour && glyphKey(a) === glyphKey(b)), `${mode}: ${a} and ${b} look identical`)
      assert.ok(!sameColour, `${mode}: ${a} and ${b} share a colour`)
    }
  }
})

test('every category pair is distinguishable under normal vision and all three simulations, in every mode', () => {
  for (const mode of colourModeOrder) {
    for (const [a, b] of pairs) assert.ok(distinguishable(mode, a, b), `${mode}: ${a} vs ${b}`)
  }
})

test('colour alone still separates every pair on the mode target simulations (dots at low zoom)', () => {
  const floors = {
    'red-green': [['normal', 'deuteranopia', 'protanopia'], 7],
    'blue-yellow': [['normal', 'tritanopia'], 7],
    contrast: [['normal', 'deuteranopia', 'protanopia', 'tritanopia'], 5],
  }
  for (const [mode, [names, floor]] of Object.entries(floors)) {
    for (const [a, b] of pairs) {
      for (const sim of names) {
        const value = delta(mode, a, b, sim)
        assert.ok(value >= floor, `${mode}/${sim}: ${a} vs ${b} only ΔE2000 ${value.toFixed(1)}`)
      }
    }
  }
})

test('former twins differ in glyph and colour in every mode', () => {
  for (const mode of colourModeOrder) {
    for (const [a, b] of [['Passenger', 'HighSpeed'], ['Tug', 'Other']]) {
      assert.notEqual(glyphKey(a), glyphKey(b))
      assert.notEqual(String(colourOf(mode, a)), String(colourOf(mode, b)))
    }
  }
})

test('loads the default when nothing or garbage is stored', () => {
  storage()
  assert.equal(loadColourMode(), 'off')
  storage({ [COLOUR_MODE_KEY]: 'sepia' })
  assert.equal(loadColourMode(), 'off')
})

test('persists and restores each mode under sln_colour_mode', () => {
  assert.equal(COLOUR_MODE_KEY, 'sln_colour_mode')
  for (const mode of colourModeOrder) {
    const data = storage()
    saveColourMode(mode)
    assert.equal(data.sln_colour_mode, mode)
    assert.equal(loadColourMode(), mode)
  }
})

test('migrates the pre-rename osw_colour_mode key once', () => {
  const data = storage({ osw_colour_mode: 'contrast' })
  assert.equal(loadColourMode(), 'contrast')
  assert.equal(data.sln_colour_mode, 'contrast')
  assert.ok(!('osw_colour_mode' in data))
  assert.equal(loadColourMode(), 'contrast')
})

test('the new key wins over a stale legacy key', () => {
  const data = storage({ sln_colour_mode: 'red-green', osw_colour_mode: 'contrast' })
  assert.equal(loadColourMode(), 'red-green')
  assert.equal(data.osw_colour_mode, 'contrast')
})

test('migrates the pre-rename osw_basemap key once', async () => {
  const { build } = await import('esbuild')
  const out = await build({
    entryPoints: [new URL('../src/utils/basemaps.ts', import.meta.url).pathname],
    bundle: true, write: false, format: 'esm', external: ['maplibre-gl'],
  })
  const { loadBasemap } = await import('data:text/javascript;base64,' + Buffer.from(out.outputFiles[0].text).toString('base64'))
  const data = storage({ osw_basemap: 'satellite' })
  assert.equal(loadBasemap(), 'satellite')
  assert.equal(data.sln_basemap, 'satellite')
  assert.ok(!('osw_basemap' in data))
  assert.equal(loadBasemap(), 'satellite')
})

test('every ship-class mark keeps 3:1 against the Navy sea, land, towns and woods, in every mode', async () => {
  const { build } = await import('esbuild')
  const out = await build({
    entryPoints: [new URL('../src/utils/basemaps.ts', import.meta.url).pathname],
    bundle: true, write: false, format: 'esm', external: ['maplibre-gl'],
  })
  const { navyColours } = await import('data:text/javascript;base64,' + Buffer.from(out.outputFiles[0].text).toString('base64'))
  const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  const luminance = (c) => { const [r, g, b] = c.map(linear); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
  const ratio = (a, b) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }
  for (const mode of colourModeOrder) {
    for (const [name, colour] of [...shipClasses.map((c) => [c, palettes[mode].classes[c]]), ['moored', palettes[mode].moored]]) {
      for (const ground of ['land', 'landuse', 'water', 'waterway']) {
        const value = ratio(colour, rgb(navyColours[ground]))
        assert.ok(value >= 3, `${mode}: ${name} on ${ground} only ${value.toFixed(2)}:1`)
      }
    }
  }
})

test('survives blocked storage on read and write', () => {
  storage({}, true)
  assert.doesNotThrow(() => saveColourMode('contrast'))
  assert.equal(loadColourMode(), 'off')
})
