# Wave 3 integration

Local `main` merged Phase 4 commit `52eda8f` in `0381896`, then Phase 6 commit `499302b` in `7f4cde7`. The latter merge includes the licensing, contract, and configuration changes. Both verified phase commits are ancestors of `main`.

## Changes

- `backend/app/main.py`, `backend/app/db/{writer,connection,lake_flusher}.py`, and the replay and MRV CLIs share one serialized lake publication path for AIS partitions, reference files, events, and snapshots. The lifespan drains the hot writer before final publication. Existing router registrations, periodic workers, and safe retention remain active.
- `backend/app/ingestion/{source_licenses,openwaters,enrichment}.py`, `backend/app/state/live_store.py`, `backend/app/engines/voyages.py`, `backend/app/schemas.py`, and `backend/app/db/migrations.sql` carry the tier-specific source tags and derive `commercial_safe` from all contributing hot and archived observations before timestamp deduplication. Migration leaves existing voyages false. Late restricted fixes downgrade affected voyages and invalidate their publication watermark. OpenSanctions evidence stays in OpenSeaWatch vessel and anomaly views.
- `backend/app/api/routes_voyages.py` and `CONTRACT_CARBON_AGENTS.md` implement context v1.1. The context defaults to commercially eligible continuous legs, with an MRV-only vessel reference or `NOT_FOUND` as fallback. Listing defaults to all legs. The voyage Parquet projection includes a boolean `commercial_safe` and the TTW fields. Direct commercial readers must apply `WHERE commercial_safe IS TRUE`.
- `.env.example` and `backend/app/config.py` document and support Open Waters tiers, R2 endpoints, and credentialed CORS. `backend/pyproject.toml` and `backend/uv.lock` include the MRV workbook importer dependency.
- `frontend/src/App.tsx`, `styles.css`, `components/{ReplayBar,RecognitionModal,VesselDrawer}.tsx`, and `types/maritime.ts` preserve both footer controls and the Emissions drawer. Backend tests cover the merge, licensing, archive handling, CORS, and the published schema. `PROJECT_SPEC.md` and the phase reports reflect the current integration.

The code merge changed 39 tracked paths from the Wave 2 base. Use `git diff --name-status 40752bf..7f4cde7` for the full list.

## Verification

| Command | Exit | Result |
| --- | ---: | --- |
| `git merge --no-ff 52eda8f -m "Merge branch 'phase-4-r2-lake'"` | 0 | Created `0381896`. |
| `git merge --no-ff 499302b -m "Merge branch 'phase-6-emissions'"` | 1 | Git reported conflicts in config, writer, App, and CSS. Resolution was committed by `git commit -m "Merge phase-6-emissions and enforce Wave 3 voyage licensing"`, exit 0. |
| `cd backend && uv lock && uv sync` | 0 | Resolved 34 packages and installed `openpyxl==3.1.5` and `et-xmlfile==2.0.0`. |
| `cd backend && uv run pytest -q` | 0 | 101 passed in 18.24 s with one Starlette TestClient deprecation warning. |
| `cd backend && uv run ruff check .` | 0 | All checks passed. |
| `cd frontend && npm run typecheck && npm run build` | 0 | TypeScript passed. Vite transformed 975 modules and built in 3.89 s. The existing map bundle triggered the 500 kB chunk warning. |
| `cd frontend && test -s dist/index.html && test -s dist/_redirects && find dist/assets -maxdepth 1 -type f -printf '%f %s bytes\n'` | 0 | Both static files exist, with four JavaScript assets and one CSS asset. |
| `git merge-base --is-ancestor 52eda8f HEAD && git merge-base --is-ancestor 499302b HEAD && git diff --check 40752bf..HEAD` | 0 | Both phase tips are ancestors and the diff passes whitespace checks. |

The tracked-tree search for the retired enrichment provider name, acronym, and hostname returned zero matches. The staged template check confirmed the exact requested endpoint, bucket, origins, tiers, and empty credential fields.

`bash /tmp/openseawatch-wave3.Y6E9rEy3/run.sh` exited 0 with Uvicorn on `8063`, Vite on `5193`, and an isolated DuckDB and lake. Chromium passed replay play, pause, seek, and return to live, opened the Emissions drawer, and submitted a PNG in the recognition modal with weights unset. It reported zero page errors. The track endpoint returned three archived fixes and the local lake contained AIS, MRV, voyage, and snapshot files. The preview-origin preflight accepted all three Access headers. A request with a fixture cookie and service token headers received the matching origin and `Access-Control-Allow-Credentials: true`. The test suite also verified that a disallowed origin receives no allow-origin header.

The standalone check from `backend` ran `env DUCKDB_PATH=/tmp/openseawatch-wave3.Y6E9rEy3/cli/test.duckdb LAKE_PATH=/tmp/openseawatch-wave3.Y6E9rEy3/cli/lake R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY= R2_BUCKET=openseawatch-data uv run python -m app.ingestion.replay --file /tmp/openseawatch-wave3.Y6E9rEy3/sample.csv --speed 1000000`. It exited 0 and wrote the hourly AIS and voyage files. `ss -ltn 'sport = :8063 or sport = :5193'` showed no listeners after shutdown.

## Configuration and limits

- A credential-free run uses the local lake even with the default `R2_BUCKET=openseawatch-data`. Live R2 I/O needs `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, and `R2_SECRET_ACCESS_KEY`. Local tests verified temporary DuckDB secret registration and the optional `R2_ENDPOINT_URL` override with fixture credentials. Live R2 I/O was outside this run. [DuckDB R2 configuration](https://duckdb.org/docs/stable/extensions/httpfs/s3api)
- Open Waters streaming requires `OPENWATERS_API_KEY`; a commercial subscription is required to set `OPENWATERS_TIER=commercial`. Tests exercised both tier tags with fixture AIS frames. Authenticated streaming and ONNX model inference were outside this run.
- Cloudflare Access headers are allowed by CORS. A Cloudflare Access policy handles authentication. The optional `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` settings document future backend JWT validation. No live Cloudflare settings were changed.
- The API applies a late licensing downgrade when the writer commits the observation. A previously downloaded Parquet file remains a snapshot, and the lake's copy reflects that downgrade on the next successful export.
