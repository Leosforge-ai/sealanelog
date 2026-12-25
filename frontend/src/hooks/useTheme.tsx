import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { setChartTheme } from '../analysis/palette'
import {
  loadThemeChoice, resolveTheme, saveThemeChoice, setPaletteTheme, type Theme, type ThemeChoice,
} from '../utils/colourMode'

interface ThemeValue {
  /** What the visitor chose: follow the system, or light, or dark. */
  choice: ThemeChoice
  /** What is shown now. */
  theme: Theme
  setChoice: (choice: ThemeChoice) => void
}

const ThemeContext = createContext<ThemeValue>({ choice: 'system', theme: 'dark', setChoice: () => {} })

const query = () => window.matchMedia('(prefers-color-scheme: dark)')

const META_COLOUR: Record<Theme, string> = { light: '#f6f5f2', dark: '#0a0b0c' }

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [choice, setChoiceState] = useState<ThemeChoice>(loadThemeChoice)
  const [systemDark, setSystemDark] = useState(() => query().matches)
  useEffect(() => {
    const media = query()
    const update = () => setSystemDark(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  const theme = resolveTheme(choice, systemDark)
  // Colour lookups read these while children render, so they are set first (idempotent).
  setPaletteTheme(theme)
  setChartTheme(theme)
  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('theme-dark', theme === 'dark')
    root.classList.toggle('theme-light', theme === 'light')
    root.dataset.theme = theme
    // Two media-bound tags follow the system on their own; once the page decides, one plain tag says what it shows.
    document.querySelectorAll('meta[name=theme-color]').forEach((meta, index) => {
      if (index > 0) { meta.remove(); return }
      meta.removeAttribute('media')
      meta.setAttribute('content', META_COLOUR[theme])
    })
  }, [theme])
  const setChoice = useCallback((next: ThemeChoice) => {
    saveThemeChoice(next)
    setChoiceState(next)
  }, [])
  const value = useMemo(() => ({ choice, theme, setChoice }), [choice, theme, setChoice])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export const useTheme = () => useContext(ThemeContext)
