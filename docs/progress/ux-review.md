# UX review: mobile, desktop, accessibility and colour-blind support

Branch `feat/ux-mobile-colourblind`, frontend only. Audited against commit `6e75c59` (glass HUD from `8693ef2`).

Method: production build served by a test-only mock (static files, gzip, mocked `/api/*` and `/ws/live`, 260 synthetic vessels), headless Chromium 1254 (Playwright, SwiftShader WebGL), Lighthouse 13.8 with the default mobile preset and a desktop preset. Screenshots are in `docs/progress/ux-review/{before,after,colour}/`.

## Findings before the change (prioritised)

| # | Severity | Finding | Evidence |
| - | - | - | - |
| 1 | High | Phones: the vessel drawer (`bottom-44`, up to 60% of the height) sits on top of the legend and the layers dock, and the legend and the layers dock overlap each other from the first paint. The map is mostly covered. | `before/phone-base.webp`, `phone-drawer.webp`; overlap check found "Vessel categories × Map layers" in every state |
| 2 | High | 35 interactive controls are smaller than 44×44 px on touch (zoom 25×25, chips 26 px high, basemap buttons 21 px, legend rows 24 px, drawer close 28 px, tabs 28 px). Lighthouse `target-size` fails on mobile. | `checks.mjs` run, Lighthouse mobile |
| 3 | High | Colour is the only cue for vessel category. Passenger and High speed share one colour, Pleasure, Military and Other share another, and under simulated deuteranopia cargo and tanker collapse to the same yellow. | `before/` plus `colour/off-deuteranopia.webp` |
| 4 | Medium | Tablet (820 px): header (28 rem) and drawer (28 rem) collide, and the drawer runs the full height of the screen. | `before/tablet-drawer.webp` |
| 5 | Medium | Contrast on the glass: search placeholder 4.2:1 on Navy and 3.6:1 on Chart (below 4.5:1); attribution text 1.3:1 over the light Chart basemap; inactive legend text `slate-500`. Glass was 75% opaque, so light basemaps bleed through. | median text-vs-backdrop ratio sampled from screenshots with text hidden |
| 6 | Medium | Keyboard: tabs were `aria-pressed` buttons rather than a tablist, search results had no arrow-key support and did not close on blur, the drawer came last in tab order. | manual keyboard pass |
| 7 | Medium | No safe-area handling (`viewport-fit=cover` missing, no `env(safe-area-inset-*)`); docks would sit under the notch and home indicator. | code review |
| 8 | Low | `prefers-reduced-motion` was honoured only for the selection pulse; status dot pulsed and nothing else was disabled. | code review |
| 9 | Low | Attribution is one line of text under the docks; on a phone it was clipped behind them. | `before/phone-base.webp` |
| 10 | Low | Drawer shows raw floats ("332.0646556336734°"). | `before/desktop-drawer.webp` |
| 11 | Lighthouse | SEO 82: no meta description, `robots.txt` falls through to `index.html` (13 "errors"). Mobile accessibility 96: `target-size`. Source maps missing (`valid-source-maps`). | Lighthouse JSON |

Not fixable inside the frontend: the single `/api/replay` 403 console error when replay is not configured (counts against Best Practices 96), long-lived cache headers (set by Cloudflare Pages), and the roughly 2 MB map engine bundle that dominates Total Blocking Time under software WebGL.

## What changed

- **Phones (< 768 px):** header is a single bar (logo, search, status). Legend, Layers, Recognize and Replay collapse into a bottom toolbar. Legend and Layers open as bottom sheets. The vessel drawer and port details become a bottom sheet with three snap points (34%, 60%, 92% of the viewport) that follows drags on the grab handle only (`touch-action: none` there), so map panning and sheet scrolling never compete. The handle is also a keyboard control (arrow keys, Enter) and Escape closes. Zoom buttons are a 44 px stack under the header. Attribution lives in the Layers sheet. Replay bar sits above the toolbar.
- **Tablet and desktop:** docks keep the full-bleed layout. Header narrows when the drawer is open, drawer has a bounded height (never reaches the bottom-right dock), replay bar moves under the header on tablets, attribution is a glass chip so it stays legible on the light Chart basemap, glass opacity 88%, base type scale raised to 12 px minimum, numbers in the drawer are rounded.
- **Accessibility:** touch targets at least 44 px on coarse pointers and narrow windows, visible focus ring everywhere (3 px in High contrast), `tablist`/`tab`/`tabpanel` with arrow, Home and End keys, search result arrow-key navigation and close-on-blur, sheets restore focus to their opener, drawer follows the header in tab order, `prefers-reduced-motion` stops all CSS animation and transitions, safe-area insets, `viewport-fit=cover`, text zoom is not blocked.
- **Lighthouse fixes:** meta description, `theme-color`, inline favicon, `robots.txt`, `noscript`, source maps, vendor chunks (`react`, `maplibre`, `deck`) for caching.
- **Colour-blind option:** see below.

## Colour-vision modes

Setting lives in the bottom-right dock ("Colour vision") and in the mobile Layers sheet. Persisted under `osw_colour_mode` (all storage access in `try/catch`). Palette is swapped at the data layer in `src/utils/colourMode.ts`: deck.gl dots, hull icons, course vectors, track, sanctioned rings and ports; and in React styles for legend, tooltip, drawer category tag, status, sanction and emissions badges. There is no CSS filter on the map. High contrast also switches the chrome (opaque panels, brighter borders and text, yellow 3 px focus ring), a dark halo behind hull icons, thicker vectors and tracks.

Every legend category has its own hull glyph and its own colour in every mode (nine categories, nine glyphs), so Passenger and High speed, and Pleasure, Military and Other, are no longer twins. Glyphs: Cargo pentagon hull, Tanker teardrop, Passenger arrowhead, High speed swept-wing dart, Fishing hull with cross-bar, Tug squat hexagon, Pleasure two-sail boat, Military four-point star, Other kite. Colours (RGB):

| Category | Off | Red-green safe | Blue-yellow safe | High contrast |
| - | - | - | - | - |
| Cargo | 245,158,11 | 240,228,66 | 245,158,11 | 255,235,0 |
| Tanker | 239,68,68 | 120,190,255 | 213,94,0 | 130,200,255 |
| Passenger | 16,185,129 | 255,255,255 | 255,255,255 | 255,255,255 |
| High speed | 163,230,53 | 240,140,30 | 255,64,255 | 255,140,0 |
| Fishing | 6,182,212 | 213,94,0 | 120,190,255 | 255,70,40 |
| Tug | 168,85,247 | 0,158,115 | 240,228,66 | 0,200,150 |
| Pleasure | 244,114,182 | 60,200,90 | 170,255,60 | 90,230,100 |
| Military | 96,165,250 | 170,100,255 | 0,158,115 | 190,120,255 |
| Other | 148,163,184 | 148,163,184 | 148,163,184 | 160,170,190 |

Below zoom 6 vessels are dots (colour only, so each category has its own colour there too); hull glyphs start at zoom 6.

### Verification of distinguishability

Simulation: Machado et al. 2009 matrices at full severity in linear RGB, colour difference CIEDE2000. `frontend/tests/colour-mode.test.mjs` fails if two categories share both colour and glyph in any mode (it also rejects any shared colour), requires nine distinct glyphs, and treats a pair as distinguishable only when the glyph differs or ΔE2000 is at least 10 under normal vision and all three simulations. A further test keeps colour alone apart for the dots: minimum ΔE2000 over all 36 pairs is at least 7 for the red-green palette (normal, deuteranopia, protanopia: 13.9, 8.6, 10.0), at least 7 for blue-yellow (normal, tritanopia: 14.3, 15.0) and at least 5 for high contrast (15.5, 8.4, 7.2, 6.2 for normal, deuteranopia, protanopia, tritanopia).

Screenshots rendered through each matrix (SVG `feColorMatrix` applied by the test harness only, not shipped): `docs/progress/ux-review/colour/<mode>-<deuteranopia|protanopia|tritanopia>.webp`, plus `<mode>-raw.webp`, `contrast-{navy,chart,satellite}.webp`, `red-green-{navy,chart,satellite}.webp` and the phone sheets.

## Measurements

Lighthouse, local production build, headless Chromium with software WebGL (so Performance is dominated by TBT and is noisy: three runs for before, two for after, median or range shown).

| | Performance | Accessibility | Best Practices | SEO |
| - | -: | -: | -: | -: |
| Desktop before | 71 | 100 | 96 | 82 |
| Desktop after | 71 to 72 | 100 | 96 | 100 |
| Mobile before | 72 | 96 | 96 | 82 |
| Mobile after | 72 | 100 | 96 | 100 |

A first attempt that lazy-loaded the map chunk cost 2 to 3 Performance points: it moves the work after first paint, so TBT grows even though nothing gets slower. That change was reverted; the vendor chunk split stays.

Layout checks (`390×844`, `820×1180`, `1440×900`, in base, search and drawer states):

| | Before | After |
| - | -: | -: |
| Touch targets under 44 px (phone, tablet) | 35 and 35 | 0 and 0 |
| Overlapping docks (phone) | legend × layers in all states, legend × drawer | none |
| Horizontal page scroll | none | none |

Text contrast against the rendered glass (median backdrop behind the text, WCAG ratio; all three basemaps): search placeholder 4.2 / 3.6 / 4.2 before (Navy / Chart / Satellite), 6.9 / 6.8 / 6.9 after; legend and chips 8.0 to 13.2 before, 13.5 to 16.2 after; attribution on Chart 1.3 before, 15 after.

## Remaining and not done

- `/api/replay` 403 console error when replay is unconfigured (backend and Pages worker behaviour; known).
- `llms-txt` and `agentic-browsing` Lighthouse items are not applicable to this app.
- Hull shapes cannot be shown below zoom 6 without losing the dot density the overview relies on.
- Real-device testing (iOS Safari rubber-banding, dynamic toolbar) was not possible; layout uses `dvh`/`innerHeight` and `env(safe-area-inset-*)` and was checked in Chromium device emulation only.
