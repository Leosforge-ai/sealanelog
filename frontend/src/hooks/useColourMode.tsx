import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useTheme } from './useTheme'
import { loadColourMode, paletteFor, saveColourMode, type ColourMode, type Palette } from '../utils/colourMode'

interface ColourModeValue {
  mode: ColourMode
  palette: Palette
  setMode: (mode: ColourMode) => void
}

const ColourModeContext = createContext<ColourModeValue>({
  mode: 'off', palette: paletteFor('off', 'dark'), setMode: () => {},
})

export function ColourModeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ColourMode>(loadColourMode)
  const { theme } = useTheme()
  useEffect(() => {
    document.documentElement.dataset.colourMode = mode
  }, [mode])
  // Persist only a choice the user makes, never the default on first load.
  const setMode = useCallback((next: ColourMode) => {
    saveColourMode(next)
    setModeState(next)
  }, [])
  const value = useMemo(() => ({ mode, palette: paletteFor(mode, theme), setMode }), [mode, theme, setMode])
  return <ColourModeContext.Provider value={value}>{children}</ColourModeContext.Provider>
}

export const useColourMode = () => useContext(ColourModeContext)
