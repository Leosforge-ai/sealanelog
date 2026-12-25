import { categoryClass, hullPaths, paletteFor, type ColourMode, type Rgb } from './colourMode'

// AIS categories shown in the legend and offered as filters; colour comes from the active palette.
export const categories = ['Cargo', 'Tanker', 'Passenger', 'HighSpeed', 'Fishing', 'Tug', 'Other'] as const

export { hullPaths }

export const mooredColor = (mode: ColourMode): Rgb => paletteFor(mode).moored

export const categoryLabel = (category: string) => category === 'HighSpeed' ? 'High speed' : category

export function shipColor(category: string | null, mode: ColourMode): Rgb {
  return paletteFor(mode).classes[categoryClass(category)]
}

export const cssColor = ([r, g, b]: Rgb, alpha = 1) => `rgb(${r} ${g} ${b} / ${alpha})`

// Tinted pill: text in the colour, 16% fill. Shared by status, emissions and sanction badges.
export const badgeStyle = (color: Rgb) => ({ color: cssColor(color), backgroundColor: cssColor(color, 0.16) })
