# Wave 2 integration

## Local merge and verification

Started on clean `main` at `2b8ac64`. Merged the verified heads with `--no-ff` in this order.

| Branch | Verified head | Merge commit |
| --- | --- | --- |
| `phase-2-ports` | `a72208a` | `d85d491` |
| `phase-5-recognition` | `cc20620` | `eb230b0` |
| `phase-3-frontend` | `10c4cc9` | `649db8e` |

Kept the vessels, ports, events, recognition and live WebSocket routers, explicit and regex CORS settings, and the union of the dependency manifests. Ran `uv lock` and `uv sync` from `backend`. Both exited 0.

| Check | Merge baseline | Integrated |
| --- | --- | --- |
| `cd backend && uv run pytest -q` | Exit 0, 73 passed in 5.81 s | Exit 0, 75 passed in 6.83 s |
| `cd backend && uv run ruff check .` | Exit 0, all checks passed | Exit 0, all checks passed |
| `cd frontend && npm run typecheck` | Exit 0 | Exit 0 |
| `cd frontend && npm run build` | Exit 0, 973 modules | Exit 0, 973 modules |

Both pytest runs emitted Starlette's `httpx` TestClient deprecation warning. Both builds emitted Vite's large-chunk warning. `npm ci` exited 0 before the baseline checks.

## Integration

- `backend/app/main.py`, `state/live_store.py` and `ingestion/ports_seeder.py` load the registry, latest fixes and open calls before live ingestion starts. When the registry is empty, the service imports the offline sample as nine rows with `source=SAMPLE`.
- Both Digitraffic handlers use the same live store. A newer fix can advance port state and trigger position anomaly checks. Out-of-order fixes are retained as history and duplicates are coalesced by MMSI, timestamp and source. Newer static messages reconcile MID flag and AIS classifications, check IMO changes and fill a missing IMO on an open call.
- `db/writer.py` batches positions, latest vessel state, recognized metadata, port calls and anomalies in one DuckDB transaction every five seconds and at graceful shutdown. The schema and locked GLEC strings are unchanged.
- `api/routes_vessels.py` and `api/ws_live.py` expose recognition and current port state in live summaries. The frontend drawer uses those fields and the persisted anomalies from vessel detail. Map and track coordinates stay in longitude, latitude order.
- `tests/test_wave2_integration.py` uses real Digitraffic parsing, both handlers and the app lifespan with isolated DuckDB files. It checks all four anomaly types, the calls and vessels APIs, a berth and its departure across restarts, duplicate and stale handling, and startup with an existing registry. The API and WebSocket regression tests check the changed fields.

## Port registry inputs and limits

- With the service stopped, import a local registry into a fresh configured database from `backend` using `uv run python -m app.ingestion.ports_seeder --wpi-file /path/to/UpdatedPub150.csv --locode /path/to/locode.csv --write`. Omit `--write` for JSON output. The port index loads at startup.
- A live NGA check returned HTTP 503 on all three attempts. The command logged the response and missing local WPI file, then emitted five UN/LOCODE rows and exited 0. An explicit local WPI and UN/LOCODE import separately wrote nine rows to a temporary DuckDB file with exit 0.
- Sample port positions and offshore classifications are suitable for integration checks. Global port-call and dark-gap coverage requires a real registry. Confirmed berths rehydrate with the matching open call. A pending approach starts a fresh dwell timer after restart. The default `PORT_CALL_MIN_DWELL_MIN` is 15. Digitraffic requires no credentials.
- AIS-based GLEC class is inferred from available ship type and dimensions. `other` covers insufficient evidence. No Phase 4 or 6 work is included.

## Live Digitraffic and browser smoke

On 2026-12-10 at 15:27 UTC, the end-to-end probe launched Uvicorn and Vite on loopback with a fresh temporary DuckDB file. The probe exited 0.

- At 0.88 s, `/api/health` reported 893 live vessels and both Digitraffic feeds. Upstream REST returned HTTP 200 on locations (893 of 893 accepted) and metadata (784 of 784 accepted). Local `/api/vessels` returned 893 unique MMSIs with valid coordinates, 890 flags and 507 vessel classes other than `other`.
- MQTT granted QoS 0 to both subscriptions. The first accepted fix, MMSI 273323610 at 15:27:49Z, was present once in DuckDB. Metadata for MMSI 341477002 at 15:27:49.488Z was also persisted. The app logged a five-second commit. After shutdown the isolated database held 1,194 fixes, 893 latest states, 896 vessel records, nine ports and four anomalies.
- `/ws/live` returned a snapshot with 893 vessels and a delta with 30 updates. Chromium rendered 840 initial markers with CARTO vector tiles, opened vessel 636025692 by clicking its marker, displayed its flag and track statistics, and flew to sample port `FIXYZ` from search. The port calls and anomaly tabs loaded, and there were zero uncaught page errors.
- `/api/ports/UN:FIXYZ/calls` returned HTTP 200 with no calls during the short live run. `/api/anomalies` returned four impossible-speed events. The isolated integration test supplies evidence for the full dwell and departure sequence and all four anomaly types.
- The probe terminated both servers and Uvicorn logged application shutdown complete. The subprocesses returned `-15` (Uvicorn) and `143` (Vite) after SIGTERM.
