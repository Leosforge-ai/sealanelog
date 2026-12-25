// Colour-vision modes: the vessel palette is swapped at the data layer (deck.gl colours and
// React styles read from `palettes`), never with a page-wide CSS filter.
export type Rgb = [number, number, number]
export type ColourMode = 'off' | 'red-green' | 'blue-yellow' | 'contrast'
export type ShipClass = 'Cargo' | 'Tanker' | 'Passenger' | 'HighSpeed' | 'Fishing' | 'Tug' | 'Other'

export const COLOUR_MODE_KEY = 'sln_colour_mode'
export const THEME_KEY = 'sln_theme'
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

// Leisure craft, military vessels and Class B are never ingested (backend/app/privacy.py), so they have no class.
// Every AIS category is its own visual class: it gets a unique hull glyph in all modes, and a
// unique colour too, so categories stay apart at low zoom (dots) where only colour shows.
export const shipClasses: ShipClass[] = [
  'Cargo', 'Tanker', 'Passenger', 'HighSpeed', 'Fishing', 'Tug', 'Other',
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
      Tug: [175, 96, 250],
      Other: [166, 167, 171],
    },
    // Status colours follow the brand: neutral grey for rest, the kit's blue for fine, its yellow and orange for caution and alert.
    // Every badge also carries a word or symbol, so none of them relies on hue.
    moored: [166, 167, 171], ok: [90, 176, 234], info: [236, 235, 231], warn: [224, 184, 74], alert: [240, 138, 62],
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
      Other: [166, 167, 171],
    },
    moored: [166, 167, 171], ok: [86, 180, 233], info: [204, 121, 167], warn: [240, 228, 66], alert: [232, 114, 28],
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
      Other: [166, 167, 171],
    },
    moored: [166, 167, 171], ok: [0, 210, 220], info: [255, 190, 215], warn: [240, 140, 30], alert: [255, 96, 104],
  },
  contrast: {
    classes: {
      Cargo: [255, 235, 0],
      Tanker: [130, 200, 255],
      Passenger: [255, 255, 255],
      HighSpeed: [255, 140, 0],
      Fishing: [255, 70, 40],
      Tug: [0, 200, 150],
      Other: [160, 170, 190],
    },
    moored: [200, 208, 220], ok: [0, 229, 255], info: [255, 255, 255], warn: [255, 235, 0], alert: [255, 64, 255],
  },
}

// The same four modes on the light theme. Every colour is dark enough for 3:1 against the light sea, land, towns and woods
// (about 0.17 relative luminance at most), and for 4.5:1 as text on a white panel. The three colour-vision modes were searched for
// the largest smallest-distance (CIEDE2000) under their target simulations, so they clear the floors the tests set for the dark ones.
export const lightPalettes: Record<ColourMode, Palette> = {
  off: {
    classes: {
      Cargo: [160, 100, 0],
      Tanker: [150, 0, 20],
      Passenger: [0, 120, 84],
      HighSpeed: [30, 85, 10],
      Fishing: [0, 112, 140],
      Tug: [112, 50, 190],
      Other: [96, 98, 104],
    },
    moored: [96, 98, 104], ok: [0, 100, 170], info: [22, 23, 26], warn: [128, 96, 0], alert: [170, 70, 0],
  },
  'red-green': {
    classes: {
      Cargo: [192, 56, 9],
      Tanker: [65, 61, 97],
      Passenger: [22, 23, 26],
      HighSpeed: [94, 54, 44],
      Fishing: [184, 71, 162],
      Tug: [53, 128, 86],
      Other: [96, 98, 104],
    },
    moored: [96, 98, 104], ok: [0, 95, 160], info: [150, 50, 120], warn: [110, 94, 0], alert: [165, 62, 0],
  },
  'blue-yellow': {
    classes: {
      Cargo: [206, 69, 30],
      Tanker: [107, 46, 4],
      Passenger: [22, 23, 26],
      HighSpeed: [139, 90, 143],
      Fishing: [84, 23, 145],
      Tug: [53, 128, 86],
      Other: [96, 98, 104],
    },
    moored: [96, 98, 104], ok: [0, 110, 125], info: [160, 60, 100], warn: [150, 85, 0], alert: [190, 30, 40],
  },
  contrast: {
    classes: {
      Cargo: [37, 76, 53],
      Tanker: [84, 23, 145],
      Passenger: [0, 0, 0],
      HighSpeed: [192, 56, 9],
      Fishing: [184, 71, 162],
      Tug: [53, 128, 86],
      Other: [80, 84, 96],
    },
    moored: [80, 84, 96], ok: [0, 100, 130], info: [0, 0, 0], warn: [110, 90, 0], alert: [150, 0, 150],
  },
}

export type Theme = 'light' | 'dark'
export type ThemeChoice = 'system' | 'light' | 'dark'
export const themeChoiceOrder: ThemeChoice[] = ['system', 'light', 'dark']
export const themeChoiceLabels: Record<ThemeChoice, string> = { system: 'System', light: 'Light', dark: 'Dark' }
export const isThemeChoice = (value: unknown): value is ThemeChoice => value === 'system' || value === 'light' || value === 'dark'

/** The saved choice (localStorage only, no cookie); 'system' when nothing or garbage is stored. */
export function loadThemeChoice(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(THEME_KEY)
    return isThemeChoice(value) ? value : 'system'
  } catch {
    return 'system'
  }
}

/** 'system' removes the key, so a visitor who never chose leaves nothing behind. */
export function saveThemeChoice(choice: ThemeChoice) {
  try {
    if (choice === 'system') window.localStorage.removeItem(THEME_KEY)
    else window.localStorage.setItem(THEME_KEY, choice)
  } catch {
    // Storage can be blocked; the choice then lasts for this session only.
  }
}

export const resolveTheme = (choice: ThemeChoice, systemDark: boolean): Theme =>
  choice === 'system' ? (systemDark ? 'dark' : 'light') : choice

// The theme the app is showing now, kept here so colour lookups need no extra argument. ThemeProvider sets it while rendering,
// before any child reads a colour; components that draw colours also depend on the theme so they redraw when it changes.
let activeTheme: Theme = 'dark'
export const setPaletteTheme = (theme: Theme) => { activeTheme = theme }
export const paletteFor = (mode: ColourMode, theme: Theme = activeTheme): Palette =>
  (theme === 'light' ? lightPalettes : palettes)[mode]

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

export const shipClassColor = (mode: ColourMode, category: string | null | undefined, theme?: Theme): Rgb =>
  paletteFor(mode, theme).classes[categoryClass(category)]
