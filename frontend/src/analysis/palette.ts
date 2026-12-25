/**
 * Colours of the analysis pages, chosen to stay readable with colour-vision deficiency, in the dark and the light theme.
 *
 * - One hue for bars (`BAR`, the SeaLaneLog blue of the brand kit), a second only where two series meet
 *   (`SECOND`, the kit's orange): blue and orange keep apart under every colour-vision deficiency.
 * - Ink, muted text, grid and tooltip surface are the kit's dark neutrals (docs/brand/BRAND.md).
 * - Heat map and heat table: seven steps of cividis (Nuñez, Anderton and Renslow 2018), the
 *   colour map built for colour-vision deficiency, cut at its dark end so the lowest step still
 *   clears 2:1 against the dark page. Lightness rises monotonically, so the order also reads in
 *   greyscale. No red-green pair is used anywhere.
 * - Nothing depends on colour alone: every bar carries its label and value, the heat map has a
 *   labelled legend, values on hover and printed in cells, and every chart has a table view.
 */
const dark = {
  BAR: '#4f8ef3', SECOND: '#f08a3e', INK: '#ecebe7', MUTED: '#a6a7ab', GRID: 'rgb(236 235 231 / 0.12)', SURFACE: '#18191c',
  CIVIDIS: ['#3b496c', '#575d6d', '#707173', '#8a8779', '#a69d75', '#c4b56c', '#fee838'],
}
// Light theme: the kit's light marks and neutrals. Cividis runs the other way (dark = more), cut at its pale end so the lowest
// step keeps about 2:1 against the white page; text on a step is dark through the fourth step and white beyond.
const light = {
  BAR: '#2c60c8', SECOND: '#c4520a', INK: '#16171a', MUTED: '#55575d', GRID: 'rgb(22 23 26 / 0.12)', SURFACE: '#ffffff',
  CIVIDIS: ['#bcad5e', '#a89d6f', '#978f74', '#878577', '#64656f', '#3f4e6c', '#00224e'],
}

// Live bindings: setChartTheme swaps them, and charts redraw when the theme changes (PlotChart and the pages depend on it).
export let BAR: string = dark.BAR
export let SECOND: string = dark.SECOND
export let INK: string = dark.INK
export let MUTED: string = dark.MUTED
export let GRID: string = dark.GRID
export let SURFACE: string = dark.SURFACE
export let CIVIDIS: readonly string[] = dark.CIVIDIS
let theme: 'light' | 'dark' = 'dark'

export function setChartTheme(next: 'light' | 'dark') {
  theme = next
  const set = next === 'light' ? light : dark
  BAR = set.BAR; SECOND = set.SECOND; INK = set.INK; MUTED = set.MUTED; GRID = set.GRID; SURFACE = set.SURFACE; CIVIDIS = set.CIVIDIS
}

/** RGB of a hex colour, for deck.gl. */
export function rgb(hex: string): [number, number, number] {
  const value = Number.parseInt(hex.slice(1), 16)
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255]
}

/** Text colour that stays readable on a cividis step: 4.5:1 or more on every step (dark text from step 4 of 7). */
export function inkOn(step: number): string {
  const darkText = theme === 'light' ? step <= 3 : step >= 3
  return darkText ? '#16171a' : '#f8fafc'
}
