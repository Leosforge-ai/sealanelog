import { createRoot } from 'react-dom/client'
import App from './App'
import { ColourModeProvider } from './hooks/useColourMode'
import 'maplibre-gl/dist/maplibre-gl.css'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <ColourModeProvider>
    <App />
  </ColourModeProvider>,
)
