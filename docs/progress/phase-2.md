# Phase 2 ports and port calls

Implemented in `phase-2-ports` from the verified base `2b8ac64f8cf6d535d5303063ceff89a1b0f3a51d975dc30f4a27fa06056eddb8`.

## Files

- `backend/app/ingestion/ports_seeder.py` loads NGA WPI and extracted UNECE code-list CSVs, logs rejected rows, and emits the merged registry as JSON. It retries the WPI download and falls back to `data/UpdatedPub150.csv`. An explicit `--wpi-file` selects offline mode.
- `backend/app/geo.py` provides Haversine distance in meters.
- `backend/app/engines/port_calls.py` indexes ports, evaluates AIS fixes, hydrates vessel state against open calls, and returns a latest snapshot and any port-call row to insert or update.
- `backend/app/api/routes_ports.py` serves read-only port listings and call history. Active calls take precedence in a limited result. Active vessel counts count distinct MMSIs with an open call at each port.
- `backend/app/main.py` imports and registers the router. These two lines are the expected merge touchpoints for other waves.
- `backend/tests/test_port_calls.py` and `backend/tests/fixtures/ports/{wpi,locode}.csv` cover the state machine, registry loading and merging, and both routes with isolated database fixtures.
- `docs/progress/phase-2.md` records Phase 2 verification and integration status.

## Verification

- `cd backend && export API_PORT=8002 && uv run pytest -q && uv run ruff check .` exited 0. Pytest reported 22 passes, including 12 added cases. Ruff reported `All checks passed!`.
- `set -o pipefail; cd backend && uv run python -m app.ingestion.ports_seeder --wpi-file tests/fixtures/ports/wpi.csv --locode tests/fixtures/ports/locode.csv | uv run python -c 'import json,sys; print(len(json.load(sys.stdin)), "ports")'` exited 0 with nine ports and two expected dead-letter warnings.
- `cd frontend && npm run typecheck && npm run build` exited 1 at `cd frontend`. The frontend starts in Phase 3 and is absent on this base.

## Configuration and integration

- `PORT_CALL_MIN_DWELL_MIN` is optional and defaults to 15. The detector starts a fresh pending dwell window on restart. A hydrated berth requires its matching open local call.
- Unresolved WPI country names are logged and skipped. The loader accepts alpha-2 codes directly and resolves country names through UN/LOCODE country heading rows or unambiguous UN/LOCODE prefixes in the WPI file.
- The NGA download returned HTTP 503 during live verification. The local CSV path and simulated HTTP success and retry paths passed. [NGA World Port Index](https://msi.nga.mil/Publications/WPI) · [UNECE UN/LOCODE releases](https://unlocode.unece.org/publications/)
- The current routes require rows in the existing `ports` and `port_calls` tables. A follow-up needs a `BatchWriter` interface to persist registry rows, call rows, and vessel port state, and a `LiveStore` hook to evaluate each accepted live fix. The Wave 2 dispatch reserves both Phase 1 files. The database schema and Carbon-Agents contract remain frozen.
