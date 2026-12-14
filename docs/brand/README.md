# OpenSeaWatch logo directions

Three proposals, none applied yet. The app still uses the inline hexagon favicon in `frontend/index.html` until the owner picks one.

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
