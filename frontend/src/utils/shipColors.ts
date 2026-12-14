import { categoryClass, palettes, type ColourMode, type Rgb, type ShipClass } from './colourMode'

// AIS categories shown in the legend and offered as filters; colour comes from the active palette.
export const categories = ['Cargo', 'Tanker', 'Passenger', 'HighSpeed', 'Fishing', 'Tug', 'Pleasure', 'Military', 'Other'] as const

export const classLabel: Record<ShipClass, string> = {
  cargo: 'Cargo', tanker: 'Tanker', passenger: 'Passenger', fishing: 'Fishing', service: 'Tug / service', other: 'Other',
}

// 32×32 hull silhouettes, bow up. Each class has its own shape so colour is never the only cue.
export const hullPaths: Record<ShipClass, string> = {
  cargo: 'M16 1 L23 11 V27 L16 31 L9 27 V11 Z',
  tanker: 'M16 1 C24 9 24 22 20 31 H12 C8 22 8 9 16 1 Z',
  passenger: 'M16 1 L28 30 L16 23 L4 30 Z',
  fishing: 'M16 1 L21 9 V27 L16 31 L11 27 V9 Z M3 12 H29 V16.5 H3 Z',
  service: 'M16 6 L25 12 V26 L16 30 L7 26 V12 Z',
  other: 'M16 2 L26 20 L16 29 L6 20 Z',
}

export const mooredColor = (mode: ColourMode): Rgb => palettes[mode].moored

export const categoryLabel = (category: string) => category === 'HighSpeed' ? 'High speed' : category

export function shipColor(category: string | null, mode: ColourMode): Rgb {
  return palettes[mode].classes[categoryClass(category)]
}

export const cssColor = ([r, g, b]: Rgb, alpha = 1) => `rgb(${r} ${g} ${b} / ${alpha})`

// Tinted pill: text in the colour, 16% fill. Shared by status, emissions and sanction badges.
export const badgeStyle = (color: Rgb) => ({ color: cssColor(color), backgroundColor: cssColor(color, 0.16) })
