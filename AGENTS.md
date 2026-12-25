# AGENTS.md — Operating Rules for Autonomous Implementation

## Mission
Build **SeaLaneLog**, a free, open-data maritime visualization, port-call tracking, vessel recognition, and TTW emissions activity platform defined in `PROJECT_SPEC.md` and `CONTRACT_CARBON_AGENTS.md`.

## Tech Stack (Locked — Do Not Substitute)
- **Backend:** Python 3.12+, `uv` for package management, FastAPI, Uvicorn, `httpx`, `websockets`, `aiomqtt`, `openpyxl` (for EU THETIS-MRV `.xlsx`), `pydantic` v2, DuckDB 2.0 (Python package `duckdb`), `polars` for bulk loading into DuckDB (no pandas).
- **Hot Buffer Database:** Embedded local DuckDB (`data/hot_buffer.duckdb`) with `spatial` and `httpfs` extensions. Do **NOT** use MotherDuck or any paid cloud SQL database.
- **Durable Data Lake:** Hive-partitioned ZSTD Parquet files on **Cloudflare R2** (`r2://<R2_BUCKET>/...`) written via DuckDB native `TYPE r2` secrets. When R2 credentials are unset, fall back transparently to local Parquet output under `data/lake/`.
- **Live Hot State:** In-memory asyncio state store inside the backend service, flushed in single-writer micro-batches every 5 seconds to local DuckDB to avoid multi-writer locks.
- **Frontend (Cloudflare Pages):** React 19, TypeScript, Vite (static build to `frontend/dist/`), Tailwind CSS, MapLibre GL JS, Deck.gl (`@deck.gl/core`, `@deck.gl/layers`, `@deck.gl/mapbox`), OpenSeaMap seamark tile overlay.
- **CV Recognition (Optional Module):** ONNX Runtime (`onnxruntime`) behind a clean adapter interface so core tracking runs with zero GPU/PyTorch overhead.

## Hard Engineering Rules
1. **Phase-Gated Execution:** Implement strictly one phase at a time from `PROJECT_SPEC.md`. Never start Phase N+1 until every verification test in Phase N passes.
2. **Zero Silent Mocks in Production Paths:** Never replace real API connectors with hardcoded fake ships unless explicitly inside `tests/` or `backend/app/ingestion/replay.py`.
3. **Resilient Ingestion:** All external HTTP/MQTT/WebSocket connectors must implement exponential backoff, timeouts, schema validation, and dead-letter logging.
4. **Coordinate Order Discipline:** Always store and pass `latitude` and `longitude` as explicit named fields in Python/JSON. In Deck.gl and GeoJSON, enforce `[longitude, latitude]`. Validate `-90 <= lat <= 90` and `-180 <= lon <= 180`; discard AIS sentinel coordinates (`lat == 91` or `lon == 181`).
5. **Single-Writer DuckDB Rule:** All DuckDB writes (including Parquet flushes and retention pruning) must route through `backend/app/db/writer.py`. API routes perform read-only queries or read from the live in-memory state cache.
6. **Secrets & Config:** Read all credentials from `.env` via `pydantic-settings`. Commit `.env.example`, never `.env`.
7. **Strict Emissions Boundary (No GLEC Math):** SeaLaneLog computes and exposes **Tank-to-Wheel (TTW)** vessel-level emissions, actual sailed distances, port hubs, and audit provenance only. Do **NOT** implement Well-to-Wheel (WTT) fuel production uplifts, Shortest Feasible Distance (SFD) sea routing, cargo mass/TEU allocation, or reefer/hub accounting inside this repository; those belong exclusively to downstream GLEC carbon agents.
8. **Hot-Buffer Pruning Safety:** Never `DELETE` expired rows from `ais_positions` in local DuckDB unless their hourly Parquet partition flush has succeeded and been recorded in `lake_watermarks`.

## Orca Parallel Worktree Rules
1. **Phase 1 Schema Freeze:** Phase 1 MUST create all 9 tables in `backend/app/db/migrations.sql` and shared base models in `backend/app/schemas.py` upfront. Later worktrees must not alter existing table columns without explicit user approval.
2. **Test & Runtime Isolation:**
   - All `pytest` suites MUST use isolated temporary DuckDB databases (`tmp_path / "test.duckdb"` or `:memory:`) and never touch `data/hot_buffer.duckdb`.
   - Backend and frontend ports must read from env vars (`API_PORT`, default `8007`; `VITE_PORT`, default `5173`) so multiple Orca worktrees can run dev servers simultaneously.
3. **Strict File Ownership (Merge-Conflict Prevention):**
   - Each worktree may only create/edit files scoped to its assigned phase.
   - When registering new FastAPI routers in `backend/app/main.py` or UI tabs in `VesselDrawer.tsx`, keep edits to minimal self-contained imports/blocks to make rebasing trivial.
4. **Frozen Cross-Repo Contract:** `CONTRACT_CARBON_AGENTS.md` is the locked interface between SeaLaneLog and the separate `Carbon-Agents` repository. Never rename fields, change units, or alter enum strings defined in that file.

## Branches, Pull Requests and Approval
The code lives at `github.com/Leosforge-ai/sealanelog`; changes go through GitHub, not through local-only merges.
1. Work on a branch (never commit directly to `main`), push the branch to `origin`, and open a pull request against `main`.
2. Merges into `main`, tags, releases and deploys happen only with the owner's approval. Never merge your own pull request, force-push to `main`, or delete shared branches.
3. Never commit secrets, `.env` files, keys, tokens, operator details or data files (`data/`, Parquet, DuckDB). CI runs a gitleaks scan on every push to `main`.
4. Commit with the GitHub noreply address, never a personal email.

## Required Verification Commands
Before reporting a phase complete, run and confirm exit code 0:
- Backend tests: `cd backend && uv run pytest -q`
- Backend lint/types: `cd backend && uv run ruff check .`
- Frontend typecheck/build: `cd frontend && npm run typecheck && npm run build`

## Progress Tracking
Maintain `PROGRESS.md` at the repo root. After each phase, record:
- Files created/modified
- Verification command outputs
- Known limitations or required user `.env` keys

## Agent Secret Prohibition
Agents must never open, read indirectly, search, diff, print, or stage real dotenv files, keys, certificates, or private credential files. Never dump the shell environment. Inspect only .env.example and .gitignore for credential configuration, stage explicit paths, and verify in an isolated source copy with an allowlisted environment and dummy credentials only.
