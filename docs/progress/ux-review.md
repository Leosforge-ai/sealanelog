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

Shape is a second cue. Six visual classes, each with its own hull silhouette in the icon atlas, legend and tooltip (shared by the AIS categories as before: Passenger and High speed, Pleasure, Military and Other):

| Class | Shape | Off | Red-green safe | Blue-yellow safe | High contrast |
| - | - | - | - | - | - |
| Cargo | pentagon hull | amber | yellow | orange | yellow |
| Tanker | teardrop | red | blue | red | red |
| Passenger | arrowhead | green | white | white | white |
| Fishing | hull with cross-bar | cyan | vermilion | cyan | magenta |
| Tug / service | squat hexagon | violet | bluish green | light pink | orange |
| Other | kite | slate | slate | slate | grey |

Below zoom 6 vessels are dots (colour only, as before); hull shapes start at zoom 6.

### Verification of distinguishability

Simulation: Machado et al. 2009 matrices at full severity in linear RGB. The test `frontend/tests/colour-mode.test.mjs` computes the smallest CIE76 ΔE between any two classes:

| Palette | Simulation | Minimum ΔE required | Result |
| - | - | - | - |
| Original | deuteranopia | (must fail) | fails, which is the reason for the modes |
| Red-green safe | deuteranopia and protanopia | 22 | passes |
| Blue-yellow safe | tritanopia | 22 | passes |
| High contrast | all three | 15 | passes |

Screenshots rendered through each matrix (SVG `feColorMatrix` applied to the whole page by the test harness only, not shipped): `docs/progress/ux-review/colour/<mode>-<deuteranopia|protanopia|tritanopia>.webp`, plus `<mode>-raw.webp`, `contrast-{navy,chart,satellite}.webp`, `red-green-{navy,chart,satellite}.webp` and the phone sheets.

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
