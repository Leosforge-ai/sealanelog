# OpenSeaWatch progress

## Phase 1 — Foundation and Digitraffic

Phase 1 passed on 2026-12-10 UTC. The live gate used a fresh temporary DuckDB database and the locally installed DuckDB extension cache.

### Files

- `.env.example` provides the root environment template. `.gitignore` excludes root runtime data.
- `backend/pyproject.toml` and `backend/uv.lock` define the backend and test dependencies.
- `backend/app/config.py` loads root `.env` settings, CORS, the API bind address and port, the hot-buffer path, and optional R2 credentials.
- `backend/app/schemas.py` and `backend/app/db/migrations.sql` define shared models and freeze the nine tables from the spec.
- `backend/app/db/connection.py` loads `spatial` and `httpfs`, configures a temporary R2 secret when all four settings are present, and provides read cursors. `backend/app/db/writer.py` writes transactional five-second batches and drains pending records on shutdown.
- `backend/app/state/live_store.py` hydrates latest positions and the rolling 24-hour track from DuckDB. `backend/app/ingestion/digitraffic.py` bootstraps REST locations and metadata, consumes both MQTT topics, and logs invalid feed records.
- `backend/app/main.py` manages application lifespan, CORS, and `/api/health`. `backend/app/api/routes_vessels.py` serves the vessel list and vessel detail.
- `backend/tests/test_schema.py`, `backend/tests/test_digitraffic.py`, and `backend/tests/test_api.py` cover the schema and extensions, normalization, dead letters, endpoints, batching, and restart hydration. This file records the phase gate.

### Verification

| Command | Exit | Output |
| --- | ---: | --- |
| `cd backend && uv run pytest -q` | 0 | `10 passed in 1.04s` |
| `cd backend && uv run ruff check .` | 0 | `All checks passed!` |
| `cd frontend && npm run typecheck && npm run build` | 1 | `/bin/bash: line 1: cd: frontend: No such file or directory`. The npm commands are deferred to Phase 3. |
| `cd backend && uv run python /tmp/openseawatch-phase1-gate.py` | 0 | Live Digitraffic results below. The probe launched `python -m app.main` with a temporary `DUCKDB_PATH`, loopback bind and an available `API_PORT`. It polled the local HTTP API, observed an in-process periodic commit, then opened the temporary database read-only after graceful shutdown. |

The probe started at `2026-12-10T14:22:55.622001Z`. Times below are wall-clock elapsed from just before launching the server process.

- At **0.589 s**, `GET /api/vessels` returned HTTP 200 with **912 unique vessels**. The probe validated nine-digit integer MMSIs and coordinate bounds for every row.
- At **0.763 s**, `GET /api/health` returned HTTP 200 with `live_vessel_count=912`, `active_feeds=["digitraffic_mqtt","digitraffic_rest"]`, and `lake_mode="local"`.
- `GET /api/vessels/230126940` returned HTTP 200 for `EMMA ILMARINEN`, latitude `60.416875`, longitude `26.766438`, with one track point.
- Digitraffic REST returned HTTP 200 on `/api/ais/v1/locations` with `912/912` records accepted and on `/api/ais/v1/vessels` with `793/793` accepted.
- The MQTT broker at `wss://meri.digitraffic.fi:443/mqtt` granted QoS 0 to both `vessels-v2/+/location` and `vessels-v2/+/metadata`. The application logged a valid location for `273343170` at `2026-12-10T14:22:56Z` and valid metadata for `273342810` at `2026-12-10T14:22:56.334Z`. The run logged zero dead letters.
- The probe observed the first periodic DuckDB commit at **6.953 s**. After shutdown the isolated database contained 1,151 position rows, 912 latest-state rows, and 793 static vessel rows. The exact logged MQTT location MMSI and timestamp matched one stored position.

### Runtime and limits

- Start locally with `cd backend && uv run python -m app.main`. Digitraffic requires no credentials. `API_HOST`, `API_PORT`, and `DUCKDB_PATH` can be set in the environment or root `.env`.
- First startup needs network access to install the DuckDB extensions if they are missing. Live ingestion depends on outbound HTTPS and WebSocket access to Digitraffic and covers the feed's Finnish and Baltic waters. The snapshot can include older last-known positions. The detail track is restricted to the last 24 hours.
- Setting `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET` selects R2 and registers an in-memory DuckDB secret. Tests verified registration with dummy values. Actual R2 access, Parquet export, and hot-buffer pruning are Phase 4 work. The hot buffer grows with incoming data in Phase 1.
- Port detection, the frontend, recognition and classification, emissions processing, and the carbon-agent endpoints are scheduled for later phases. The three Phase 1 endpoints read existing stored data and use empty collections or null for unavailable enrichment.

## Wave 2 — Ports, live frontend, and recognition

The local integration combines Phase 2, Phase 5, and Phase 3 in that merge order. The [Wave 2 integration report](docs/progress/wave-2-integration.md) lists the changed paths, verification results, live smoke evidence, and registry setup and limits.

## Wave 3 — AIS lake, TTW voyages, and commercial licensing

The [Wave 3 integration report](docs/progress/wave-3-integration.md) records the local Phase 4 and Phase 6 merges, Carbon-Agents contract v1.1, the AIS source licensing rules, and the verification results.
