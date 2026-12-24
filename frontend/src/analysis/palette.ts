/**
 * Colours of the analysis pages, chosen to stay readable with colour-vision deficiency.
 *
 * - One hue for bars (`BAR`), a second only where two series meet (`SECOND`): blue and orange
 *   pass the CVD separation check against the page surface (protan ΔE 26.8, tritan 32.4).
 * - Heat map and heat table: seven steps of cividis (Nuñez, Anderton and Renslow 2018), the
 *   colour map built for colour-vision deficiency, cut at its dark end so the lowest step still
 *   clears 2:1 against the dark page. Lightness rises monotonically, so the order also reads in
 *   greyscale. No red-green pair is used anywhere.
 * - Nothing depends on colour alone: every bar carries its label and value, the heat map has a
 *   labelled legend, values on hover and printed in cells, and every chart has a table view.
 */
export const BAR = '#3987e5'
export const SECOND = '#d95926'
export const INK = '#e2e8f0'
export const MUTED = '#a8b5c8'
export const GRID = 'rgb(255 255 255 / 0.12)'
export const SURFACE = '#071526'
export const CIVIDIS = ['#3b496c', '#575d6d', '#707173', '#8a8779', '#a69d75', '#c4b56c', '#fee838'] as const

/** RGB of a hex colour, for deck.gl. */
export function rgb(hex: string): [number, number, number] {
  const value = Number.parseInt(hex.slice(1), 16)
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255]
}

/** Text colour that stays readable on a cividis step (dark text on the light end). */
export function inkOn(step: number): string {
  return step >= 4 ? '#0b1220' : '#f8fafc'
}
