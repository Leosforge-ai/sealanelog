# The SeaLaneLog logo

Direction C (port gate): a hexagonal port geofence with a vessel marker leaving it. The files are in `sealanelog/`: lockups on dark and light (wordmark SEALANELOG with LANE in the accent colour), bare marks, app icons, `png/` renders and `comparison.png` (source `comparison.html`). `mark-small-*` and `app-icon-small.svg` are the simplified variants for 48 px and below. The web assets in `frontend/public` are copies of these files.

- Wordmarks are outlined from Noto Sans (SIL Open Font License), so no font is needed to display the SVGs.
- Regenerate: `PYTHONPATH=docs/brand uv run --with fonttools python docs/brand/build_sealanelog.py` (shared helpers in `build_brand.py`), then `node docs/brand/render_sealanelog.mjs` (needs `playwright-core`; set `CHROME` to a Chrome binary and, if playwright is not installed locally, `PLAYWRIGHT_RESOLVE_FROM` to a `node_modules/` path).

Palette: navy `#071526`, cyan `#67e8f9` (dark contexts) / deep blue `#0b4a6f` (light contexts), amber `#fbbf24` / `#b45309` accent.
