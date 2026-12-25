import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build, transform } from 'esbuild'
import { readFile } from 'node:fs/promises'

// The light theme (and the dark one, for the parts that are new here): theme choice, palettes, map grounds, chart colours, tokens.
const bundle = async (path, external = []) => {
  const out = await build({ entryPoints: [new URL(path, import.meta.url).pathname], bundle: true, write: false, format: 'esm', external })
  return import('data:text/javascript;base64,' + Buffer.from(out.outputFiles[0].text).toString('base64'))
}
const colour = await bundle('../src/utils/colourMode.ts')
const { palettes, lightPalettes, paletteFor, shipClasses, hullPaths, colourModeOrder, THEME_KEY } = colour
const basemaps = await bundle('../src/utils/basemaps.ts', ['maplibre-gl'])
const chart = await bundle('../src/analysis/palette.ts')

// Machado et al. 2009 at full severity in linear RGB, CIEDE2000: the same method as colour-mode.test.mjs.
const mtest = await readFile(new URL('./colour-mode.test.mjs', import.meta.url), 'utf8')
const { matrices, deltaE } = new Function(mtest.slice(mtest.indexOf('const matrices'), mtest.indexOf('const CLEAR')) + '\nreturn { matrices, deltaE }')()
const sims = { normal: null, ...matrices }

const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))
const lin = (c) => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }
const lum = (c) => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }
const over = (fg, bg, a) => fg.map((v, i) => Math.round(v * a + bg[i] * (1 - a)))
const glyphKey = (c) => hullPaths[c].replace(/\s+/g, ' ')
const pairs = shipClasses.flatMap((a, i) => shipClasses.slice(i + 1).map((b) => [a, b]))
const light = (mode) => lightPalettes[mode]

const storage = (initial = {}, failing = false) => {
  const data = { ...initial }
  globalThis.window = { localStorage: {
    getItem: (k) => { if (failing) throw new Error('blocked'); return k in data ? data[k] : null },
    setItem: (k, v) => { if (failing) throw new Error('blocked'); data[k] = String(v) },
    removeItem: (k) => { if (failing) throw new Error('blocked'); delete data[k] },
  } }
  return data
}

test('the theme choice lives in localStorage under sln_theme, never in a cookie', () => {
  assert.equal(THEME_KEY, 'sln_theme')
  assert.deepEqual(colour.themeChoiceOrder, ['system', 'light', 'dark'])
  assert.equal(colour.loadThemeChoice.length, 0)
  let data = storage()
  assert.equal(colour.loadThemeChoice(), 'system')
  colour.saveThemeChoice('light'); assert.equal(data.sln_theme, 'light'); assert.equal(colour.loadThemeChoice(), 'light')
  colour.saveThemeChoice('dark'); assert.equal(data.sln_theme, 'dark'); assert.equal(colour.loadThemeChoice(), 'dark')
  colour.saveThemeChoice('system'); assert.ok(!('sln_theme' in data), 'following the system leaves nothing stored')
  data = storage({ sln_theme: 'sepia' }); assert.equal(colour.loadThemeChoice(), 'system')
  storage({}, true)
  assert.doesNotThrow(() => colour.saveThemeChoice('light'))
  assert.equal(colour.loadThemeChoice(), 'system')
  delete globalThis.window
})

test('the system setting decides unless the visitor chose', () => {
  assert.equal(colour.resolveTheme('system', true), 'dark')
  assert.equal(colour.resolveTheme('system', false), 'light')
  assert.equal(colour.resolveTheme('light', true), 'light')
  assert.equal(colour.resolveTheme('dark', false), 'dark')
})

test('the theme-init script, the stylesheet and index.html agree with the code', async () => {
  const init = await readFile(new URL('../public/theme-init.js', import.meta.url), 'utf8')
  assert.ok(init.includes(`'${THEME_KEY}'`) && init.includes('prefers-color-scheme: dark'))
  assert.ok(/theme-dark/.test(init) && /theme-light/.test(init))
  const html = await readFile(new URL('../index.html', import.meta.url), 'utf8')
  assert.ok(html.includes('<script src="/theme-init.js"></script>'), 'no inline script: a strict script-src must keep working')
  assert.ok(!/<script(?![^>]*src=)[^>]*>/.test(html.replace(/<script[^>]*type="module"[^>]*><\/script>/, '')))
  assert.ok(!html.includes('class="theme-dark"'), 'the dark theme must not be forced')
  assert.ok(html.includes('prefers-color-scheme: light') && html.includes('prefers-color-scheme: dark'))
})

test('dark palettes are untouched by the light theme', () => {
  setTheme('dark')
  for (const mode of colourModeOrder) assert.equal(paletteFor(mode), palettes[mode])
  setTheme('light')
  for (const mode of colourModeOrder) assert.equal(paletteFor(mode), lightPalettes[mode])
  assert.equal(paletteFor('off', 'dark'), palettes.off)
  assert.equal(colour.shipClassColor('off', 'Cargo', 'dark').join(), '245,158,11')
  setTheme('dark')
})
function setTheme(theme) { colour.setPaletteTheme(theme) }

test('light palettes are valid and give every class its own colour, apart from the dark ones', () => {
  for (const mode of colourModeOrder) {
    const colours = shipClasses.map((c) => light(mode).classes[c])
    for (const c of colours) assert.ok(c.length === 3 && c.every((v) => Number.isInteger(v) && v >= 0 && v <= 255))
    assert.equal(new Set(colours.map(String)).size, shipClasses.length, `${mode} repeats a colour`)
    for (const key of ['moored', 'ok', 'info', 'warn', 'alert']) assert.equal(light(mode)[key].length, 3)
    assert.notDeepEqual(light(mode).classes, palettes[mode].classes)
  }
})

test('light: every pair of classes is told apart by glyph, or by colour under all three simulations', () => {
  for (const mode of colourModeOrder) {
    for (const [a, b] of pairs) {
      const ok = glyphKey(a) !== glyphKey(b)
        || Object.values(sims).every((m) => deltaE(light(mode).classes[a], light(mode).classes[b], m) >= 10)
      assert.ok(ok, `${mode}: ${a} vs ${b}`)
    }
  }
})

test('light: colour alone separates every pair on the mode target simulations (dots at low zoom), as in the dark theme', () => {
  const floors = {
    'red-green': [['normal', 'deuteranopia', 'protanopia'], 7],
    'blue-yellow': [['normal', 'tritanopia'], 7],
    contrast: [['normal', 'deuteranopia', 'protanopia', 'tritanopia'], 5],
  }
  for (const [mode, [names, floor]] of Object.entries(floors)) {
    for (const [a, b] of pairs) for (const sim of names) {
      const value = deltaE(light(mode).classes[a], light(mode).classes[b], sims[sim])
      assert.ok(value >= floor, `${mode}/${sim}: ${a} vs ${b} only ΔE2000 ${value.toFixed(1)}`)
    }
  }
})

test('light: every ship-class mark keeps 3:1 against the light sea, land, towns and rivers, and its name 4.5:1 on a panel', () => {
  const { lightColours } = basemaps
  for (const mode of colourModeOrder) {
    const p = light(mode)
    for (const [name, c] of [...shipClasses.map((n) => [n, p.classes[n]]), ['moored', p.moored]]) {
      for (const ground of ['land', 'landuse', 'water', 'waterway']) {
        const v = ratio(c, hex(lightColours[ground]))
        assert.ok(v >= 3, `${mode}: ${name} on ${ground} only ${v.toFixed(2)}:1`)
      }
      assert.ok(ratio(c, [255, 255, 255]) >= 4.5, `${mode}: ${name} as text on a white panel`)
    }
  }
})

test('both themes: status badges (colour text on its own 16% tint over the panel) read at 4.5:1 in every mode', () => {
  const panels = { light: over([255, 255, 255], hex('#f0eee8'), 0.92), dark: over(hex('#0a0b0c'), hex('#3d3e45'), 0.92) }
  for (const [theme, set] of [['light', lightPalettes], ['dark', palettes]]) {
    for (const mode of colourModeOrder) for (const key of ['ok', 'info', 'warn', 'alert', 'moored']) {
      const c = set[mode][key], tint = over(c, panels[theme], 0.16)
      assert.ok(ratio(c, tint) >= 4.5, `${theme}/${mode}/${key}: ${ratio(c, tint).toFixed(2)}:1`)
    }
  }
})

test('light: sea labels read on the sea, the shoreline shows on both grounds, and sea and land are not told apart by lightness alone', () => {
  const { lightColours: c } = basemaps
  assert.ok(ratio(hex(c.waterName), hex(c.water)) >= 4.5)
  assert.ok(ratio(hex(c.shoreline), hex(c.water)) >= 3 && ratio(hex(c.shoreline), hex(c.land)) >= 3)
  assert.ok(ratio(hex(c.shoreline), hex(c.landuse)) >= 3)
  assert.ok(basemaps.styleFor('navy', 'light') !== basemaps.styleFor('navy', 'dark'))
  assert.equal(basemaps.styleFor('satellite', 'light'), basemaps.styleFor('satellite', 'dark'))
  assert.equal(basemaps.styleFor('chart', 'light'), basemaps.styleFor('chart', 'dark'))
  const g = basemaps.graticulePaint
  assert.notEqual(g('light')['line-color'], g('dark')['line-color'])
})

// The kit's tokens, read from the stylesheet that ships.
const css = await readFile(new URL('../src/brand-tokens.css', import.meta.url), 'utf8')
const block = (re) => Object.fromEntries([...css.match(re)[1].matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], hex(m[2])]))
const tokens = { light: block(/\n:root \{([\s\S]*?)\n\}/), dark: block(/\n:root\.theme-dark \{([\s\S]*?)\n\}/) }

test('both themes: text tokens reach 4.5:1 on the page, card and sunken grounds, and controls 3:1', () => {
  for (const theme of ['light', 'dark']) {
    const t = tokens[theme]
    for (const ground of ['c-bg', 'c-surface', 'c-sunken']) {
      for (const text of ['c-ink', 'c-ink-2', 'c-ink-3', 'lf-sealanelog-text', 'c-link', 'c-modelled']) {
        if (text === 'c-modelled' && theme === 'light') continue // the kit uses it on the note ground only, checked below
        assert.ok(ratio(t[text], t[ground]) >= 4.5, `${theme}: ${text} on ${ground} ${ratio(t[text], t[ground]).toFixed(2)}`)
      }
    }
    assert.ok(ratio(t['c-line-strong'], t['c-surface']) >= 3, `${theme}: control borders`)
    assert.ok(ratio(t['lf-sealanelog'], t['c-bg']) >= 3, `${theme}: the mark`)
    assert.ok(ratio(t['c-modelled'], t['c-note']) >= 4.5, `${theme}: notes`)
    assert.ok(ratio(t['c-ink'], t['c-higher-tint']) >= 4.5, `${theme}: warnings`)
    assert.ok(ratio(t['c-ink'], t['c-lower-tint']) >= 4.5, `${theme}: cleared banner`)
    assert.ok(ratio(t['c-link'], t['c-lower-tint']) >= 4.5, `${theme}: badge on the cleared banner`)
    // Selected tab and switched-on chip: ink on the accent at 22% / 25% over the ground.
    assert.ok(ratio(t['c-ink'], over(t['lf-sealanelog'], t['c-surface'], 0.25)) >= 4.5, `${theme}: selected controls`)
    assert.ok(ratio(t['lf-sealanelog-sign-ink'], t['lf-sealanelog-sign']) >= 4.5, `${theme}: sign`)
  }
})

test('both themes: chart colours are readable, apart under every simulation, and cividis keeps its order', () => {
  for (const theme of ['light', 'dark']) {
    chart.setChartTheme(theme)
    const page = tokens[theme]['c-bg'], surface = hex(chart.SURFACE)
    assert.ok(ratio(hex(chart.BAR), page) >= 3, `${theme}: bars`)
    assert.ok(ratio(hex(chart.SECOND), page) >= 3, `${theme}: second series`)
    assert.ok(ratio(hex(chart.INK), surface) >= 4.5 && ratio(hex(chart.MUTED), surface) >= 4.5, `${theme}: chart text`)
    for (const [name, m] of Object.entries(sims)) {
      assert.ok(deltaE(hex(chart.BAR), hex(chart.SECOND), m) >= 10, `${theme}/${name}: blue against orange`)
    }
    const steps = chart.CIVIDIS.map(hex)
    assert.equal(steps.length, 7)
    const l = steps.map(lum)
    const rising = theme === 'dark' ? l.every((v, i) => i === 0 || v > l[i - 1]) : l.every((v, i) => i === 0 || v < l[i - 1])
    assert.ok(rising, `${theme}: lightness must be monotonic, so the order survives greyscale`)
    assert.ok(ratio(steps[0], page) >= 1.9, `${theme}: the lowest step against the page ${ratio(steps[0], page).toFixed(2)}`)
    for (let i = 0; i < steps.length; i++) {
      assert.ok(ratio(hex(chart.inkOn(i)), steps[i]) >= 4.5, `${theme}: text on step ${i + 1}`)
      if (i) for (const [name, m] of Object.entries(sims)) {
        assert.ok(deltaE(steps[i], steps[i - 1], m) >= 4, `${theme}/${name}: neighbouring steps ${i} and ${i + 1} (they also carry numbers)`)
      }
    }
  }
  chart.setChartTheme('dark')
})
