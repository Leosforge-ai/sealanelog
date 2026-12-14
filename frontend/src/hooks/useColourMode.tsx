import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { loadColourMode, palettes, saveColourMode, type ColourMode, type Palette } from '../utils/colourMode'

interface ColourModeValue {
  mode: ColourMode
  palette: Palette
  setMode: (mode: ColourMode) => void
}

const ColourModeContext = createContext<ColourModeValue>({
  mode: 'off', palette: palettes.off, setMode: () => {},
})

export function ColourModeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ColourMode>(loadColourMode)
  useEffect(() => {
    saveColourMode(mode)
    document.documentElement.dataset.colourMode = mode
  }, [mode])
  const value = useMemo(() => ({ mode, palette: palettes[mode], setMode }), [mode])
  return <ColourModeContext.Provider value={value}>{children}</ColourModeContext.Provider>
}

export const useColourMode = () => useContext(ColourModeContext)
