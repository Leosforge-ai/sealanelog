# Phase 6 — TTW emissions and Carbon-Agents bridge

Implemented on `phase-6-emissions` from local `main` at `40752bf28b4d81ebf19e451c6ebbb7ccb053e13742251fadda799d65ed5c8e7c`. Existing uncommitted Phase 6 work was preserved and completed in place.

## Scope

- Import annual EU THETIS-MRV workbooks with `uv run python -m app.ingestion.thetis_mrv --file /path/to/annual-report.xlsx --year 2025` from `backend`. The importer discovers the report headers, prefers full-year reports when the workbook has separate full and partial sheets, upserts by IMO and year, backfills vessel classes, and publishes the MRV Parquet dataset through the writer. Run the CLI with the API stopped when both use the same local DuckDB file. The API loads the MRV calibration reference on startup. [EMSA THETIS-MRV](https://www.emsa.europa.eu/thetis-mrv.html)
- Live snapshots expose TTW kg CO₂/h, kg CO₂/nm and basis on REST and WebSocket. The baseline uses representative vessel power and service speed, cubic propulsion load and mode-specific auxiliary and boiler power. Verified MRV underway intensity scales with the square of the speed ratio. [IMO Fourth GHG Study, Table 17](https://ghgsmart.imo.org/wp-content/uploads/2023/05/Fourth-IMO-GHG-Study-2020-Full-report-and-annexes_compressed.pdf#page=96) · [EPA port inventory guidance](https://www.epa.gov/ports-initiative/port-and-goods-movement-emission-inventories)
- The normal berth path assembles legs from the preceding closed call and deduplicated hot and archived AIS fixes. The writer commits the voyage with the batch and publishes contract-shaped ZSTD Parquet. The bridge supports arrival filters, the ±30-day date match, and contiguous multi-leg paths within 90 days. Provenance includes available source names and a URI once the writer has recorded publication.
- The Emissions drawer shows live estimates, verified annual history and EU ETS scope. The bottom-bar recognition modal accepts JPEG and PNG and displays the classifier result or the weights configuration state.

## Verification

| Command | Exit | Result |
| --- | ---: | --- |
| `cd backend && uv run pytest -q` | 0 | 82 passed. Existing Starlette TestClient deprecation warning. |
| `cd backend && uv run ruff check .` | 0 | All checks passed. |
| `cd frontend && npm run typecheck` | 0 | TypeScript completed without errors. |
| `cd frontend && npm run build` | 0 | Vite built `frontend/dist/index.html`, bundled assets and `_redirects`. Existing map bundle exceeds Vite's 500 kB warning threshold. |
| `git diff --check` | 0 | No whitespace errors. |

The backend gate ran as `cd backend && uv run pytest -q && uv run ruff check .`. The frontend gate ran as `cd frontend && npm run typecheck && npm run build`. Build settings pointed at API port 8006 and Vite used port 5176.

- Imported official EMSA reports 2023 v92 (12,829 annual records), 2024 v255 (14,187), and 2025 v92 (17,466) using the CLI against an isolated temporary DuckDB and local lake. All three imports exited 0. Openpyxl reported missing default styles and used its fallback.
- The scoped browser and HTTP smoke test exited 0. With Uvicorn on 8006 and Vite on 5176, it verified health, an MRV-calibrated TTW `EXACT` response and published local Parquet URI, the `NOT_FOUND` response, the WebSocket connection, the Emissions drawer and verified annual history, and the PNG recognition response with weights unset. Both services were terminated and both ports were checked for listeners.
- The automated suite exercises the normal berth-to-voyage path, all context outcomes, WS snapshot fields, verified MRV history, coverage and hubs, and ZSTD Parquet types and round trips. Its Phase 4-style hourly input partition is an isolated fixture.

## Runtime settings and limits

- Local Parquet is the default when R2 credentials are unset. Cloudflare R2 I/O requires `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET`. Remote R2 reads and writes were outside the local verification.
- ONNX inference needs `CV_MODEL_PATH`, SeaShips weights, and the Phase 5 optional runtime dependencies. The browser check used the unconfigured path. The suite also exercises configured response handling with a test adapter.
- AIS distance sums observed fixes. Track coverage indicates how many hourly buckets contain a fix and can be low when reception is sparse. Named AIS feed provenance depends on available hot or archived points. DuckDB's native Parquet writer encodes columns as optional at the file metadata level, while the voyage model supplies the required values.
- The scoped runtime used controlled AIS positions and official MRV data. External live-feed delivery was outside that smoke test.

## Files and integration touchpoints

| Area | Files |
| --- | --- |
| API | `backend/app/api/routes_vessels.py`, `backend/app/api/routes_voyages.py`, `backend/app/api/ws_live.py`, `backend/app/main.py` |
| Engines and persistence | `backend/app/config.py`, `backend/app/db/writer.py`, `backend/app/engines/emissions.py`, `backend/app/engines/voyages.py`, `backend/app/ingestion/thetis_mrv.py`, `backend/app/state/live_store.py` |
| Dependencies and tests | `backend/pyproject.toml`, `backend/uv.lock`, `backend/tests/test_api.py`, `backend/tests/test_emissions_voyages.py`, `backend/tests/test_ws_live.py` |
| Frontend | `frontend/src/App.tsx`, `frontend/src/components/RecognitionModal.tsx`, `frontend/src/components/VesselDrawer.tsx`, `frontend/src/styles.css`, `frontend/src/types/maritime.ts` |
| Progress | `docs/progress/phase-6.md` |

Expected merge touchpoints are the Phase 4 writer and lake scheduler, shared retention config, app lifespan and router registration, live store and vessel summaries, and the app bottom bar and frontend types/styles. Coordinate Phase 4 and Phase 6 reference/event exports so each dataset uses one writer-owned schedule. Phase 6 uses the frozen migration, schemas, and Carbon-Agents contract.
