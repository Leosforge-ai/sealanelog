// The map is the default view; these static pages are served by the same SPA shell.
export type PageId = 'about' | 'impressum' | 'datenschutz' | 'contact' | 'contact-sent' | 'contact-error' | 'analysis' | 'heatmap'

const pages: Record<string, PageId> = {
  '/about': 'about',
  '/impressum': 'impressum',
  '/datenschutz': 'datenschutz',
  '/contact': 'contact',
  '/contact/sent': 'contact-sent',
  '/contact/error': 'contact-error',
  '/analysis': 'analysis',
  '/analysis/heatmap': 'heatmap',
}

/** Maps a location pathname to a static page, tolerating a trailing slash and letter case. */
export function pageForPath(pathname: string): PageId | null {
  const clean = pathname.toLowerCase().replace(/\/+$/, '')
  return Object.hasOwn(pages, clean) ? pages[clean] : null
}

/** Layer dock: an explicit choice wins; otherwise fold it while a drawer is open on compact screens. */
export function dockIsCollapsed(choice: boolean | null, drawerOpen: boolean, compact: boolean): boolean {
  return choice ?? (drawerOpen && compact)
}
