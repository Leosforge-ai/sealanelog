import { createRoot } from 'react-dom/client'
import { LangProvider } from './i18n'
import { ThemeProvider } from './hooks/useTheme'
import { pageForPath } from './utils/routes'
import './styles.css'

// Both views load on demand, so the static pages never download the map libraries
// and the map never downloads page text. Vite preloads each chunk's dependencies in parallel.
async function loadView() {
  const page = pageForPath(window.location.pathname)
  if (page === 'about') return (await import('./pages/About')).default
  if (page === 'impressum') return (await import('./pages/Impressum')).default
  if (page === 'contact') return (await import('./pages/Contact')).default
  if (page === 'contact-sent') return (await import('./pages/ContactResult')).ContactSent
  if (page === 'contact-error') return (await import('./pages/ContactResult')).ContactError
  if (page === 'datenschutz') return (await import('./pages/Datenschutz')).default
  if (page === 'analysis') return (await import('./pages/Analysis')).default
  if (page === 'heatmap') return (await import('./pages/Heatmap')).default
  // Any other path but the map is 404.html (served with status 404): say so instead of drawing the map under a wrong address.
  if (window.location.pathname.replace(/\/+$/, '') !== '') return (await import('./pages/NotFound')).default
  const [{ default: App }, { ColourModeProvider }] = await Promise.all([
    import('./App'), import('./hooks/useColourMode'),
  ])
  return () => <ColourModeProvider><App /></ColourModeProvider>
}

void loadView().then((View) => createRoot(document.getElementById('root')!).render(<ThemeProvider><LangProvider><View /></LangProvider></ThemeProvider>))
