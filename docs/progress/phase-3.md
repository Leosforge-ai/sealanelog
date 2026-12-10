# Phase 3 · Live maritime map

Implemented on `phase-3-frontend` from verified local main `2b8ac64f8cf6d535d5303063ceff89a1b0f3a51d975dc30f4a27fa06056eddb8`.

## Live stream

Send `{"action":"subscribe","bbox":[west,south,east,north],"categories":["Cargo"]}` to `/ws/live`. Omit `categories` to select all, or send an empty array to select none. A west bound greater than the east bound crosses the antimeridian. Invalid subscriptions close with code 1008. The socket honors the same configured origins and origin regex as the REST API.

The server sends an initial `snapshot` at the next one-second tick. Each `delta` contains changed vessel records in `upserts` and departed MMSIs in `removed`. An idle delta has two empty arrays. Clients replace local state on any `snapshot`, including when the combined delta would exceed the 5,000-vessel frame cap. Vessel records carry named `latitude` and `longitude` fields.

## Verification

| Command | Result |
| --- | --- |
| `cd backend && uv run pytest -q` | Exit 0, 12 passed. Starlette emits a TestClient/httpx deprecation warning. |
| `cd backend && uv run ruff check .` | Exit 0, all checks passed. |
| `cd frontend && npm run typecheck` | Exit 0. |
| `cd frontend && npm run build` | Exit 0, 973 modules transformed. Vite warns that the main map bundle is 2.12 MB minified and 591 KB gzip. |
| `cmp frontend/public/_redirects frontend/dist/_redirects` | Exit 0. The output also contains `index.html`, compiled CSS, and bundled JavaScript and WebGL assets. |
| `git diff --check` | Exit 0. |

The browser checks used Playwright with installed Chromium, real Digitraffic data and an isolated DuckDB file. Exact runtime commands from the worktree root follow.

```sh
cd backend && env API_PORT=8003 API_HOST=127.0.0.1 DUCKDB_PATH=/tmp/openseawatch-phase3.3O5wyz/live.duckdb R2_ACCOUNT_ID='' ENABLE_DIGITRAFFIC=true uv run python -m app.main
```

```sh
cd frontend && env VITE_PORT=5173 VITE_API_BASE_URL=http://localhost:8003 VITE_WS_URL=ws://localhost:8003/ws/live npm run dev -- --host localhost
```

```sh
export VITE_PORT=5173 VITE_API_BASE_URL=http://localhost:8003 VITE_WS_URL=ws://localhost:8003/ws/live
cd frontend && npm run typecheck && npm run build
npm exec vite preview -- --host localhost --port 5173 --strictPort
```

| Browser check | Result |
| --- | --- |
| `node /tmp/openseawatch-phase3.3O5wyz/smoke.mjs` | Exit 0 against both Vite dev and built preview. The static preview rendered 845 live markers and loaded CARTO vectors. Clicking a live vessel opened its drawer with a two-point track. Search flew to it. Cargo filtering removed other markers, seamarks requested OpenSeaMap tiles, and the missing ports endpoint returned 404 with a clear status in the UI. |
| `node /tmp/openseawatch-phase3.3O5wyz/port-smoke.mjs` | Exit 0 against built preview. A browser-only fixture for the Phase 2 ports response exercised picking a ScatterplotLayer marker, opening the port inspector, and searching by UN/LOCODE. |

## Runtime configuration and integration

- Set `VITE_API_BASE_URL` and `VITE_WS_URL` at build time for Cloudflare Pages. The defaults target the local API on port 8000, and the WebSocket URL derives from the API URL when omitted. Set `VITE_PORT` when running the Vite development server. The frontend reads Vite variables from the repository root or process environment.
- Set backend `CORS_ORIGINS` to the comma-separated allowed frontend origins. For allowed Cloudflare Pages previews, a shell setting such as `CORS_ORIGIN_REGEX='https://.*\.pages\.dev'` works for both HTTP and WebSocket requests.
- CARTO Dark Matter and OpenSeaMap require network access. Set the public build variable `VITE_CARTO_API_KEY` for CARTO's keyed tile service. WebGL is required for map rendering.
- On the parallel Phase 3 base, the frontend treats missing `/api/ports` as unavailable and uses the inline track and port calls from `/api/vessels/{mmsi}`. The Anomalies tab is a placeholder. The optional `VITE_R2_PUBLIC_URL` is read by configuration, with snapshot fallback scheduled for Phase 7.
- Merge touchpoints are the router registrations in `backend/app/main.py` and dependency reconciliation in `backend/pyproject.toml` and `backend/uv.lock` if another branch adds WebSocket support. Recognition can supply the registry category, which takes precedence over the live router's AIS ship-type fallback. Phase 2 populates the ports overlay through `GET /api/ports`. Future drawer work can add tabs in `VesselDrawer.tsx`.

## Files

- Backend route, registration, and tests: `backend/app/api/ws_live.py`, `backend/app/main.py`, `backend/tests/test_ws_live.py`.
- Backend package files: `backend/pyproject.toml`, `backend/uv.lock`.
- Frontend scaffold and deployment: `frontend/.gitignore`, `frontend/index.html`, `frontend/package.json`, `frontend/package-lock.json`, `frontend/public/_redirects`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/wrangler.toml`.
- App and UI: `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/components/LayerControls.tsx`, `frontend/src/components/MaritimeMap.tsx`, `frontend/src/components/SearchBar.tsx`, `frontend/src/components/VesselDrawer.tsx`.
- Frontend configuration, live state, types, and color palette: `frontend/src/config.ts`, `frontend/src/hooks/useLiveVessels.ts`, `frontend/src/types/maritime.ts`, `frontend/src/utils/shipColors.ts`.
- Phase report: `docs/progress/phase-3.md`.
