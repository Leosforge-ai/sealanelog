import { useEffect, useState } from 'react'

export function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const list = window.matchMedia(query)
    const update = () => setMatches(list.matches)
    update()
    list.addEventListener('change', update)
    return () => list.removeEventListener('change', update)
  }, [query])
  return matches
}

// Phones and narrow windows get the bottom-sheet layout; tablets and desktops keep the docks.
// Touch screens and short laptop windows: the layer dock folds away while a vessel drawer is open.
export const useCompactDock = () => useMediaQuery('(pointer: coarse), (max-height: 820px)')
export const useIsMobile = () => useMediaQuery('(max-width: 767px)')
