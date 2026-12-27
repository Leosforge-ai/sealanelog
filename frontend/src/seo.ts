/** Title and description of every static page, in English (the language of the HTML files; the script switches the visible
 * text to German when the visitor prefers it). The build (seo-build.ts) writes one HTML file per page with these, so search
 * engines and link previews see them without running the script. */
export interface PageMeta { title: string; description?: string; noindex?: boolean }

export const HOME_TITLE = 'SeaLaneLog · Live ship map, port calls and CO₂ in European waters'

export const PAGE_META: Record<string, PageMeta> = {
  '/': { title: HOME_TITLE, description: 'SeaLaneLog: free live vessel tracking, port calls and tank-to-wheel emissions activity for European waters.' },
  '/about': { title: 'About', description: 'What SeaLaneLog shows, its open data sources and licences, coverage, what is corrected, how CO₂ is estimated and how often data updates.' },
  '/analysis': { title: 'Analysis', description: 'Shipping lanes, port calls, time in port, the fleet seen and estimated tank-to-wheel CO₂, from AIS positions and port records since December 2026.' },
  '/analysis/heatmap': { title: 'Heat map and lane map', description: 'Where ships spend their time and where they emit CO₂, cell by cell, from cleaned AIS tracks; a cell is shown only with at least five ships.' },
  '/impressum': { title: 'Impressum', description: 'Impressum von SeaLaneLog nach § 5 DDG: Anbieter und Kontakt per E-Mail oder Kontaktformular.' },
  '/datenschutz': { title: 'Privacy notice', description: 'Privacy notice of SeaLaneLog (Datenschutzerklärung): no cookies of its own, statistics only with consent, map tiles and services named.' },
  '/contact': { title: 'Contact', description: 'Contact form of SeaLaneLog: a message to the operator, sent as an email and not stored on the site.' },
  '/contact/sent': { title: 'Thank you', noindex: true },
  '/contact/error': { title: 'That did not work', noindex: true },
  '/404': { title: 'Page not found', noindex: true },
}
