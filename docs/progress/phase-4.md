# Phase 4 — R2 lake, worldwide AIS, enrichment, and replay

Implemented on `phase-4-r2-lake` from clean local base `40752bf28b4d81ebf19e451c6ebbb7ccb053e13742251fadda799d65ed5c8e7c`.

## Behavior

- The writer publishes completed UTC AIS hours as ZSTD Parquet. A watermark per hour records the exclusive end of the published interval. Late fixes merge with the existing object before it is replaced. Only rows in a confirmed hour and older than the retention cutoff are pruned. A failed hour retains its hot rows while other hours can publish.
- The periodic worker publishes the three reference and two event Parquet files, including schema-correct empty files. The snapshot worker publishes a live frame under `live/latest_snapshot.json`. Both intervals are configurable. The track endpoint combines recorded Parquet partitions, DuckDB rows, and recent in-memory fixes, ordered and deduplicated. Health reports the last successful AIS partition publication.
- Open Waters uses the published v1 endpoint, authenticates with a bearer key, and supports a bounding box or an MMSI watchlist. The provider assigns subscription limits by token. Set a smaller box or a watchlist if the European default exceeds the token allowance. [Open Waters AIS stream documentation](https://openwaters.io/api/ais/)
- OpenSanctions downloads the public maritime CSV daily and matches directly sanctioned vessels by IMO or MMSI. Positive matches are retained with their source datasets and a `SANCTIONED_MATCH` anomaly. GFW searches registry identities for exact MMSIs and imports recent port visits that match a local port geofence. [OpenSanctions CSV format](https://www.opensanctions.org/datasets/maritime/) · [GFW vessel search](https://globalfishingwatch.org/our-apis/documentation/docs/v3/vessels/search) · [GFW port visits](https://globalfishingwatch.org/our-apis/documentation/docs/examples/events/get-example4)
- The replay CLI streams DMA CSV or NOAA GeoParquet through the AIS and port-call intake. Browser replay preloads the configured extract and prepares historical map positions separately from live positions. One playback is shared by clients connected to the same backend. A backward seek rebuilds port-call state to the selected time. Use an extract sized for available memory and the CLI for larger files.

## Configuration

- With all four R2 variables set, DuckDB uses an in-memory `TYPE r2` secret for `r2://<R2_BUCKET>`. The bucket token needs read, list, and write permissions. Otherwise the lake is local under `data/lake/` with the default database, or next to a custom DuckDB path. Keep the hot database and its watermark catalog with the associated lake. [DuckDB S3-compatible storage](https://duckdb.org/docs/stable/extensions/httpfs/s3api)
- `LAKE_FLUSH_INTERVAL_MIN` defaults to 15 and `SNAPSHOT_INTERVAL_MIN` to 5. `HOT_BUFFER_RETENTION_HOURS` defaults to 48.
- `OPENWATERS_API_KEY` enables Open Waters. `OPENWATERS_WS_URL` overrides the endpoint, `OPENWATERS_BBOX` uses `[[south, west], [north, east]]`, and `OPENWATERS_WATCHLIST` takes a JSON array of MMSIs.
- `OPENSANCTIONS_CSV_URL` defaults to the public maritime CSV and can be set empty for offline use. `GFW_API_TOKEN` enables GFW v3.
- Set `REPLAY_FILE` for the bottom-bar controls. For a standalone replay, run `cd backend && uv run python -m app.ingestion.replay --file /path/to/ais.csv --speed 60`. Stop any backend that has the same DuckDB open before using the standalone CLI.

## Verification

| Command | Exit | Result |
| --- | --- | --- |
| `cd backend && uv run pytest -q` | 0 | 85 passed, 1 Starlette TestClient deprecation warning |
| `cd backend && uv run ruff check .` | 0 | All checks passed |
| `cd frontend && npm ci` | 0 | Lockfile install succeeded with 0 vulnerabilities reported |
| `cd frontend && npm run typecheck` | 0 | TypeScript passed |
| `cd frontend && npm run build` | 0 | Vite emitted `dist/index.html`, `dist/_redirects` and JS/CSS assets. Vite reported a chunk-size warning. |
| `git diff --check` | 0 | No whitespace errors |

A Chromium smoke test on `VITE_PORT=5174` exercised Play, Pause, seek, and Return to live against `API_PORT=8004`. Using a temporary database and local lake, a three-position DMA replay created one closed geofence port call. The track API returned all three fixes after a successful partition flush pruned them from the hot table. The standalone CLI independently persisted the same three fixes and closed port call. The live OpenSanctions CSV returned HTTP 200 and parsed 2,891 directly sanctioned identifiers, including IMO 8518780. Uvicorn and Vite were terminated after the run.

Cloudflare R2 live object upload, readback and overwrite, authenticated Open Waters streaming, and authenticated GFW Vessel and Events requests were unverified because their credentials were unavailable. Tests cover local lake behavior, in-memory R2 secret registration, Open Waters payload parsing, and GFW response handling with a mocked HTTP transport. NOAA replay was tested with a generated GeoParquet point fixture.

## Changed files

- `.env.example`
- `backend/app/api/routes_replay.py`
- `backend/app/api/routes_vessels.py`
- `backend/app/config.py`
- `backend/app/db/lake_flusher.py`
- `backend/app/db/writer.py`
- `backend/app/ingestion/enrichment.py`
- `backend/app/ingestion/openwaters.py`
- `backend/app/ingestion/replay.py`
- `backend/app/main.py`
- `backend/app/state/live_store.py`
- `backend/tests/conftest.py`
- `backend/tests/test_lake_flusher.py`
- `backend/tests/test_schema.py`
- `docs/progress/phase-4.md`
- `frontend/src/App.tsx`
- `frontend/src/components/ReplayBar.tsx`
- `frontend/src/styles.css`

Expected merge touchpoints are the FastAPI lifespan and router registration in `main.py`, settings and `.env.example`, the shared writer and live store, vessel routes, and the frontend footer and styles. Voyage assembly can use the lake track reader for fixes outside the hot window.
