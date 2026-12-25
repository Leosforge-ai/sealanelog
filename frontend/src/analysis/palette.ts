/**
 * Colours of the analysis pages, chosen to stay readable with colour-vision deficiency.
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
export const BAR = '#4f8ef3'
export const SECOND = '#f08a3e'
export const INK = '#ecebe7'
export const MUTED = '#a6a7ab'
export const GRID = 'rgb(236 235 231 / 0.12)'
export const SURFACE = '#18191c'
export const CIVIDIS = ['#3b496c', '#575d6d', '#707173', '#8a8779', '#a69d75', '#c4b56c', '#fee838'] as const

/** RGB of a hex colour, for deck.gl. */
export function rgb(hex: string): [number, number, number] {
  const value = Number.parseInt(hex.slice(1), 16)
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255]
}

/** Text colour that stays readable on a cividis step: 4.5:1 or more on every step (dark text from step 4 of 7). */
export function inkOn(step: number): string {
  return step >= 3 ? '#16171a' : '#f8fafc'
}
