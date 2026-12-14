// Colour-vision modes: the vessel palette is swapped at the data layer (deck.gl colours and
// React styles read from `palettes`), never with a page-wide CSS filter.
export type Rgb = [number, number, number]
export type ColourMode = 'off' | 'red-green' | 'blue-yellow' | 'contrast'
export type ShipClass = 'cargo' | 'tanker' | 'passenger' | 'fishing' | 'service' | 'other'

export const COLOUR_MODE_KEY = 'osw_colour_mode'
export const colourModeOrder: ColourMode[] = ['off', 'red-green', 'blue-yellow', 'contrast']
export const colourModeLabels: Record<ColourMode, string> = {
  off: 'Off',
  'red-green': 'Red-green safe',
  'blue-yellow': 'Blue-yellow safe',
  contrast: 'High contrast',
}

export const shipClasses: ShipClass[] = ['cargo', 'tanker', 'passenger', 'fishing', 'service', 'other']

// Several AIS categories share a visual class; the class decides colour and hull shape.
const classByCategory: Record<string, ShipClass> = {
  Cargo: 'cargo', Tanker: 'tanker', Passenger: 'passenger', HighSpeed: 'passenger',
  Fishing: 'fishing', Tug: 'service', Pleasure: 'other', Military: 'other', Other: 'other',
}
export const categoryClass = (category: string | null | undefined): ShipClass =>
  classByCategory[category ?? ''] ?? 'other'

export interface Palette {
  classes: Record<ShipClass, Rgb>
  moored: Rgb
  ok: Rgb
  info: Rgb
  warn: Rgb
  alert: Rgb
}

export const palettes: Record<ColourMode, Palette> = {
  off: {
    classes: {
      cargo: [245, 158, 11], tanker: [239, 68, 68], passenger: [16, 185, 129],
      fishing: [6, 182, 212], service: [168, 85, 247], other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [52, 211, 153], info: [56, 189, 248], warn: [251, 191, 36], alert: [250, 81, 217],
  },
  // Okabe-Ito based: relies on the blue/yellow axis and lightness, which deuteranopes and protanopes keep.
  'red-green': {
    classes: {
      cargo: [240, 228, 66], tanker: [70, 130, 255], passenger: [255, 255, 255],
      fishing: [213, 94, 0], service: [0, 158, 115], other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [86, 180, 233], info: [204, 121, 167], warn: [240, 228, 66], alert: [213, 94, 0],
  },
  // Avoids the blue/green and yellow/pink confusions of tritanopes; leans on red, cyan, white and orange.
  'blue-yellow': {
    classes: {
      cargo: [240, 140, 30], tanker: [235, 64, 72], passenger: [255, 255, 255],
      fishing: [0, 210, 220], service: [255, 190, 215], other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [0, 210, 220], info: [255, 190, 215], warn: [240, 140, 30], alert: [235, 64, 72],
  },
  contrast: {
    classes: {
      cargo: [255, 235, 0], tanker: [255, 60, 60], passenger: [255, 255, 255],
      fishing: [255, 64, 255], service: [255, 140, 0], other: [140, 150, 168],
    },
    moored: [200, 208, 220], ok: [0, 229, 255], info: [255, 255, 255], warn: [255, 235, 0], alert: [255, 64, 255],
  },
}

export const isColourMode = (value: unknown): value is ColourMode =>
  typeof value === 'string' && (colourModeOrder as string[]).includes(value)

export function loadColourMode(): ColourMode {
  try {
    const value = window.localStorage.getItem(COLOUR_MODE_KEY)
    return isColourMode(value) ? value : 'off'
  } catch {
    return 'off'
  }
}

export function saveColourMode(mode: ColourMode) {
  try {
    window.localStorage.setItem(COLOUR_MODE_KEY, mode)
  } catch {
    // Storage can be blocked; the choice then lasts for this session only.
  }
}

export const shipClassColor = (mode: ColourMode, category: string | null | undefined): Rgb =>
  palettes[mode].classes[categoryClass(category)]
