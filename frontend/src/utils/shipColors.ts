import type { Color } from '@deck.gl/core'

export const shipColors = {
  Cargo: [61, 216, 170],
  Tanker: [247, 124, 99],
  Passenger: [105, 173, 255],
  Fishing: [247, 194, 99],
  Tug: [187, 153, 249],
  Pleasure: [102, 223, 239],
  HighSpeed: [249, 146, 203],
  Military: [177, 205, 132],
  Other: [170, 186, 202],
} satisfies Record<string, Color>

export function shipColor(category: string | null): Color {
  return shipColors[category as keyof typeof shipColors] ?? shipColors.Other
}
