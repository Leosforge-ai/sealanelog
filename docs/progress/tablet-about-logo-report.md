# Report: tablet layout, About/Impressum/Datenschutz, logo directions

Worktree `/home/leo/orca/workspaces/openseawatch/tablet-about-logo`, branch `feat/tablet-about-logo` (main merged in, including 441fe8e). Local only, not pushed, not deployed. Frontend, docs and PROGRESS.md only: `frontend/public/_worker.js`, `CONTRACT_CARBON_AGENTS.md` and `backend/` are identical to main.

## 1. Tablet issues found and fixed
Screenshots in `docs/progress/tablet-layout/` (`*-before-*` and `*-after-*`; headless Chromium with touch emulation, Satellite, Red-green safe, seamarks on, mocked API).

| Issue (1280x800 touch, reproduced) | Fix |
| --- | --- |
| Dock (zoom, chips, basemap, colour vision) is 44 px-per-control on touch, about 290 px tall, and the drawer reserved a fixed 17 rem, so the dock covered Callsign and Length. Same overlap at 1024x768 and 1366x1024. | Drawer and dock now share one right-hand rail (flex column), so overlap is impossible by construction. The dock folds to zoom plus a layers button while a drawer is open on touch screens and windows under 820 px tall, and the user can expand it (the drawer shrinks and scrolls). |
| Legend large (two columns, 44 px rows, about 300 px tall). | Three columns, 40 px rows on touch: about 170 px tall. |
| Portrait 800x1280: replay bar touched the header; wordmark hidden below 1024 px. | Replay bar sits lower and only goes bottom-centre from 1280 px; wordmark shows when no drawer is open. |
| Attribution pill truncated; no room for legal links. | Pill wraps and carries About, Impressum, Datenschutz; docks sit above it below 1280 px. |
| Tooltip on touch: no hover on a tablet, a tap would leave a tooltip stranded over the drawer. | Tooltip is off when `(hover: none)`; verified `matchMedia('(hover: hover)')` is false in the touch contexts and true on desktop. |
| Busy map: seamarks plus the track. | Seamarks dim to 40 % while a vessel is selected; the track gets a dark casing. |

Overlap check (bounding boxes of header, drawer, port panel, dock, legend, replay bar, attribution pill, tooltip) is clean for closed, replay, search, drawer, dock-toggled, port-calls and drawer+replay states at 1280x800, 1024x768, 800x1280, 1366x1024, and at phone 390x844 and desktop 1440x900. Callsign is not covered at any size.

## 2. Pages
`/about`, `/impressum`, `/datenschutz`: lazy chunks with no map libraries (the entry no longer preloads deck or maplibre; a test guards this) and zero `/api` or `/ws` requests. Direct loads rely on the existing `_redirects` fallback; `_routes.json` is unchanged (`/api/*`, `/ws/*`), so the worker is not invoked; tests cover this. Links: wordmark, footer pill, mobile Layers sheet, every page.

Placeholders the owner must fill, in `frontend/src/pages/operator.tsx`: `[NAME]`, `[STREET]`, `[POSTCODE CITY]`, `[EMAIL]`, `[PHONE optional]`. A banner shows on the Impressum and privacy page until none start with `[`. Also check: the supervisory-authority wording, the § 18 Abs. 2 MStV line, and the sentence on the optional R2 snapshot (delete if `VITE_R2_PUBLIC_URL` is unset). The text is a template, not legal advice, and should be reviewed by the owner (and a lawyer if in doubt).

### External requests listed in the privacy page
- Own origin: static assets, `/api/health`, `/api/vessels`, `/api/vessels/{mmsi}`, `/api/ports`, `/ws/live`; `/api/replay` only in dev or if `VITE_REPLAY_OFFERED=true`.
- Third parties, direct from the browser: `tiles.openfreemap.org` (Navy and Chart styles, tiles, fonts, sprites), `wms.gebco.net` (Chart), `tiles.openseamap.org` (seamarks, only when on), `tiles.maps.eox.at` (Satellite). A test checks that the page names every host in `basemaps.ts`.
- Optional: `VITE_R2_PUBLIC_URL/live/latest_snapshot.json` (only if configured).
- Cloudflare-injected, not in the repo: Web Analytics beacon (`static.cloudflareinsights.com`, `cloudflareinsights.com`), `CF_Authorization` under Access, possibly `__cf_bm`.
- Storage: `localStorage` `osw_basemap` and `osw_colour_mode` only (a test cross-checks the source). No cookies, sessionStorage or IndexedDB. The worker drops upstream `Set-Cookie` and forwards only Accept, Origin and conditional headers, never cookies or the visitor IP.
- Recognition: `POST /api/recognize/image` is **not reachable** through the public proxy. The worker only passes GET on an allowlist, so it answers 403 before the backend; the image is uploaded to Cloudflare's edge in the request body but not forwarded, and the modal shows "Recognition is unavailable." The page says exactly that. Self-hosted, the backend classifies in memory and does not store the image.

## 3. Logo directions (`docs/brand/`, not applied)
Comparison: `docs/brand/comparison.png` (source `comparison.html`). Per option: `mark-on-dark/light.svg`, `lockup-on-dark/light.svg`, `app-icon.svg`; PNGs at 16, 32, 180, 512 on dark and light in `docs/brand/renders/`.
- A · Track: `option-a-track/`, a sailed route ending in a heading arrow.
- B · Porthole: `option-b-porthole/`, a porthole with a vessel above the horizon wave (strongest silhouette).
- C · Port gate: `option-c-portgate/`, a hexagonal port geofence with a vessel leaving it (echoes the current hexagon favicon).
No ship silhouette, anchor, globe, fish or orange. Regenerate with `build_brand.py` and `render.mjs`.

## Owner additions
- No user-facing mention of carbon agents or the contract (grepped).
- Port Calls tab: compact table, newest first, own scroll area capped at `min(20rem, 42dvh)` (about 10 rows), "In port" for open calls, duration column, note that it covers the stored history.
- Drawer shows "Last seen N h ago" from `latest_position.ts`; over 3 h old it replaces Underway or Berthed and the Specs tab says the values come from that report. Replay is exempt.
- Not done: fading stale vessels on the map. The WebSocket frame has no report timestamp, so it needs a backend `ts` (or `last_seen`) field per vessel first.

## make test
Exit 0: pytest 171 passed, ruff clean, tsc clean, Vite build with `dist/_worker.js` intact, frontend node tests 41 passed (new: `tests/pages.test.mjs`, `tests/vessel-panel.test.mjs`).

## Notes for the owner
EOX Sentinel-2 cloudless is CC BY-NC-SA 4.0 (non-commercial); the About page says so. Open Waters data is described only as "used under the Open Waters API terms". The drift/jitter cleaning job is described as offline and not yet applied to the live map, matching main's merge note.
