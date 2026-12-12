import type { Color } from '@deck.gl/core'

const cargo: Color = [245, 158, 11]
const tanker: Color = [239, 68, 68]
const passenger: Color = [16, 185, 129]
const fishing: Color = [6, 182, 212]
const service: Color = [168, 85, 247]
const other: Color = [148, 163, 184]

export const shipColors = {
  Cargo: cargo,
  Tanker: tanker,
  Passenger: passenger,
  HighSpeed: passenger,
  Fishing: fishing,
  Tug: service,
  Pleasure: other,
  Military: other,
  Other: other,
} satisfies Record<string, Color>

export const mooredColor: Color = other

export const categoryLabel = (category: string) => category === 'HighSpeed' ? 'High speed' : category

export function shipColor(category: string | null): Color {
  return shipColors[category as keyof typeof shipColors] ?? shipColors.Other
}

export const cssColor = ([r, g, b]: Color) => `rgb(${r} ${g} ${b})`
