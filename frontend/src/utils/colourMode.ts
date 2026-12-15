// Colour-vision modes: the vessel palette is swapped at the data layer (deck.gl colours and
// React styles read from `palettes`), never with a page-wide CSS filter.
export type Rgb = [number, number, number]
export type ColourMode = 'off' | 'red-green' | 'blue-yellow' | 'contrast'
export type ShipClass = 'Cargo' | 'Tanker' | 'Passenger' | 'HighSpeed' | 'Fishing' | 'Tug' | 'Pleasure' | 'Military' | 'Other'

export const COLOUR_MODE_KEY = 'sln_colour_mode'
const LEGACY_COLOUR_MODE_KEY = 'osw_colour_mode'

// Reads `key`; when unset, takes the pre-rename `legacyKey` value once and moves it over.
export function readMigrated(key: string, legacyKey: string): string | null {
  const value = window.localStorage.getItem(key)
  if (value !== null) return value
  const legacy = window.localStorage.getItem(legacyKey)
  if (legacy === null) return null
  try {
    window.localStorage.setItem(key, legacy)
    window.localStorage.removeItem(legacyKey)
  } catch {
    // Migration is best effort; the legacy value still applies for this read.
  }
  return legacy
}
export const colourModeOrder: ColourMode[] = ['off', 'red-green', 'blue-yellow', 'contrast']
export const colourModeLabels: Record<ColourMode, string> = {
  off: 'Off',
  'red-green': 'Red-green safe',
  'blue-yellow': 'Blue-yellow safe',
  contrast: 'High contrast',
}

// Every AIS category is its own visual class: it gets a unique hull glyph in all modes, and a
// unique colour too, so categories stay apart at low zoom (dots) where only colour shows.
export const shipClasses: ShipClass[] = [
  'Cargo', 'Tanker', 'Passenger', 'HighSpeed', 'Fishing', 'Tug', 'Pleasure', 'Military', 'Other',
]

export const categoryClass = (category: string | null | undefined): ShipClass =>
  (shipClasses as string[]).includes(category ?? '') ? (category as ShipClass) : 'Other'

// 32×32 hull silhouettes, bow up.
export const hullPaths: Record<ShipClass, string> = {
  Cargo: 'M16 1 L23 11 V27 L16 31 L9 27 V11 Z',
  Tanker: 'M16 1 C24 9 24 22 20 31 H12 C8 22 8 9 16 1 Z',
  Passenger: 'M16 1 L28 30 L16 23 L4 30 Z',
  HighSpeed: 'M16 1 L19 12 L30 24 L19 22 L16 31 L13 22 L2 24 L13 12 Z',
  Fishing: 'M16 1 L21 9 V27 L16 31 L11 27 V9 Z M3 12 H29 V16.5 H3 Z',
  Tug: 'M16 6 L25 12 V26 L16 30 L7 26 V12 Z',
  Pleasure: 'M17 2 L27 25 H17 Z M15 8 L6 25 H15 Z M7 28 H25 V31 H7 Z',
  Military: 'M16 1 L20 12 L31 16 L20 20 L16 31 L12 20 L1 16 L12 12 Z',
  Other: 'M16 2 L26 20 L16 29 L6 20 Z',
}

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
      Cargo: [245, 158, 11],
      Tanker: [239, 68, 68],
      Passenger: [16, 185, 129],
      HighSpeed: [163, 230, 53],
      Fishing: [6, 182, 212],
      Tug: [168, 85, 247],
      Pleasure: [244, 114, 182],
      Military: [96, 165, 250],
      Other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [52, 211, 153], info: [56, 189, 248], warn: [251, 191, 36], alert: [250, 81, 217],
  },
  // Okabe-Ito based: relies on the blue/yellow axis and lightness, which deuteranopes and protanopes keep.
  'red-green': {
    classes: {
      Cargo: [240, 228, 66],
      Tanker: [120, 190, 255],
      Passenger: [255, 255, 255],
      HighSpeed: [240, 140, 30],
      Fishing: [213, 94, 0],
      Tug: [0, 158, 115],
      Pleasure: [60, 200, 90],
      Military: [170, 100, 255],
      Other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [86, 180, 233], info: [204, 121, 167], warn: [240, 228, 66], alert: [213, 94, 0],
  },
  // Avoids the blue/green and yellow/pink confusions of tritanopes.
  'blue-yellow': {
    classes: {
      Cargo: [245, 158, 11],
      Tanker: [213, 94, 0],
      Passenger: [255, 255, 255],
      HighSpeed: [255, 64, 255],
      Fishing: [120, 190, 255],
      Tug: [240, 228, 66],
      Pleasure: [170, 255, 60],
      Military: [0, 158, 115],
      Other: [148, 163, 184],
    },
    moored: [148, 163, 184], ok: [0, 210, 220], info: [255, 190, 215], warn: [240, 140, 30], alert: [235, 64, 72],
  },
  contrast: {
    classes: {
      Cargo: [255, 235, 0],
      Tanker: [130, 200, 255],
      Passenger: [255, 255, 255],
      HighSpeed: [255, 140, 0],
      Fishing: [255, 70, 40],
      Tug: [0, 200, 150],
      Pleasure: [90, 230, 100],
      Military: [190, 120, 255],
      Other: [160, 170, 190],
    },
    moored: [200, 208, 220], ok: [0, 229, 255], info: [255, 255, 255], warn: [255, 235, 0], alert: [255, 64, 255],
  },
}

export const isColourMode = (value: unknown): value is ColourMode =>
  typeof value === 'string' && (colourModeOrder as string[]).includes(value)

export function loadColourMode(): ColourMode {
  try {
    const value = readMigrated(COLOUR_MODE_KEY, LEGACY_COLOUR_MODE_KEY)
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
