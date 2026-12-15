# Logo directions and the SeaLaneLog logo

**Current: direction C (port gate), under the name SeaLaneLog.** The files are in `sealanelog/` (wordmark SEALANELOG with LANE in the accent colour; regenerate with `build_sealanelog.py` and `render_sealanelog.mjs`, same requirements as below). The previous name's set in `nautigraph/` is kept for reference.

**Previous: direction C (port gate), under the name Nautigraph.** The final files are in `nautigraph/` (lockups on dark and light, bare marks, app icons, `png/` renders, `comparison.png`). `mark-small-*` and `app-icon-small.svg` are the simplified variants for 48 px and below. Regenerate with `PYTHONPATH=docs/brand uv run --with fonttools python docs/brand/build_nautigraph.py` then `node docs/brand/render_nautigraph.mjs` (needs `playwright-core`; set `CHROME`, and `PLAYWRIGHT_RESOLVE_FROM` if it is not installed locally). The web assets in `frontend/public` are copies of these files.

The three original proposals below are kept for reference (they use the former working name).

| Option | Idea | Files |
| --- | --- | --- |
| A · Track | A sailed route ending in a heading arrow | `option-a-track/` |
| B · Porthole | A porthole onto the sea, vessel above the horizon wave | `option-b-porthole/` |
| C · Port gate | A hexagonal port geofence with a vessel leaving it | `option-c-portgate/` |

Each folder holds `mark-on-dark.svg`, `mark-on-light.svg` (mark only), `lockup-on-dark.svg`, `lockup-on-light.svg` (mark plus outlined wordmark) and `app-icon.svg` (square, rounded, navy background, for the favicon and app icons).

- `comparison.png` is the one-page comparison (`comparison.html` is its source).
- `renders/` has PNGs at 16, 32, 180 and 512 px, named `<option>-<mark|icon>-<dark|light>-<size>.png`. `mark` renders sit on their own matching background, `icon` renders show the app icon on a dark or light surface.
- Wordmarks are outlined from Noto Sans (SIL Open Font License), so no font is needed to display the SVGs.
- Regenerate: `uv run --with fonttools python docs/brand/build_brand.py`, then `node docs/brand/render.mjs` (needs `playwright`; set `CHROME` to a Chrome binary and, if playwright is not installed locally, `PLAYWRIGHT_RESOLVE_FROM` to a `node_modules/` path).

Palette: navy `#071526`, cyan `#67e8f9` (dark contexts) / deep blue `#0b4a6f` (light contexts), amber `#fbbf24` / `#b45309` accent.
