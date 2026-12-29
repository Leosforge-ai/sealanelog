# Sealanelog progress

> Formerly OpenSeaWatch. Entries below that describe past events keep the old name.

## Phases 1–6

| Phase | Delivered and verified | Source report |
| --- | --- | --- |
| 1 · Foundation | Nine DuckDB tables, single writer, live store, Digitraffic and core API. Pytest and Ruff passed with 10 tests. The live probe accepted 912 vessels. | [Phase 1](docs/progress/phase-1.md) |
| 2 · Ports | WPI/UN/LOCODE imports, geofences, berth and departure detection, and port routes. Pytest and Ruff passed with 22 tests. The fixture import emitted nine ports. | [Phase 2](docs/progress/phase-2.md) |
| 3 · Map | MapLibre/Deck.gl, live WebSocket, filters and drawers. Pytest and Ruff passed with 12 tests. Typecheck and the 973-module build passed. | [Phase 3](docs/progress/phase-3.md) |
| 4 · Lake and replay | Parquet partitions, retention safety, archive queries, Open Waters, OpenSanctions and replay. Pytest and Ruff passed with 85 tests. Typecheck and build passed. The local replay smoke verified three stored fixes. | [Phase 4](docs/progress/phase-4.md) |
| 5 · Recognition | AIS classification, anomalies and the optional ONNX adapter. Pytest and Ruff passed with 59 tests. | [Phase 5](docs/progress/phase-5.md) |
| 6 · TTW and voyages | THETIS-MRV, vessel TTW estimates, voyages and the Carbon-Agents endpoints. Pytest and Ruff passed with 82 tests. Typecheck and build passed. | [Phase 6](docs/progress/phase-6.md) |

The two integration runs passed with 75 and 101 tests respectively. The later run built 975 frontend modules and verified TTW contract v1.1 and commercial AIS provenance. [Wave 2](docs/progress/wave-2-integration.md) · [Wave 3](docs/progress/wave-3-integration.md)

## Phase 7 · Feed and operational hardening

- `backend/app/ingestion/{barentswatch,openwaters,presets}.py`, `backend/app/config.py` and `backend/app/main.py` cover OAuth, stream and snapshot ingestion, health, and boxed Open Waters subscriptions. The 60-box preset spends 240 square degrees. Jebel Ali and Buenos Aires take precedence over Hormuz and Montevideo. The Gibraltar box includes Tangier Med and the Port Said box includes the southern Suez Canal. Jeddah, Cartagena and Callao have separate boxes.
- `frontend/src/hooks/useLiveVessels.ts`, `frontend/src/App.tsx` and `frontend/src/styles.css` provide R2 snapshot mode, Retry Live and the BarentsWatch attribution.
- `Makefile`, `scripts/smoke_live.py` and `backend/app/db/lake_flusher.py` provide local development, reference imports, replay and flush commands, Pages build/upload command, and sanitized provider checks.
- `backend/tests/{conftest,test_lake_flusher,test_wave4_feeds}.py` cover configuration, native AIS mapping, token refresh, 401 handling, subscriptions, provider provenance, and mock smoke checks.
- `.env.example`, `.gitignore`, `AGENTS.md` and `README.md` document runtime inputs, secret handling, setup, and Cloudflare. The Phase 1 source report moved from this file to `docs/progress/phase-1.md`. Carbon-Agents contract v1.1 is byte-identical.

### Verification

Verification used an isolated copy of the source with no dotenv files, an allowlisted environment, and temporary DuckDB and lake paths. The final pytest run used a separate temporary filesystem after the host's temporary-directory quota interrupted an earlier run.

| Check | Exit | Result |
| --- | ---: | --- |
| `make test` | 0 | All four commands exited 0. Pytest passed 115 tests in 19.33 s, with one Starlette TestClient deprecation warning. Ruff and TypeScript passed. Vite transformed 975 modules in 3.92 s and reported its existing 500 kB chunk-size warning. |
| `make flush-lake` | 0 | A fresh database exported six files. After fixture import and replay, the lake contained seven files including the hourly AIS partition, and the snapshot decoded as a live-format frame. |
| `make seed-ports`, `make import-mrv`, `make replay` | 0 each | Temporary fixtures yielded nine ports, one verified MRV row and three AIS fixes. Paths containing spaces worked for all three commands. |
| `make dev` and Chromium | 0 for browser probe | Both HTTP services responded on overridden ports. Mock API and WebSocket failures separately triggered the R2 snapshot, a sentinel point was discarded, and Retry Live restored the local WebSocket in both cases. The process-group interrupt produced the expected SIGINT exit and both listeners closed. |

The smoke checks used dummy credentials and mocked transports only. Authenticated BarentsWatch and Open Waters delivery, remote R2 writes and deletes, and Cloudflare Access/Pages setup still need configured services to verify. No remote deployment ran. The README documents Open Waters tier restrictions, BarentsWatch attribution and coverage limits, and the optional credentials.

## Frontend redesign · Full-bleed maritime HUD

- `frontend/src/utils/basemaps.ts` adds the Navy (OpenFreeMap Fiord with maritime overrides), Chart (Positron + GEBCO + OpenSeaMap) and Satellite (EOX Sentinel-2 cloudless) basemaps, persisted as `osw_basemap`. Seamarks and the graticule are re-attached on every `style.load`; the deck.gl overlay and selected track live outside the style and survive switches.
- `MaritimeMap.tsx` renders dots below zoom 6 and hull/ring icons from zoom 6, plus 10-minute course vectors from zoom 8, a pulsing selection ring and a glass hover tooltip. `shipColors.ts` holds the new palette.
- `App.tsx`, `SearchBar.tsx`, `LayerControls.tsx`, `VesselDrawer.tsx`, `ReplayBar.tsx` and `styles.css` form the floating glass HUD. Track Stats moved into the Specs tab. The `VITE_CARTO_API_KEY` option is gone.
- Verification: `make test` exited 0 (117 pytest tests, Ruff clean, typecheck, Vite build of 976 modules, 4 Pages worker tests, `dist/_worker.js` emitted). A headless Chromium run with mocked API, WebSocket and R2 snapshot saw zero console errors, cycled navy, chart, satellite and navy, opened the hover tooltip and drawer, and confirmed the Snapshot Mode fallback.
- Limitation: EOX Sentinel-2 cloudless tiles are CC BY-NC-SA 4.0 (non-commercial), unlike the commercial-safe data elsewhere. The live frame carries no destination, so the tooltip shows it only when the field is present.

## UX pass: mobile layout, accessibility, colour-vision modes

- Frontend only. New: `components/BottomSheet.tsx`, `components/ClassGlyph.tsx`, `hooks/useColourMode.tsx`, `hooks/useMediaQuery.ts`, `utils/colourMode.ts`, `tests/colour-mode.test.mjs`, `public/robots.txt`, `docs/progress/ux-review.md` (audit, screenshots, Lighthouse before/after; removed 2026-12-23 once the findings were fixed and the screenshots no longer showed the current interface). Reworked: `App.tsx`, `LayerControls.tsx`, `VesselDrawer.tsx`, `SearchBar.tsx`, `ReplayBar.tsx`, `MaritimeMap.tsx`, `styles.css`, `index.html`, `vite.config.ts`, `main.tsx`, `utils/shipColors.ts`.
- Phones get a bottom toolbar and bottom sheets; four colour modes (Off, Red-green safe, Blue-yellow safe, High contrast) persist in `osw_colour_mode` and swap the palette at the data layer, with one hull glyph and colour per vessel category.
- Limitation: Performance score is unchanged (software WebGL in headless Chromium makes it TBT-bound); the `/api/replay` 403 console message remains when replay is unconfigured. No new `.env` keys.


## Tablet layout, About/Impressum/Datenschutz, port-call table, logo directions

- Frontend and docs only; no backend, worker or contract change. Screenshots: `docs/progress/tablet-layout/` (removed 2026-12-23 with the branch report). Logo proposals: `docs/brand/` (not applied; the favicon is unchanged; removed 2026-12-23 after direction C was chosen).
- Tablet fix: the vessel drawer and the layer dock share one right-hand rail (`App.tsx`), so they cannot overlap at any size. The dock folds to zoom plus a layers button while a drawer is open on touch screens and windows under 820 px tall (`dockIsCollapsed`), and the user can expand it. The legend is three columns on touch screens. The replay bar moves under the header below 1280 px. Hover tooltips are off on `(hover: none)` screens. Seamarks dim to 40 % while a vessel is selected and its track gets a dark casing.
- New static routes `/about`, `/impressum`, `/datenschutz` (`src/pages/`, `utils/routes.ts`): separate lazy chunks, no map libraries and no API or WebSocket calls, served by the `_redirects` SPA fallback and excluded from `_routes.json`, so the worker is not invoked. Links sit on the wordmark, the footer pill, the mobile Layers sheet and every page. Operator details are placeholders in `src/pages/operator.tsx`; a banner shows until they are filled.
- Drawer: Port Calls is a compact scrolling table (port and country, arrived, departed or "In port", duration, newest first). A vessel whose last report is over 3 h old shows "Last seen N h ago" instead of Underway or Berthed (`utils/lastSeen.ts`); replay is exempt.
- Limitations: the live WebSocket frame carries no report timestamp, so stale vessels cannot yet be faded on the map (needs a `ts` field from the backend). Impressum and privacy text are a template to be reviewed by the owner, not legal advice. EOX Satellite tiles are CC BY-NC-SA 4.0 (non-commercial).
- No new `.env` keys. New tests: `frontend/tests/pages.test.mjs`, `frontend/tests/vessel-panel.test.mjs`.

## Rebrand to Nautigraph

- Visible brand is now Nautigraph with logo direction C (files in `docs/brand/nautigraph/`, removed 2026-12-23; web assets in `frontend/public`: `favicon.svg`, `favicon-32.png`, `apple-touch-icon.png`, `icon-*.png`, `logo-mark.svg`, `site.webmanifest`).
- Changed: header wordmark, `<title>`, meta description, About/Impressum/Datenschutz, tooltips, README (plus a data sources section).
- Deliberately unchanged internal names: repo, domain, Pages project, systemd services, tunnel, Python package, env vars, `osw_*` localStorage keys, R2 bucket, API paths, backend User-Agent strings and FastAPI title.


## Port-call backfill from BarentsWatch Historic AIS and DMA daily files (2026-12-01 onward)

- Port calls only. No raw historical positions reach Bronze or any production table. Positions were staged in gitignored `data/backfill/` and a per-day scratch DuckDB (deleted after each day); DMA zips were streamed out of the zip in 1M-line chunks and deleted after each day.
- Files: `backend/app/ingestion/bw_history.py` (BarentsWatch fetch: `mmsiinarea` circles of 1.25 x geofence radius around the 641 NO/SJ ports, then `tracks/{mmsi}`), `historical_backfill.py` (exclusions, dedupe rule, live `PortCallDetector`, midnight carry-over, per-(source, day) progress, DMA/BW day loaders), `backfill_commit.py` (offline merge and the one-transaction write), `db/writer.py` (`write_backfilled_calls`), `db/migrations.sql` (side tables `port_call_provenance` and `port_call_backfill_days`), `source_licenses.py` (`barentswatch_historic`, `dma_ais`), `tests/test_historical_backfill.py`, `tests/test_schema.py` (expects the two side tables). About page and README carry the DMA line verbatim and the Kystverket/BarentsWatch NLOD 2.0 credit.
- `port_calls` keeps `detection_source = LOCAL_GEOFENCE`; `port_call_provenance(call_id, source, source_file, source_licence, backfilled_at, backfill_run_id)` marks the 17,554 backfilled calls (13,271 `barentswatch_historic`, 4,283 `dma_ais`). Run id `backfill-20261214`.
- Rules applied: existing calls win (same MMSI and port, overlapping interval or arrival within 30 minutes), BarentsWatch before DMA; nothing at or after 2026-12-12 13:29:10 UTC (first live position); a stop open at that cut is dropped, since an open backfilled call would be read as "currently berthed" and would seed the live detector on restart; stops already in progress at the start of the data (arrival before 2026-12-01 00:30) are dropped because their arrival is unknown. Class B, leisure/sailing (types 36/37, DMA "Pleasure"/"Sailing"), military (35), non-vessel MMSIs (below 201M, 98x/99x/111/970-974) and vessels categorised Military or Pleasure in `vessels` are excluded.
- Limitations: BarentsWatch has no transponder class, so Class B is only excluded where DMA labels it; the open BarentsWatch service already omits leisure craft under 45 m and fishing under 15 m. DMA covers up to 2026-12-11 (12-12 not yet published); rerun `historical_backfill dma_ais` with a new day range, then `backfill_commit merge` and `commit`, to add later days. No voyages are assembled for backfilled calls (no positions are stored). DMA timestamps were treated as UTC.
- Verification: see the report in the task hand-off. `make test` exit 0; production write done with the service stopped for about 17 s after a backup (`data/hot_buffer.duckdb-bak-pre-backfill-20261214` plus `.wal`).
- No new `.env` keys.


## Privacy clean-up: ingestion filter, MMSI blocklist, 30-day Bronze retention, clean rebuild (2026-12-14)

- Owner decisions: hold no personal data. Class B transponders (AIS 18, 19, 24) and ship types 35, 36 and 37 are dropped everywhere; blocked MMSIs never appear; raw Bronze positions are kept 30 days.
- Code: `app/privacy.py` (one `PrivacyFilter`, reuses `historical_backfill.exclusion_reason`), applied inside `LiveStore.position` and `LiveStore.vessel`, so Digitraffic MQTT and REST, BarentsWatch, Open Waters, the replay store and the OpenSanctions enrichment all pass it before anything reaches the writer, WebSocket or API. Connectors only add the class flag (`class_b=`): Open Waters messages 18/19/24, BarentsWatch `messageType` 18/19. Digitraffic has no class flag, so a Digitraffic-only Class B boat with a commercial ship type cannot be recognised. A vessel with no ship type yet is held in memory (`LiveStore.held`, 50 000 max, never written) until static data confirms it. Replay files also drop Class B, 35/36/37 and DMA Pleasure/Sailing/Military rows in SQL. Drops per rule show in `/api/health` as `privacy_dropped`; no MMSI is logged.
- Blocklist: table `mmsi_blocklist` (migration 12, no existing column changed), `app/blocklist.py`, `make block-mmsi MMSI= REASON= [SOURCE=]`, `make purge-blocklist`, `deploy/systemd/openseawatch-purge.timer` (monthly). While the API runs the CLI queues a file in `BLOCKLIST_SPOOL_DIR` and the service applies it within 30 s; purge deletes rows in all tables (`purge_mmsis` in `db/writer.py`, the single writer path) and rewrites raw lake partitions that contain the MMSI. API routes and lake exports filter on the table. There is no HTTP endpoint.
- Retention: `LAKE_RETENTION_DAYS` (default 30); `LakeFlusher.prune` deletes older `ais/dt=` objects through `db/r2.py` (signed S3 list and delete; DuckDB cannot delete) and their watermarks. Hot buffer pruning is unchanged and still waits for a successful hourly flush (AGENTS rule 8 untouched; privacy purges are the one intended exception, they delete by MMSI, not by age). Optional R2 lifecycle rule: see README.
- Fixes: Pages worker returns `new Response(null, { status: 101, webSocket })` (no upstream Set-Cookie), uvicorn `access_log=False`, CORS regex narrowed to `openseawatch.pages.dev` previews and `openseawatch.leosforge.xyz` (the `.env` value overrides the default, so the systemd unit also sets `CORS_ORIGIN_REGEX`), `.wrangler/` and `openseawatch_log.txt` ignored, `osw_*` localStorage keys written only when the user changes a setting.
- Rebuild: fresh DuckDB from migrations, ports from WPI + 3 UN/LOCODE parts, THETIS-MRV 2025, port calls and voyages filtered from the production copy plus `merged.parquet`; raw `ais_positions` not copied. Old DB moved aside, then deleted after verification. R2: all `ais/` partitions deleted, `reference/*`, `events/*` and `live/latest_snapshot.json` rewritten from the fresh DB.
- Limitations: Class B in the old data was recognised by Open Waters position reports without a navigation status; vessels with no ship type were dropped (they return when static data arrives). The drift pipeline is still not wired in. No new required `.env` keys (optional `LAKE_RETENTION_DAYS`, `BLOCKLIST_SPOOL_DIR`).

## Legal pages and recognition flag (2026-12-14)
- Filled `frontend/src/pages/operator.tsx`; rewrote Impressum (no § 18 MStV block, the site is informational) and Datenschutzerklärung (DE binding, EN below); removed the template banner.
- Product name lives in `frontend/src/brand.ts` (`PRODUCT_NAME`); `index.html` takes it through a Vite plugin.
- `VITE_RECOGNITION_OFFERED` (default false, always on in dev) hides the Recognize button and modal in production builds.
- Tests in `frontend/tests/pages.test.mjs`: operator fields, no placeholders, flag, no carbon-agents text. `make test` exit 0.
- The record of processing activities is kept outside git in `legal-private/`.

## Rename to Sealanelog (2026-12-15)

- Product name is now Sealanelog (`frontend/src/brand.ts`, web manifest, README, `backend/app/privacy.py` docstring). Logo set in `docs/brand/sealanelog/` (built by `docs/brand/build_sealanelog.py`, `render_sealanelog.mjs`; `comparison.png` there), web icons in `frontend/public` replaced. `docs/brand/nautigraph/` and the earlier options were kept until 2026-12-23, when they were removed as stale.
- New host `sealanelog.leosforge.xyz`: CORS regex default, `.env.example` and the user unit allow both it and `openseawatch.leosforge.xyz` (transition). `frontend/.env.production` now uses same-origin API/WebSocket and `VITE_R2_PUBLIC_URL=https://sealanelog.leosforge.xyz`. `_worker.js` and `_routes.json` hold no host name.
- Unchanged internal names: systemd units, Python package, env vars, R2 bucket, Pages project `openseawatch`, `osw_*` keys. GitHub repo renamed to `Leosforge-ai/sealanelog`.
- If `CORS_ORIGIN_REGEX` is set in `.env`, it must also include `sealanelog\.leosforge\.xyz`.

## Rename switch, repo preparation and disclosures (2026-12-15)

- Phase B switched: Pages project `sealanelog`, API host `sealanelog-api.leosforge.xyz` (tunnel `openseawatch-api`), R2 bucket `sealanelog-data` (copy verified, 50 objects, 104,827,603 bytes; API restart took about 9 s). The phase B runbook was removed on 2026-12-23 after the switch. By then the old Pages project `openseawatch` was deleted and `openseawatch.leosforge.xyz` no longer resolved, so the `openseawatch` alternatives left the CORS regex (`backend/app/config.py`, the unit, `.env.example`); the installed unit keeps the old regex until it is reinstalled. Owner clean-up still open: the old Access entries, and the bucket `openseawatch-data` (no longer written to) with its entry in the R2 token if it still exists. Tell the Carbon-Agents owner the lake base is now `r2://sealanelog-data`.
- Fix: the root `.env.production` still held the old hostnames (Vite `envDir` is the repo root), so the live websocket pointed at a dead host; now `sealanelog.leosforge.xyz`.
- Legend and filters no longer list Pleasure or Military (never ingested); About page gained "Coverage and what is left out" (live positions stored since 13 December 2026, port calls since 1 December 2026, 30-day raw retention, exclusions) and an "AISHub planned, not connected" note.
- AISHub terms read: no access without contributing a receiver feed; raw positions must not be passed on. No connector exists. See `docs/DATA_SOURCES.md`.
- Repo preparation: `.github/workflows/ci.yml` (backend pytest and ruff, frontend typecheck, build and node tests), `.github/workflows/gitleaks.yml` (pinned gitleaks 8.21.2 CLI with checksum, full history, weekly), `.gemini/` ignored. Local gitleaks scan of all 47 commits: no leaks. Tracked files hold no `.env`, keys or data files.
- Limitations: the workflows have not run on GitHub yet; the repository must be opened on GitHub and pushed by the owner. No new `.env` keys.

## English and German interface (2026-12-15)

- Language switch (EN / DE) in the footer legal links, the mobile Layers sheet and every page header; the choice is saved in `sln_lang` (listed in the privacy notice, which now says three settings) and otherwise follows the browser language.
- `frontend/src/i18n/`: `index.tsx` (provider, `useT`, `translate`, `LanguageSwitch`), `de.ts` (German wording keyed by the English text).
- About, Impressum and Datenschutz have a full English and a full German version; the Impressum and Datenschutz stay German-binding. Map UI, vessel drawer, search, legend, layer settings and the contact form use `t()`.
- Tests: every `t('…')` text needs a German entry, no stale entries, placeholders survive, both languages render with the switch and the Docs link. Not translated: the dev-only recognition dialog.
- Brazilian Portuguese deferred by the owner; a German legal text is a translation of the same facts, not legal advice.

## Repository polish for going public (2026-12-15)

- Licence changed to PolyForm Noncommercial 1.0.0 (required notice kept); README gained the portfolio sections, architecture, entity relationship, Bronze/Silver/Gold and AI-workflow diagrams (`docs/diagrams/`, Mermaid sources plus SVG and PNG).
- Added `CONTRIBUTING.md`, `SECURITY.md`, issue forms (data problem, bug, idea; blank issues off, removal requests go to email), a pull request template and `/.well-known/security.txt` (expires 2027-12-01; a test fails 30 days before expiry).
- Removed the weekly gitleaks schedule (scheduled workflows on public repos are switched off after 60 days of inactivity); push and pull request triggers remain.
- Public `/api/health` through the worker now returns only `status` and `live_vessel_count`; the full report stays on the API itself.
- Finding: production has no Silver or Gold tables yet; the retention and removal-purge code do not cover them, so extend both and the privacy notice before the cleaning pipeline is run in production.

## Silver 90 days and the Gold star (2026-12-15)

- Owner decisions: Bronze 30 days, Silver 90 days, Gold no fixed end (to be reviewed). Gold is a logical star of views, not copied tables.
- Code: `app/db/gold.py` (views `dim_vessel`, `dim_port`, `dim_source`, `fact_port_call`, `fact_stay`, `fact_voyage`; the optional periodic job), `prune_silver` and the extended `purge_mmsis` in `app/db/writer.py`, settings `SILVER_GOLD_ENABLED` (default false), `SILVER_RETENTION_DAYS` (90), `SILVER_GOLD_INTERVAL_MIN` (360). No existing table or column changed.
- The removal purge now also deletes from Silver and Gold when those tables exist; `dim_vessel` omits `owner_name` (no code fills it anyway); `dim_source` carries `commercial_safe`.
- Tests: `backend/tests/test_gold.py` (purge with and without Silver/Gold tables, 90-day prune that keeps Gold, view content without owner names, empty-buffer and normal job runs). `make test` exit 0, 256 backend tests.
- Not enabled in production: the privacy notice and About page do not describe Silver and Gold yet; `docs/SILVER_GOLD_RUNBOOK.md` had the checklist and the notice text (both removed 2026-12-23; enabled on 2026-12-16, the notice is in the Datenschutz page). Known gap: Gold lives only in the local DuckDB file until a lake export is added.

## Gold history, snapshots, prune guard and removal register (2026-12-15, branch `feature/gold-history-snapshots`)

- Built: `vessel_history` and the versioned `dim_vessel` view; fact tables (closed events, no MMSI/IMO, hashed ids); weekly dated Parquet snapshots with the `gold_snapshot` manifest; Silver prune guard (nothing deleted without a recorded snapshot); `removal_requests` register with tombstone and delete modes, snapshot rewriting and the `app.blocklist add --mode ...` flags (also through the spool); requester-data retention function (3 years, not scheduled). Setting `GOLD_SNAPSHOT_INTERVAL_DAYS` (7). No existing table or column changed; all new objects are created by `ensure_gold_schema`.
- Verified: `backend/tests/test_gold.py` (isolated in-memory and temporary databases and lake paths), ruff clean, `make test` exit 0.
- Not enabled: `SILVER_GOLD_ENABLED` stays false; privacy notice and About page unchanged. R2 snapshot writing is untested against a real bucket. See `docs/SILVER_GOLD_RUNBOOK.md` for the limits.

## Gold review decisions: uniform keys, stubs, scoped removals (2026-12-15)

- Owner decisions applied to PR #2: every dimension and fact has one kind of hashed surrogate key (`vessel_key`, `port_key`, `source_key`, `port_call_key`, `stay_key`, `voyage_key`); a tombstone keeps flag, type and size; no invented 1900 start (first seen, with `vessel_match` on every fact); stub versions instead of empty keys; weekly static-data backfill from Digitraffic's open vessels endpoint (no scraping); removal requests with MMSI and/or IMO and a period.
- Code: `app/db/gold.py`, `app/db/removal.py`, `app/blocklist.py`, `purge_mmsis(..., windows)` and `removal_windows` in `app/db/writer.py`, `LakeFlusher.purge_mmsis(..., windows)`, `app/ingestion/vessel_backfill.py`, new settings `ENRICH_BACKFILL_*`; new tables `removal_requests` (period and resolved MMSIs added), `enrichment_attempts`, `vessel_history` (hashed key, size columns, `is_stub`). No existing table or column changed. The tables of this branch were never deployed, so their first shape was replaced.
- Tests: `backend/tests/test_gold.py` (49 tests; temporary databases and lake folders, `.env` never read, the HTTP client mocked). `make test` exit 0, 297 backend tests.
- Not enabled: `SILVER_GOLD_ENABLED` stays false; the privacy notice, About page and Contact page are not changed by this branch. Decisions the owner must confirm are listed in the pull request.

## Diagrams and data model documents (2026-12-15)

- Diagrams are now drawn by `docs/diagrams/build_diagrams.py` (hand-set layouts, brand colours, light and dark SVG and PNG): architecture, Bronze/Silver/Gold, AI workflow, source tables, Gold star (full and key columns). The Mermaid sources and exports were removed.
- New `docs/DATA_MODEL.md` with the layer table, the twelve source tables and a column table for every Gold table; README uses the new images with dark-mode variants.
- Verification: images checked by eye at full size (no crossings through tables, legible text); `make test` exit 0.

## Faster Silver and Gold loading (2026-12-16)

- Finding: the first test of the Silver/Gold job on real data (13.7 million Bronze rows) was far slower than the algorithm needs. A profile of one hour of data (365,845 positions) showed 87% of the time in `_insert`: DuckDB converts a Python list passed as `unnest(?)` value by value (4.2 million import checks), about 0.4 ms per row of 16 columns.
- Fix: `app/db/bulk.py` writes rows to a CSV file and loads them with `read_csv` and explicit column types (vectorised). NULL is `\N`, so an empty string stays an empty string; floats keep their exact representation; timezone-aware datetimes are stored as naive UTC. `_insert` and the Silver update statements in `drift_pipeline.py` use it. Nothing else about the algorithm changed.
- Verification: the same hour on real data took 328 s with the old insert and 14 s with the new one (profiled), and the output is identical: 163,416 Silver rows, 8,937 Gold stays, the checkpoint and the carried state compare equal table by table. `backend/tests/test_bulk.py` also proves exact round trips (NULL versus empty string, quotes, newlines, unicode, NaN and infinity, microseconds, time zones), equality with the old implementation on 1,500 rows, and identical pipeline output with both implementations on a synthetic fleet.
- Not changed: the live writer (`app/db/writer.py`) still binds lists of structs; at about 50 positions per second its cost is small, but it is worth measuring before the feeds grow.

## Erase-only removals, anonymous aggregates, static data from historic files (2026-12-16, branch `feature/erase-only-removals`)

- Owner decisions after the external review: removals erase (no tombstones, `redaction_id` dropped, approved under the schema freeze); anonymous weekly aggregates with small cells suppressed replace unlinked rows; the weekly API backfill is deleted and static data is harvested from the historic DMA and BarentsWatch files.
- Code: new `app/db/suppression.py` (one source of suppression windows, half-open `[since, until)`, point rule for positions, overlap rule for events), used by the purge, `publish_events`, `ensure_stub_vessels`, `record_vessel_changes`, snapshot builds and rewrites; `app/db/removal.py` rewritten (erase only, `removal_actions` per step and file, `redaction_run` only on full success, `complete_pending_removals`, `release_expired_blocks`); `app/blocklist.py` (`--mode` removed, `retry` command, maintenance in the sync loop); `app/db/gold.py` (`agg_port_activity`, `agg_weeks`, `AGG_MIN_VESSELS` 5, `AGG_GRACE_DAYS` 14, snapshot includes the aggregate, rewrite with per-file outcomes and `dim_vessel` last, migration drops `redaction_id` and `enrichment_attempts`, one row per identity in `record_vessel_changes`); new `app/ingestion/static_harvest.py`, static counts in `historical_backfill.py` and `backfill_commit.py`; deleted `app/ingestion/vessel_backfill.py` and the `ENRICH_BACKFILL_*` settings. Notice DE/EN, README, runbook, DATA_MODEL and diagrams updated.
- Tests: `backend/tests/test_gold.py` (erase, boundaries, late events, reruns, missing snapshot file, IMO coverage, aggregates) and new `backend/tests/test_static_harvest.py`; 317 backend tests, ruff clean, 58 frontend tests, `make test` exit 0.
- Real-data check on a scratch copy of the 2026-12-16 backup (local lake, R2 blank): the job took 162 s (5,535,059 Silver rows, 30,742 versions, 33,801 port-call, 40,844 stay and 11,131 voyage facts, one snapshot). A bounded removal (one vessel, 54 stays) erased the 26 overlapping stays in the database and the snapshot; the stay starting exactly at `until` stayed and the vessel version stayed. A whole-vessel removal by IMO erased 226 port-call, 29 stay and 42 voyage facts, the version, the `vessels` row and 1,632 Bronze positions, in the database and in all four snapshot files. Both requests were complete; a rerun of the Gold steps brought nothing back. Aggregates (run as of 2027-01-04, since no week had passed its grace period yet): 3 weeks, 915 published cells, 6,368 suppressed cells, 14,229 of 33,575 port calls in published cells. Scratch copies deleted.
- Not enabled: `SILVER_GOLD_ENABLED` stays false; the static-harvest CLI has not been run against production.

## Map clarity, port ordering and the job summary in the log (2026-12-16)

- Map: no more red ring around sanctioned vessels (the badge in the vessel panel stays); Navy and Chart show English place names only (one line instead of English plus local name); Navy land is clearly lighter than water (land #2a3a4f, water #061629).
- Ports: `/api/ports` used to return the first 500 ports in view sorted by name, so in a wide view most ports were missing (alphabetical cut-off). It now returns ports with port calls in the last 30 days first, then larger WPI harbours, then the rest. Test in `test_api.py`.
- About page (English and German): what the Sanctioned badge means and why ports seem missing; README and DATA_SOURCES no longer mention the red outline.
- The Silver/Gold job's one-line summary per run is now written to the log (logger `app.db.gold` at INFO; everything else stays at WARNING).
- Not verifiable headless: the map rendering (no WebGL in the test browser); checked by the owner in a real browser.

## DuckDB 2.0.1 and polars bulk loading (2026-12-16)

- Measured on a copy of the 2026-12-16 backup (13.66 million raw positions), full Silver/Gold run with a fixed end time and a local lake:

  | Stack | Pipeline (s) | 60,000-row load (s) |
  | --- | --- | --- |
  | DuckDB 1.5.6 + CSV loader (before) | 148.1 / 148.8 | 0.36 |
  | DuckDB 1.5.6 + polars loader | 101.1 | 0.10 |
  | DuckDB 2.0.1 + CSV loader | 120.1 (median of 3) | 0.35 |
  | DuckDB 2.0.1 + typed unnest(?) | 90.1 (median of 3) | 0.27 |
  | DuckDB 2.0.1 + polars loader (chosen) | 71.3 (median of 4) | 0.10 |

  The old `unnest(?)` list binding took 29.4 s for 60,000 rows on 1.5.6 and 0.20 s on 2.0.1.
- Output equality: Silver, Gold stays, checkpoints, carried state, vessel history, the three facts, the three dimensions and the aggregates are identical, row for row, between the old stack and every new one (wall-clock columns excluded; facts compared through the vessel identity).
- Changes: `duckdb>=2.0.1,<2.1`, `polars>=2.2,<3` (no pyarrow: DuckDB reads the frame through the Arrow C stream capsule; polars adds about 175 MB installed). `app/db/bulk.py` builds a typed polars frame from the table's column types; the CSV path is gone, so the text `\N` can now be stored too. `lake_flusher._copy` writes the target file as a literal, because DuckDB 2.0 no longer binds `COPY ... TO ?` together with query parameters.
- Compatibility (checked): 2.0.1 opens the 1.5.6 hot buffer and keeps its storage version, so 1.5.6 can still open it after 2.0.1 wrote to it (rollback works). A file created by 2.0.1 cannot be opened by 1.5.6 ("version number 69"). spatial and httpfs install and load, `CREATE SECRET (TYPE r2 ...)` works, time zones load through the icu extension on first use.
- Tests: 317 backend tests pass, ruff clean, frontend typecheck, build and 58 tests pass.
- Concurrency (DuckDB 2.0): a connection that is busy now refuses another call instead of waiting. The app's pattern (writes under the writer lock, reads on their own cursors) is safe: a 20-second stress test with serialized writes and six reader threads made 18,540 reads with no error. A test that wrote with `db.execute` while the app ran failed intermittently (5 of 6 local runs); it now writes through `writer.serialized` (10 of 10 runs pass). One CI run also failed `test_berth_persists_archive_and_hot_legs_and_serves_exact_contract[openwaters_commercial]` once (a voyages file already exported); it did not recur in 16 local runs and 3 CI runs.

## Release 0.1.0, versioning rules and the berthed legend (2026-12-16)

- `docs/RELEASING.md` defines the public interface (API, Gold model and snapshot layout, the Carbon-Agents contract, data promises, configuration) and what raises MAJOR, MINOR or PATCH; before 1.0 breaking changes raise MINOR and are marked; data corrections are at least MINOR.
- `CHANGELOG.md` (Keep a Changelog) and `.github/workflows/release.yml`: a `v*.*.*` tag is checked against both version files and the changelog, then published as a GitHub Release with the changelog section and the merged pull requests. Deployment stays manual.
- The page footer shows the version (from `frontend/package.json` at build time) and links to the releases.
- Legend: a ring entry for berthed or anchored vessels (speed 0.5 knots or less, or reported berthed; shown as a ring when zoomed in), in English and German.
- Finding, not yet changed: in the current stays of 14,161 moored vessels (backup of 2026-12-16 13:18), 2,929 have 95% of their pings more than 30 m from the stay centre, 1,746 more than 100 m, 680 more than 300 m, and 263 have at least one ping more than 1 km away. The vessel panel track and the live dot use the raw Bronze positions, so this jitter is visible; Silver already collapses these stays.

## Release 0.2.0: quiet ships leave the map, stays end when the ship leaves (2026-12-16)

- Why: the vessel GELIOS showed "Last seen 3 d ago" while drawn sailing at 10 kn in the Baltic. The live store keeps every vessel ever seen and the stream sent them all. On the 16 December copy, 9,013 of 30,617 vessels had not reported for over 24 h (7,524 last seen moving; 7,017 of those from Open Waters, which only covers the requested port approaches). 86 of 197 sanctioned vessels were among them. A ship that leaves receiver coverage and one that switches AIS off look the same in the data.
- Live map: `/ws/live` leaves out vessels unheard for over 24 h, or 7 days when the last report said at anchor, moored, berthed or 0.5 kn or less (`HIDE_*` in `app/api/ws_live.py`), and sends `ts` and `nav_status`. The map fades vessels unheard for over 3 h, drops their course vectors and shows the age in the hover card (`frontend/src/utils/lastSeen.ts`, `MaritimeMap.tsx`). Replay is exempt.
- Status labels: At anchor / Berthed / Stopped / Underway from the navigational status (believed below 2 kn), the port detection, then speed (`motion` in `lastSeen.ts`). Legend and About page (EN, DE) updated.
- Stay rules version 2 (`app/engines/drift.py`, `STAY_RULES = 2`): see [docs/progress/drift-cleaning.md](docs/progress/drift-cleaning.md) for the rules and the before/after table. IKARIA ANGEL's anchoring is one stay instead of six.
- One-off correction: `apply_stay_rules` (`app/db/gold.py`) runs at the start of the Silver/Gold job, rebuilds Silver, the stays and `fact_stay` from the first Silver window and records the run in `silver_rules`. Dry run on the 16 December copy: 70 s, 1.1 GB peak memory, 14.1 million Bronze rows, stays 54,571 to 52,854, `fact_stay` 42,817 to 40,893. The lake read for hours that left the hot buffer is the same `read_parquet` the vessel track already uses against R2; it could not be run outside the API (no credentials there), so the first real R2 read is in production.
- Tests: 336 backend tests pass (new: status holding and classification, moving inside the area, held pings over a window edge, old state format, unheard vessels leaving the stream, the rebuild, a missing lake hour), ruff clean; frontend typecheck, build and 59 tests pass.

## Release 0.3.0: anchored and berthed ships drawn at the centre of their stay (2026-12-16)

- The live store runs the stay rules per vessel (`LiveStore.stays`, `_feed_stay`, `stay`, `cleaned_track`); `/ws/live` and `/api/vessels` add `stay_type`, `stay_latitude`, `stay_longitude`; the vessel detail adds `cleaned_track`. The map draws vessels in a stay at the centre; the panel distance uses the cleaned track. Details and limits in [docs/progress/drift-cleaning.md](docs/progress/drift-cleaning.md).
- Measured on the 16 December copy: hydration 24 s to 35 s, peak memory +40 MB; IKARIA ANGEL's 24 h at anchor 21.6 km of raw track to 1.2 km cleaned (448 to 19 points).
- Tests: 339 backend tests pass (new: cleaned track with a jump and a departure, an open stay and `current_stay`, a vessel at anchor streamed at its centre), ruff clean; frontend typecheck, build and 59 tests pass.

## Release 0.4.0: legs between port calls with their TTW CO₂ (2026-12-16)

- Owner decisions: TTW only (the WTT column was a typo); keep both the leg CO₂ (for future tracking and reporting of a ship or fleet) and the intensity (for comparison); show round trips; merge ports under the more important one while keeping the original movement.
- Measurement that set the rule: grouping ports by overlapping areas mislabelled 738 real trips over 10 nm and left 412 short hops; sailed distance alone did not separate flips from trips (positions showed a shift in 56 of 58 legs under 0.5 nm but in only 82 of 2,699 legs of 5 nm or more, inside large areas such as Antwerp). So a leg is a shift when no position between its port calls lies outside both port areas (`app/db/legs.py`, `voyage_port_areas`); legs without positions use areas overlap and under 0.5 nm (36 of 36 shifts by positions in that band).
- Declared ETAs from the three feeds read the same: Digitraffic's packed AIS field and the JSON of Open Waters and BarentsWatch become "MM-DD HH:MM", and "not available" (month 0, day 0, hour 24, minute 60) becomes empty; 1.37 million stored Open Waters reports carry month 0.
- Checked in a browser against the database copy (desktop and phone): the Legs tab, the table dialog and the CSV.
- Tests: 351 backend tests pass (new: shifts by positions and by fallback, round trips, under way, lake hours, ETA formats), ruff clean; frontend typecheck, build and 62 tests pass.

## Track window in the vessel panel (unreleased, 2026-12-19)

- Owner decision: 24h (default), 7d, 30d or Custom (start and end within the last 30 days); keep the 24 h default on the in-memory path and `TRACK_WINDOW` at 24 h (raising it once reached 14 GB RSS).
- `GET /api/vessels/{mmsi}/history` (`backend/app/engines/track_window.py`, `LakeFlusher.history`): hot buffer + lake partitions overlapping the window, thinned to 30 s like the live store, cleaned with `clean_track`, distance on the full cleaned track, path simplified (Visvalingam-Whyatt, 15 m, at most 2,000 points). Douglas-Peucker was dropped: 13 s per pass on a 30-day zigzag; the heap version takes under 1 s.
- Measured for OSCAR WILDE (209479000) on its real positions in a temporary database with a local lake: 24h 6.7 KB / 21 ms (in-memory `/api/vessels/{mmsi}` 57 KB / 10–20 ms); 7d and 30d 29.7 KB / 48 ms, 1,654 positions, 536 drawn points, 1,329.9 km (history starts 14 December, so 7d equals 30d). The production lake read for the same 30 days via `/track` takes 0.55 s. Through the history endpoint, 24h gave the same 374 positions and 270.113 km as the in-memory cleaned track. A synthetic 30-day ferry at one fix per 10 s (260,568 rows) takes 0.43 s and draws 155 points.
- The public proxy needed no change: `/api/vessels/<mmsi>/history` already matches its `/api/vessels/...` rule; `/api/voyages/context` and `/api/replay` stay blocked.
- Tests: 371 backend tests pass (new: presets, custom ranges, 30-day cap and clock skew, thinning, simplification of corners and a zigzag month, cleaning of a swing and a jump, the endpoint over hot buffer and lake, blocklist), ruff clean; frontend typecheck, build and 66 tests pass (new: window queries, custom range checks, the drawer per window, proxy paths).

## Silver 90-day cap (2026-12-22, branch `lharaujo/silver-90-day-retention`, not deployed)

- Owner decision: the code matches the privacy notice. Silver positions older than 90 days are deleted even when no Gold snapshot covers them; this replaces the prune guard (no snapshot, no deletion).
- Why the guard existed: Silver is read by nothing downstream (stays come from the pipeline's carried state, Gold facts are their own tables), so deleting it loses no row in the database. What it protected was the durable copy: the weekly snapshot in the lake is the only off-box copy of Gold, and once Silver and Bronze (30 days) are gone, closed stays, port calls and voyages from that time can no longer be rebuilt if the DuckDB file is lost before a snapshot.
- Change: `prune_silver` always deletes rows older than the retention (at most 90 days, minus one job interval so no row outlives 90 days between runs) and logs an aggregate warning (count, first and last timestamp, no vessel) for rows no snapshot covers. The job writes a snapshot early when such rows exist (`snapshot_wanted`, `silver_needs_snapshot`), prunes even after a failed run, and a prune-only job runs when `SILVER_GOLD_ENABLED` is off. `SILVER_RETENTION_DAYS` above 90 is rejected. Bronze, Gold, snapshots and the blocklist purge are unchanged.
- First production run: nothing can be older than 90 days yet. Live positions start 2026-12-13 and the job was enabled 2026-12-16; historical backfills (from 2026-12-01) derive port calls and write no Silver. The earliest possible deletion is 2027-02-28 18:00 UTC (a 2026-12-01 row), the expected first one around 2027-03-13. Production was not queried (an open DuckDB writer cannot be read without stopping it).
- Tests: 360 backend tests pass (new: cap with and without a snapshot, an old snapshot, newer rows kept, Bronze and Gold untouched, blocklist purge after the cap, idempotence, the interval margin, the settings limit, early snapshot, prune after a failed run, the prune-only job), ruff clean; frontend typecheck, build and node tests pass (`VITE_ALLOW_PLACEHOLDER_OPERATOR=1` in the fresh worktree).

## Open Waters wider coverage (2026-12-22, branch `lharaujo/openwaters-wide`, not deployed)

- Owner decisions: spend close to the 400 square degrees, port calls first (port, outer anchorage, close approach), Spain and the Canary Islands, Salvador/Aratu, no overlap with other live feeds; production keeps `global_ports_non_nordic` and `OPENWATERS_TIER=personal`.
- `app/ingestion/presets.py`: `GLOBAL_PORTS_WIDE`, 140 boxes, 399.3825 square degrees. Each box is a port or cluster widened by 0.5 degree, overlaps split halfway. Ports were kept only where the Open Waters 7-day coverage map (H3 tiles, 15-21 December) shows receivers. Dropped as dead: China north of Hong Kong, Port Klang, Penang, Suez, Jeddah, Bab el-Mandeb, Salalah, Karachi, Chittagong, Chennai, Callao, Manzanillo, Lagos, Mombasa. In the last 24 h of a hot buffer copy, no Digitraffic (57.25 N and above, 17-32.5 E) or BarentsWatch (56.25 N and above, east of 1.5 E) position lies inside any box.
- `app/ingestion/openwaters.py`: waits up to 10 s for the welcome frame before subscribing, logs role, feeder and limits (`app.ingestion.openwaters` at INFO), checks the box area against the welcome's `area` (absent means unlimited; 400 fallback on personal without a welcome) and stops the feed with an error if the boxes exceed it; `RateWatch` warns once a minute when seconds reach the welcome's `rate` (50 fallback on personal).
- Tests: 406 backend tests pass (new: wide preset geometry, area, coverage and feed overlap, area claim, welcome logging without the subject, thinning warning, subscribe after welcome and fallback, stop on an over-claim), ruff clean; frontend typecheck, build and node tests pass (`VITE_ALLOW_PLACEHOLDER_OPERATOR=1` in the fresh worktree).
- Step c (owner decision 2026-12-22: two connections, go live): `OPENWATERS_STREAMS=2` splits `global_ports_wide` by `GLOBAL_PORTS_WIDE_WEIGHTS` (half side-run events per box, assigned by each vessel's first fix; half the last 24 h of Open Waters positions; per mille). The split gives 69 and 71 boxes, weight 522 each, side-run events 97,700 vs 81,504, 24 h positions 1,138,089 vs 1,385,279, and areas 186.2 and 213.2 sq deg (399.38 together). Stream 1 reads the welcome first and decides the plan. The conns claim caps the stream count (fallback 2 on personal). The area claim covers all streams together. A shared 50,000-key dedupe applies with more than one stream. `/api/health` gains `openwaters_streams`. Tests: per-stream split, area across streams, conns cap, dedupe, two streams end to end, one stream when the welcome allows one, health.

## Stale clean-up (2026-12-23, branch `lharaujo/stale-cleanup`, not merged)

- Owner instruction: remove every stale document, backup and piece of code. Removed 178 files (145 images, about 8.2 MB): the finished phase B rename runbook, the OpenSeaWatch logo proposals and the Nautigraph set (`build_brand.py` keeps only the helpers `build_sealanelog.py` uses), the UX and tablet branch reports with their screenshots, an unreferenced backfill screenshot.
- Code: the `OPENSEAWATCH_PUBLIC_ORIGIN` fallback (no deprecation warning in the journal since 2026-12-16), unused constants and helpers in `gold.py`, `suppression.py`, `historical_backfill.py`, `privacy.py` and the frontend i18n module, and the `openseawatch` hosts in the CORS regex (old Pages project deleted, old hosts no longer resolve).
- Text: README, `config.py`, `.env.example` and the Silver/Gold runbook no longer say the job is off in production.
- Kept: `CONTRACT_CARBON_AGENTS.md` (frozen; it still names OpenSeaWatch and `r2://openseawatch-data`), phase and wave reports in `docs/progress/`, CHANGELOG, past entries in this file, the installed systemd units.
- Verification: `make test` (with `VITE_ALLOW_PLACEHOLDER_OPERATOR=1`, as in CI) exited 0 before every commit: 422 backend tests, Ruff clean, typecheck and build, 66 frontend tests.

## Salvador in the port registry (2026-12-23, branch `lharaujo/brssa-registry-fix`)

- Owner decision: keep the Salvador Open Waters box and fix BRSSA. UN/LOCODE puts BRSSA on land in Rio Vermelho, 4.8 km from the berths, where none of the 42 ships Open Waters last saw moored would fall in its 2 km geofence. WPI 12770 "Port De Salvador" sits at the berths but was never merged with BRSSA: the names match below the 0.75 threshold. The same happened to WPI 12772 "Aratu", which duplicates BRARB; that one is listed, not fixed.
- `app/ingestion/port_corrections.py`: `CORRECTIONS` (point, geofence, absorbed duplicates, evidence), `apply_corrections` in `load_ports`, `correct_registry` at startup before the live store loads the ports. An absorbed row is deleted only while no port call, voyage, stay or vessel state refers to it. A second run changes nothing.
- Read-only survey of the 4,013 registry ports inside the 140 Open Waters boxes, using 112,330 Gold berth stays: 255 ports have 20 or more berth stays (5 or more ships) that lie inside no geofence, with the port as the nearest point within 10 km. 175 of them have their stays' median farther than the geofence radius. The largest are Baytown (Houston Ship Channel), Changi, Lillo/Zandvliet/Kallo/Doel (Antwerp), Europoort, Batu Ampar and Sekupang (Batam), Norsworthy, Kwai Chung, Port Fourchon and Cai Mep. These are candidates, not fixed.
- Tests: corrections on a seed and on a database, idempotence, a referenced duplicate kept, no overlap with Aratu or Madre de Deus, a reseed keeps the fix.

## Port zones from berth evidence (2026-12-23, branch `lharaujo/port-berth-zones`, not merged)

- Owner approval: build it and measure before merging. Not merged, sealanelog-api not restarted, production DuckDB and R2 untouched; all measurement on a copy of the hot buffer.
- `app/ingestion/port_berths.py`: evidence (Gold berth stays, AIS types 60-89, at least 1 h, at most 100 m swing, blocklist excluded), greedy 1.5 km disc clustering, anchorage check (anchorage stays outnumbering berth stays), attach to the nearest port within its radius + 6 km (max 15 km), move the point or add terminal zones, no overlap with other ports. Writes `app/ingestion/port_zones.json` and `docs/PORT_ZONES.md`; a rerun is identical, also after the moves were applied.
- `app/ingestion/port_corrections.py`: `pair_duplicates` (the seeder's name rule plus a 5 km name-words rule), `merge_registry_duplicates` and `active_ports`; inferred moves applied with the hand corrections on every seed and at startup; `terminal_zones` for detection (a moved port keeps its registry geofence as a zone).
- `app/engines/port_calls.py`: `PortZone`, zones in `PortIndex`, nearest containing area, an approach passes to the neighbour the ship stops in. Live store and historical backfill use the zones and leave retired duplicates out.
- `/api/ports` returns `inferred` per port; the port panel discloses it (EN, DE). Method in `docs/DATA_SOURCES.md`.
- Measurement (re-detection over Silver 2026-12-14 10:00 to 12-23 13:00, the only positions held locally): port calls 51,698 -> 64,882, 14,472 recovered, 77 lost (66 from three merges whose registry points are 1.3-2.1 km apart, 11 short calls in dense port clusters), voyages between different ports 17,395 -> 25,634. Full results outside the repo in `~/sealanelog-berthzones/RESULTS.md`.
- Known limitations: lock waiting areas (Volkerak, Krammer) look like berths; terminal zones are not used by the leg shift classification (`app/db/legs.py`); calls before 12-14 were not re-detected.

## Port zones polish and parent ports (2026-12-23, owner approval to merge and deploy)

- Locks: inland vessels (no IMO; AIS type 69/79/89 or a barge hull) are no berth evidence; a cluster where at least 60% of 8+ stays pass straight through (bearing in and out of the stay within 60°, from Silver) is a lock or waiting berth and is left out. Removed the Volkerak, Krammer, Kreekrak, Zandvliet/Berendrecht, Kallo and Boudewijn lock approaches and the Dutch barge berths; listed in `docs/PORT_ZONES.md`.
- Merges keep the point of the row with more port calls (stored in `port_zones.json` with the counts, so a reseed keeps it): 188 UN/LOCODE points, 29 WPI points. The losses at Vilanova i la Geltrú, Chioggia, Naantali and Skrova are gone.
- Parent ports: `app/ingestion/port_parents.py` (hand links and inferred links inside a large port's geofence), side tables `port_parents` and `port_call_parents` (purged with the call), API fields, vessel panel and port panel, legs between terminals of one port are shifts.
- Measurement on the copy (Silver 12-14 10:00 to 12-23 13:00): calls 51,698 -> 62,968, 12,437 recovered, 15 lost (3 Bruges, 12 short calls in dense port clusters), voyages between different ports 17,395 -> 23,597 at terminal level, 18,056 between different main ports, 9,215 arrivals gain an origin. Full results in `~/sealanelog-berthzones/RESULTS.md`.

## Public analysis and heat map, 24 December 2026

Local branch `lharaujo/analysis-page`, based on local main `4290ed6` and design `a4b4cf4`. No merge, remote publication, service change or production database write. The measurements below are from isolated checkpoint copies without the active WAL. They can differ from live health.

### 2a — activity and method 2

- `backend/app/engines/{emissions,voyages}.py`, `backend/app/db/{migrations.sql,writer.py,emission_method.py,analytics.py,gold.py}` and backend tests. The nine frozen tables and v1.1 contract retain their columns, units, enums and commercial flag. New side tables store call attribution, emission splits, audit history and aggregate windows. The Silver/Gold job rebuilds analysis every 360 minutes when enabled.
- Final checkpoint, 47,468 legs. Before **547,064.71 t** TTW CO₂, after **510,677.83 t**, down **6.65%**. The first rehearsal exposed a gross outlier from speed extrapolation. Version 2 limits the squared MRV speed multiplier to 2.25. For 38,847 legs the stored estimate is scaled by the ratio of versions 2 and 1 on the same Silver positions. The other 8,621 use class medians or overall medians, including when a track gives a ratio outside 0.25–4. These bounds are modelling choices. This is a retrospective adjustment, not a reconstruction of missing tracks. Original totals and basis remain in `voyage_emissions`. A run with pending legs but no reference ratios is left unfinished for retry.
- Cleared 30-day window on the checkpoint (partial since 1 December), 4,269 ships, 30,560 calls and 6,465 port-to-port legs. **Call-only** berth estimate 68,388 t (21,409–125,553 t). The page also includes time classified as berthed inside legs. Bands describe model sensitivity, excluding shore power. The seven-day 0.2° cleared grid published 2,829 cells and hid 2,714. Four-thread warm run 14.79 s including call emissions, class windows and grids. Initial daily Silver scan took 10.57 s.
- A period in the heat map uses complete UTC days. Ship-hours and class-based CO₂ use a 30-minute cap between moving fixes and count stays at their centroid. The model omits MRV calibration on the grid. Per-bin speed and coverage thresholds are conservative and can hide a cell with five ships seen on different days. The source coverage section is about feeds across vessel classes.

- Review fixes (same day): class rows are withheld when a total minus its published class rows would leave one to four ships (lanes, ports, terminals, summary, daily series, fleet, emissions and intensity); a 1° heat-map cell is withheld when its hidden 0.2° cells hold one to four ships; a re-assembled leg that was already stored no longer gets a method 2 row, so it is still rescaled; the Silver/Gold job does not rebuild the analysis until the method change has finished, and a failed rebuild no longer skips the Gold snapshot.

### 2b — reported berth plausibility check

**Berth CO₂ is likely overestimated.** By ship type the model assigns 17–58% of ship CO₂ to time at berth, compared with about 5–12% in published EU MRV figures.

- `backend/app/ingestion/thetis_mrv.py`, writer, migrations, analytics and tests. The 2025 EMSA full report workbook produced 17,541 records. The importer keeps the CO₂ column separately from CO₂-equivalent in `mrv_berth`. The optional comparison uses `analytics.berth_validation(db, 2025)` after building the temporary call and leg tables on the same connection. It takes matched IMOs with cleared EU/EEA calls and observed legs. These figures are from the earlier 47,445-leg rehearsal.
- Compare each group's sum of reported berth CO₂ divided by total reported CO₂ with modelled EU/EEA berth CO₂ divided by EU/EEA call plus observed leg CO₂. Annual 2025 and partial December 2026 have different coverage. The observed denominator misses sea activity and dwell-only calls can overstate berth time. Do not calibrate on these differences.

| EMSA type | Ships | Reported % | Observed model % |
|---|---:|---:|---:|
| General cargo | 183 | 6.91 | 37.98 |
| Ro-pax | 52 | 5.70 | 17.28 |
| Offshore | 43 | 6.52 | 23.94 |
| Ro-ro | 33 | 4.70 | 32.85 |
| Container | 32 | 8.10 | 51.83 |
| Chemical tanker | 23 | 9.61 | 50.15 |
| Oil tanker | 14 | 12.35 | 58.35 |
| Other | 10 | 10.05 | 20.28 |
| Bulk carrier | 7 | 7.50 | 26.51 |
| Container/ro-ro | 5 | 4.48 | 19.91 |
| Passenger | 5 | 4.98 | 24.70 |

### 3 — API and edge

- `backend/app/api/routes_analysis.py`, router registration, config, `.env.example`, `frontend/public/_worker.js`, Wrangler documentation and tests. Period, source and class windows, aggregated daily detail for a lane or port, coverage and heat cells. Public analysis requires five ships per cell. Context and replay stay forbidden even under the former override. Edge cache is by URL for one hour, without cookies.
- The [terms and licence review](docs/DATA_SOURCES.md#public-shipping-analysis) found noncommercial API use allowed but no blanket permission for every upstream feed. Historic event credits are incomplete. Keep cleared scope and the all-sources switch off. No new credentials required.

### 4 — presentation

- `frontend/src/analysis/`, pages Analysis, Heatmap and PageShell, route registration, German translations, styles, Vite chunks, package manifest/lock and frontend tests. Observable Plot loads on /analysis. The separate /analysis/heatmap page uses MapLibre and Deck.gl with a cividis legend, step numbers, value labels, tooltips and a table. Lane lines connect ports directly. Period and metric control the map. Class selection controls activity charts and tables. No sanctions counts.
- Chromium against the copied database verified default and filtered counts, 7-day switching, chart/table switching, heat and emissions layers, lane overlay, and 390 px layouts without page overflow. English screenshots are in the local review folder. The German strings were tested by the frontend suite.

### 5 — verification and release

- Updated `docs/DATA_SOURCES.md`, About, Datenschutz, translation tests, changelog and this report. Isolated source, allowlisted environment and placeholder operator only. `make test` exited 0. Backend `uv run pytest -q` 489 passed with a Starlette deprecation warning, `uv run ruff check .` passed. Frontend `npm run typecheck` and `npm run build` passed, 71 Node tests passed. Vite reported existing tap selector warnings and large map vendor chunks. Edge behavior was tested locally, not on Cloudflare.
- After owner approval only, review and integrate locally, stop the API for a consistent backup and single-writer maintenance, run `uv sync` in backend and `npm ci` in frontend. Reimport the public 2025 workbook with `make import-mrv MRV_FILE=<path> MRV_YEAR=2025` while the service is stopped. Set `SILVER_GOLD_ENABLED=true`, `SILVER_GOLD_INTERVAL_MIN=360`, `ANALYSIS_DEFAULT_VARIANT=cleared` and `ANALYSIS_ALL_SOURCES=false`. Start the service and check the API log for `Analysis aggregates not rebuilt until method 2 is applied`. If present, hold the Pages release until method 2 succeeds and a subsequent `Analysis aggregates rebuilt` appears. Verify the completed method run, old/new totals, voyage lake republish, analysis metadata and heat windows before running `make deploy-pages` with the production operator configuration. Check the two pages, cache headers, attribution, 403s and absent Set-Cookie on both denied endpoints. Rollback requires restoring the matching pre-upgrade database backup and any republished voyage exports with the service stopped. Restore the previous application and Pages build, reapply any subsequent removals and clear the edge cache before reopening access. Code rollback alone leaves method 2 values in storage.

### 6 — review follow-up on 3d51fd2

- `backend/app/db/analytics.py` and `backend/app/api/routes_analysis.py` publish complete UTC days. The six-hour job reuses the same publication across a UTC day, including after late arrivals. Open calls and time segments stop at midnight. Whole days prevent intraday differencing. Distinct daily publications can still reveal changes involving fewer than five vessels.
- `backend/app/db/{writer,suppression,removal,gold}.py` and `backend/app/blocklist.py` invalidate old publications after removals and blocks, recompute frozen heat, speed and coverage rows from retained tracks, and recount weekly Gold cells in the database and dated snapshots. Anonymous totals that cannot be rebuilt after track expiry are withdrawn. An invalidated publication returns 503 at origin until rebuilt. Purge cached analysis URLs at the edge after removal.
- `frontend/src/analysis/copy.ts`, `frontend/src/pages/Analysis.tsx`, `frontend/src/i18n/de.ts`, `docs/DATA_SOURCES.md`, `docs/SILVER_GOLD_RUNBOOK.md`, `docs/design/ANALYSIS_PAGE.md` and this report document the berth comparison, UTC cutoff, removals and release checks. No new credentials. No merge or deployment.
- `backend/tests/test_analytics.py`, `backend/tests/test_gold.py` and `frontend/tests/analysis.test.mjs` exercise late arrivals across four builds, January rollover, grant and block corrections, expired tracks, five-ship suppression in weekly snapshots, and bilingual berth warnings.
- Isolated `make test` exited 0. Backend pytest passed 498 tests and Ruff passed. Frontend typecheck and build passed, with 72 Node tests passing. Starlette deprecation, CSS optimizer and bundle size warnings remain.

## Leosforge "Cut" identity (unreleased, branch `feat/leosforge-identity`)

- Owner decision 2026-12-25: the Leosforge "Cut" identity (one block, one cut; Sealanelog's cut is a wave) replaces the earlier logo and the navy and cyan colours. Files: `frontend/public/` (favicons, manifest, social preview, `fonts/` with the two OFL texts), `frontend/src/assets/` (lockup, small mark), `frontend/src/brand-tokens.css` and `brand-theme.css` (the kit's tokens, copied), `docs/brand/` (kit rules and Sealanelog files; the old logo sets are removed).
- The UI stays dark. Map base "Navy" is neutral land and deep-blue sea with a light shoreline; panels, badges and controls use the kit's neutrals and blue. The ship-class colours are unchanged (a test pins them and they must stay apart in every colour-vision mode); the status colours in the default mode follow the kit.
- Not by colour alone: on/off switches, basemap choice and legend filters show a tick, the selected tab is underlined, every badge keeps its word or symbol.
- Checked: 141 contrast checks (one at 2.99:1 instead of 3:1, a mark that has a dark casing), colour-blind simulations of the map, a vessel and the About page (protanopia, deuteranopia, tritanopia), screenshots before and after in `/tmp/sealanelog_identity_shots/`.
- Tests: 351 backend tests pass, ruff clean; frontend typecheck, build and 62 tests pass (`make test` exit 0). New `.env` keys: none.

### Review of the identity branch (2026-12-25)

- Name: the owner decided on SeaLaneLog. `PRODUCT_NAME`, the page titles, meta and Open Graph tags, the web manifest and the logo files (kit commit 3a27250: wordmark, lockups, social preview, manifest) now say SeaLaneLog; the Impressum, Datenschutz and About pages take the name from `PRODUCT_NAME`, so they match. Kept as they are: the HTTP client names sent to data providers (`Sealanelog/1.0`), the systemd unit descriptions, the lowercase `sealanelog` in domain, repository, bucket and unit names, and earlier entries of this file.
- Contrast: Tug is `#af60fa` (was `#a855f7`, 2.99:1 on land, now 3.31:1). The towns, woods and parks fill on Navy was lighter than land and left four class marks below 3:1 (down to 2.69:1); it is now a shade darker than land (`#2f3036`). The Navy colours live in `navyColours` (`frontend/src/utils/basemaps.ts`), and a new test checks every class mark and the moored ring against land, towns and woods, sea and rivers in all four colour modes.
- Link previews: `og:site_name`, `og:url`, image size and alt text.
- Diagrams: `docs/diagrams/build_diagrams.py` uses the kit's neutrals and SeaLaneLog blue (header fills carry white text at 4.5:1 or more; dark-theme medal colours and the PK badge adjusted to pass); all SVG and PNG files regenerated, only colours changed.
- Browser check (Firefox, production build from an isolated copy with placeholder operator details, under a strict test CSP: default-src 'self', fonts and scripts from self only): light and dark system theme, phone and desktop; map shell, vessel drawer, port, About, Impressum, Datenschutz, Contact. No request left the site (the map tiles were not requested because WebGL could not run on this machine, see below), no CSP report, both fonts load from `/fonts/`, the light system theme shows the same dark site (the page is forced dark), favicons and manifest resolve.
- Not checked in a browser: the WebGL map itself. Chrome and Firefox on this machine hang as soon as a page uses WebGL (also a one-line WebGL test page); plain pages render. The map colours are covered by the numeric checks and the test above.
- The live site sends no Content-Security-Policy header and the repository defines none; there was none to keep.

### Merge of main into the identity branch (2026-12-25)

- Main had gained the analysis page, heat map, track window picker and port notes. Conflicts resolved keeping main's behaviour with the identity's tokens (`styles.css` drawer tabs and window picker, `PageShell.tsx` wide layout and Analysis link, `VesselDrawer.tsx` terminal line); `docs/brand/build_brand.py` stays deleted with the old logo sets.
- Restyled onto the kit: `src/analysis/palette.ts` (bar `#4f8ef3`, second series `#f08a3e`, kit ink, muted and surface), the `.an-*` rules in `styles.css` (cards, selects, banners, badges, legend), `TrackWindowPicker.tsx`; the current page in the static page header is underlined as well as tinted. The heat map applies the Navy overrides.
- Colour vision: charts are one hue with labels and values and a table view; the heat map and heat table keep the seven cividis steps with numbered, labelled legend entries. `inkOn` switches to dark text from step 4 (light text on step 4 was 3.45:1); a test checks 4.5:1 on every step. Simulated deuteranopia and tritanopia on the analysis page (Machado 2009 matrices on screenshots): every chart reads the same.
- Seen, not changed (behaviour of main): in the CO₂ per lane table the lane column wraps names into one-word lines at desktop width.
- Tests: 499 backend tests pass, ruff clean, typecheck, build and 74 frontend tests pass.

## Light theme (unreleased, branch `feat/light-theme`)

- Owner decision 2026-12-25: deploy dark, build light. The page follows `prefers-color-scheme`; the choice System, Light or Dark is kept in `localStorage` (`sln_theme`, listed in the privacy notice) and applied before first paint by `frontend/public/theme-init.js` (a file, not an inline script).
- Files: `src/hooks/useTheme.tsx`, `src/components/ThemeSwitch.tsx`, `src/assets/logos.ts` and the light logo files, `public/theme-init.js`, `tests/light-theme.test.mjs`; changed: `utils/colourMode.ts` (light palettes), `utils/basemaps.ts` (light Navy), `MaritimeMap.tsx`, `analysis/palette.ts`, `Heatmap.tsx`, `Analysis.tsx`, `PageShell.tsx`, `styles.css`, `index.html`.
- Dark palettes, basemap and chart colours are unchanged; the existing dark tests pass untouched.
- Known limit: the light "Navy" is the Positron style with brand overrides; sea and land differ by 1.1:1 in lightness, so a dark shoreline (3:1) and the sea's blue carry the edge. Chart and Satellite basemaps are the same in both themes.

### Review of the light theme (2026-12-25)

- Checked on a production build in Chrome (WebGL under xvfb) with a strict test CSP, light and dark, phone and desktop: map, vessel panel, port panel (Rotterdam), analysis, heat map, About, Impressum, Datenschutz; the four colour modes in light; protanopia, deuteranopia and tritanopia emulation on map, vessel, port, analysis and heat map.
- Switch: follows the OS with nothing stored, Light and Dark store `sln_theme`, System removes it, the choice survives a reload and beats the OS, System follows a live OS change; no cookie, no other storage key. The privacy notice lists `sln_theme` in German and English and counts four settings.
- Dark unchanged: the computed colours of every element on `/`, `/about`, `/impressum`, `/datenschutz` and `/analysis` in dark are the same as on main; only the new theme controls are added. One exception found and fixed: the legs dialog backdrop went from 70% to 55% in both themes; dark keeps 70% again, light uses 55%.
- Light map furniture: port markers 3.0 to 3.8:1, track 6.6:1 or more, selection ring 12.8:1 or more against sea, land and towns.
- Seen, not changed: the two lowest heat-map steps are 1.6 to 2.4:1 against the light sea and land (dark has the same limit, 1.3 to 2.2:1); cells carry numbers and a legend. Faded (stale) ships are about as faint in light (1.5 to 2.0:1) as in dark (1.4 to 2.4:1), by design. In high contrast, port markers and Passenger dots share black in light, as they share white in dark. A future CSP must allow `connect-src data:` (deck.gl loads the hull icon atlas from a data URL).

## 2026-12-26 · Finished-leg route repair

- Backend changes cover the new sea_gap engine, voyages, emissions, writer, migrations,
  emission_method, legs, Python dependencies and lock, and sea-gap, analytics, schema and API tests.
- Frontend changes cover App, MaritimeMap, VesselDrawer, LegsPanel, legs utilities and tests,
  analysis copy, About and Analysis pages and the Deck.gl extension dependency and lock.
  See [route repair](docs/ROUTE_REPAIR.md) for attribution, deployment and uncertainty.
- An isolated checkpoint comparison found 6,817 stamps on 56,615 legs. Of 50,907 legs inside
  the retained Silver span, 3,195 changed by over one metre. Totals moved from 6,627,593.34 to 6,876,467.18 km
  and from 705,835.61 to 735,595.00 t TTW CO₂. All eligibility flags were preserved. All 6,811
  matching Gold facts agreed with the revised measurements within 0.001 km and 0.001 t.
- No new credentials. Check network-specific licensing before commercial redistribution.
  Missing retained tracks and rejected candidates remain unrepaired. HORIZON JADE had no
  completed legs in this checkpoint. The 19–22 December gap alone would measure 1,514.2 km
  via Skagen compared with 917.8 km directly. Its live track remains unchanged.
- Isolated `make test` exited 0 with CI placeholder operator details. Backend pytest passed
  502 tests with one deprecation warning. Ruff, TypeScript and Vite passed. Node passed 102,
  skipped 8 and failed 0. Public context and replay requests returned 403 without Set-Cookie.

### Review fixes, 26 December 2026

- Implied speed limit: a repaired passage may imply at most 1.25 times the fastest SOG the ship
  reported on the leg (15 to 60 kn), no longer a flat 60 kn. Before, a Kiel Canal transit with a
  20 h gap (Elbe mouth to Rostock at 12 kn) was redrawn around Skagen at 1,011 km and 27 kn.
  The snapshot figures above predate this rule and must be measured again on a copy.
- The initial direct-line stamp was superseded by the one-hour rule below.
- German About text, German UI strings, the analysis methods entry (EN and DE) and the
  source credits (About table, README, DATA_SOURCES.md) for searoute-py, Eurostat, ORNL,
  GSHHG and roaring-landmask. The high-contrast dash uses the high-contrast track colour.
- Tests: canal regression, `direct` label, implied-speed rejection, and the method run on a
  stored leg (repaired once, distance difference added, CO₂ scaled, version 3, rerun is a no-op).
- Loading the GSHHG mask adds about 1.1 GB resident memory to the backend process.

## 2026-12-26 · Route repair review, one-hour minimum

- Updated the contract, voyage routes, lake export, voyage and gap engines, leg queries,
  migration and writer. The additive `estimated_route_km` field is the replacement length
  included in the existing distance. A rejected gap contributes zero. No new credentials.
- Updated App, LegsPanel, leg helpers, German translations, About, analysis text and
  [route repair documentation](docs/ROUTE_REPAIR.md). Updated the backend voyage, lake,
  route and frontend leg tests. The only repair method is the shortest available sea path.
  Method 3 remains unreleased. The snapshot contained only version 2 legs.
- Fresh isolated comparison of 56,943 finished legs, including 50,851 within the retained
  Silver window. Of these, 1,174 had successful repairs only, 482 had both outcomes and
  7,876 had rejected gaps only. All 1,656 repaired legs changed distance. Total distance
  rose from 6,695,869.12 to 6,896,240.49 km. TTW CO₂ rose from 713,256.50 to 738,256.20 t.
  The API and Parquet query agreed on 1,113,023.88 km of replacement passages.
  No revised Gold fact differed by over 0.001 km or 0.001 t. Deleted the snapshot after checks.
- Isolated `make test` exited 0 with CI placeholder operator details. Backend pytest passed
  504 tests with one deprecation warning. Ruff, TypeScript and Vite passed. Node passed 103,
  skipped 8 and failed 0.

## 2026-12-26 · Port approaches, graph connectors and contract 1.2

- Updated sea_gap, voyages, emission_method and their tests. Only endpoints in active port
  geofences or terminal zones can connect from mapped land to a sea-lane node. The
  connector length is included. Other connectors still have a GSHHG check. Interior graph
  edges can pass through narrow channels. A single graph node is a rejection, preventing
  the GeoJSON wrapper’s rounded straight line from creating a repair. Increases of one metre
  or less are rejected. The one-hour and 2 km minimums remain.
- Updated the context API, voyage tests, contract and changelog, README, route methodology,
  About and analysis text. Contract 1.2 includes estimated_route_km. No new credentials.
- Fresh isolated comparison of 57,129 legs, with 50,861 inside the retained Silver span.
  2,282 legs had repairs only, 746 mixed outcomes and 5,935 rejections only. All 3,028
  repaired legs changed distance. 930 included a port approach. Rejected gap counts were
  5,018 endpoint_on_land, 3,248 no_path, 2,094 unsafe_path, 528 speed and 80 invalid_detour.
  Distance rose from 6,730,138.53 to 7,022,925.12 km. TTW CO₂ rose from 717,189.08 to
  753,397.06 t. No eligibility flags changed. All 56,332 matching Gold facts agreed within
  0.001 km and 0.001 t. Snapshot copies and write-ahead logs were removed.
- Isolated `make test` exited 0 with CI placeholder operator details. Backend pytest passed
  509 tests with one deprecation warning. Ruff, TypeScript and Vite passed. Node passed 103,
  skipped 8 and failed 0.

### Review fixes, 26 December 2026

- No backtrack to the nearest graph node: searoute joins each fix to its nearest node, which
  can lie behind the ship. At a fix on water, nodes are skipped while the straight join to the
  next node is clear of GSHHG land. On the snapshot above this backtracking had added about
  82,000 km (Skagen test gap 1,514 to 1,474 km, as searoute itself measures).
- Port approaches over 30 km are rejected: the graph does not reach the port and the
  untested straight line cut across land (Barranquilla to Santa Marta 134 to 238 km,
  Grand-Couronne to Dieppe, Itajaí 73 km north and back).
- Fresh isolated comparison of 57,172 legs, 50,845 inside the Silver span: 2,550 repairs
  only, 701 mixed, 5,712 rejections only. All 3,251 repaired legs changed distance; no
  unchanged leg is stamped repaired. Rejected gaps: 5,018 endpoint_on_land, 3,248 no_path,
  2,004 unsafe_path, 238 speed, 51 invalid_detour. Distance 6,739,123.08 to 6,933,782.88 km
  (+2.9%), TTW CO₂ 718,052.04 to 741,807.76 t (+3.3%). Implied gap speed median 8.8 kn,
  p99 21.7 kn, the six above 30 kn are high-speed craft. No eligibility flag changed; all
  56,316 matching Gold facts agreed within 0.001. Interior edges of the 4,021 repaired routes
  sampled against GSHHG: none crosses Denmark, Italy or the Panama isthmus outside the canal;
  the longest land runs are rivers and canals (Scheldt, Paraná, Panama, Dardanelles, Corinth,
  Menai) and clipped capes (Rio Grande do Sul coast 36 km, Cape Wrath 18 km, Cape Spartel
  13 km, Cape Malea 10 km, Kefalonia 6 km), which shorten rather than lengthen a route.
- Isolated `make test` exited 0: backend 510 passed, ruff clean, TypeScript and Vite passed,
  node 103 passed, 8 skipped, 0 failed.

## 2026-12-27 · Route repair: no run-back over the real track; real positions take precedence

- Cause: searoute joins each fix to its nearest graph node even when it lies behind the
  ship. The earlier fix skipped such nodes only when the next node was visible, so the route
  still ran back over water the ship had sailed with real positions. Example: SICILIA, Palma
  to Valencia, 26 December, a Z east of Ibiza, 148.6 km for a 78 km gap (now 83 km).
- Fix (`sea_gap.pull`): each fix joins the graph at the point furthest along the path, within
  300 km, that it sees over water, also part way along an edge; the end fix may also join
  the start's connection; a port-snapped fix counts land only beyond 5 km.
- Measured on a read-only production copy (27 December, 3,339 repaired legs, 4,129 gaps):
  2,616 legs shorten, 37,268 km in total. Gaps with a heading reversal over 120 degrees fall
  from 1,026 (953 legs) to 271; those left are bends around land and port approaches.
- Owner rule: real positions always take precedence. Estimates fill only the stretch between
  two real positions; the map draws the real track above the dashes and drops an estimate
  whenever the shown track has a real position inside it. Methodology, About and analysis
  text (EN and DE). The estimate key moved from under the legend to the top centre.
- Tests: SICILIA regression (no reversal over 120 degrees, under 115 km, connectors clear),
  updated distances, frontend precedence and layer order tests.

### Method 4: recompute stored legs, sea margin, 27 December 2026

- `METHOD_VERSION = 4`. `_repair_stored` reproduces each leg's method 3 run from its stored
  gaps (`leg_emissions(..., repairer=_replay(gaps))`), takes the leg back to its unrepaired
  distance (stored minus old `filled_km` plus `direct_km`) and CO2 (ratio of the two runs), and
  applies the new run once. A stamp the new run does not confirm is deleted with its distance.
  Resumable per leg (`voyage_emissions.method_version = 4`); a finished run is a no-op.
- Joins from a fix to the graph keep a 0.5 km sea margin (`sea_gap.near_land`, 250 m sampling
  on the line and at 0.5 km on either side). Fixes SICILIA clipping the north-east tip of Ibiza.
- Read-only production copy (57,341 legs): method 3 to 4 changed 3,413 legs' distance
  (-27,359.6 km) and 3,075 legs' CO2 (-2,473.65 t). Totals 6,963,322.70 to 6,935,963.12 km
  and 745,231.12 to 742,757.47 t. Stamps: 2,699 sea_route_shortest, 727 mixed, 5,737
  not_repaired. Gold facts all match. Heading reversals over 120 degrees: 290 of 4,249
  repaired gaps. Connectors with over 0.5 km of land: 1 (a fjord port). Trusted interior
  graph edges with over 0.5 km of land: 838 routes, mostly rivers, canals and straits
  (Scheldt, Maas, Delaware, Elbe, Hudson, Panama, Dardanelles, Bosporus, Corinth, Singapore,
  Kanmon); the rest are cape and island corner cuts (Cape Spartel, Cape Malea, Rio Grande do
  Sul, Ca Mau, Seto Inland Sea).
- No double counting: a clean method 4 run on the pre-PR-20 backup (method 2) matches the
  upgraded copy on 50,836 of 50,839 legs inside both Silver spans (total difference 1.2 km,
  0.1 t); the 3 others gained a Silver fix since the backup.

### Review fixes for method 4, 27 December 2026

An independent review of c880dbf found eight issues; each has a test that fails on c880dbf.

1. A gap that gained a real position was missed by the replay, its stamp dropped but its CO2
   kept. The unrepaired values now come from the stamps: distance minus `filled_km` plus
   `direct_km`; CO2 from `previous_t_co2` (legs the method 3 run repaired), the stamp's CO2 at
   its start fix (legs the writer built) or, from method 4 on, the stamp's `extra_t`.
2. Legs without positions were skipped for good. Stamped legs beyond Silver are recomputed from
   the hot buffer and lake as the writer read them; with no positions left they are rolled back.
3. The map replaced the real end positions with stored coordinates. An estimate is now drawn only
   between two consecutive real positions at its exact times and starts and ends at them.
4. A failed port join was accepted unchecked up to 30 km. It must be clear beyond 5 km of the
   port fix.
5. Unchanged legs stayed on version 3 although counted. Every handled leg gets version 4.
6. A 667 km edge passed the 300 km reach. The reach now applies inside an edge.
7. Clearance sampled three lines and skipped the first and last kilometre. Now five lines
   (0, ±0.25, ±0.5 km), the margin narrowing towards the fixes instead of being skipped.
8. No check against the adjacent real track. An estimate within 0.3 km of the real track on
   either side (beyond 2 km of its ends) is rejected as `overlaps_track`.

Fresh read-only production copy (57,526 legs), method 3 to 4: 3,455 legs changed distance
(-41,031.5 km) and 3,157 CO2 (-3,529.55 t). Totals 7,036,470.71 to 6,995,439.22 km and
751,622.48 to 748,092.93 t. Stamps: 2,218 sea_route_shortest, 638 mixed, 6,345 not_repaired.
Rejected gaps: 5,162 endpoint_on_land, 3,304 no_path, 2,629 unsafe_path, 258 overlaps_track,
54 speed, 37 invalid_detour. Heading reversals over 120 degrees: 203 of 3,537 repaired gaps.
No stamped leg left on an old version; no repaired gap without `extra_t`; Gold all matches.
No double counting: equal to a clean run from the pre-PR-20 backup on 50,802 of 50,808 legs
inside both Silver spans (1.2 km, 0.09 t; Silver positions or vessel data changed since).
20 legs are rolled back approximately in this copy because the scratch run had no lake access;
production passes the lake path.

### Second review of method 4, 27 December 2026

Each fix has a test that fails on a1b1fe0.

1. Critical: the rollback read positions again (a cleaned Silver speed wrote -1.2 t). It now
   uses only values stored with the estimate: stamps (`extra_t`), `previous_t_co2`, or the
   leg's stored intensity for legs the writer built under method 3 (`approximate`). Each leg
   must reconcile before it is written (positive values, no negative estimate, unrepaired not
   above stored, at most five times after, totals = unrepaired + new estimates); a failing leg
   keeps method 3 and is listed (`refused`); every method 4 stamp is checked after the run.
2. High: failed or partial reads were stored as finished rollbacks. Such legs now keep their
   values and wait; the run stays open and the next job retries only them, with a logged count,
   up to eight attempts. Hot positions are used when Silver lacks the ship, even if another
   ship's Silver spans the leg. Without a lake, a leg older than the hot buffer waits.
3. High: a join that runs back past one of the ship's own earlier positions is rejected.
4. Medium: clearance samples every 100 m, so a 100 m islet on the line is found.

Fresh read-only production copy (57,658 legs), method 3 to 4: 3,435 legs changed distance
(-40,143.4 km) and 3,150 CO2 (-3,539.87 t); totals 7,054,000.45 to 7,013,857.01 km and
753,571.71 to 750,031.83 t. CO2 change per leg from -150.3 to +173.4 t, distance from -972.3 to
+775.1 km; no leg at or below zero. All 9,201 legs moved to version 4 reconcile; none refused,
none invalid. 32 legs rolled back at their stored intensity (written by the writer under method
3). 48 legs wait for positions only the lake holds (the scratch run had no lake). Against a clean
run from the pre-PR-20 backup: 50,803 of 50,808 legs inside both Silver spans equal.

### Third review of method 4, 27 December 2026

Design kept, rules made strict: unrepaired values from what was stored, the new method applied
as a ratio on complete positions. A full rebuild from positions would change legs for reasons
other than the repair (earlier rescaling, calibration, raw against cleaned positions) and break
the equality with a clean run. Each fix has a test that fails on cdb4a20.

1. High: analysis and Gold snapshot are held at the last complete build while legs wait; a
   completed run forces a new analysis build. Legs kept on method 3 after eight attempts are
   disclosed (`legs_on_previous_method` in the analysis API and on the analysis page).
2. High: an estimate may not exceed the leg's distance; such gaps become
   `inconsistent_history` and the leg keeps its unrepaired values; the stamp check enforces it.
3. High: positions must cover the leg from start to end as far as Silver, hot buffer and lake
   together reach; otherwise the leg waits.
4. Medium: retries add to the run summary.
5. Medium: clearance samples a 100 m grid across the whole margin.

Fresh read-only production copy (57,701 legs), method 3 to 4: 3,428 legs changed distance
(-40,084.0 km) and 3,143 CO2 (-3,527.99 t); totals 7,062,381.99 to 7,022,298.01 km and
754,227.64 to 750,699.65 t. CO2 change per leg -150.3 to +173.4 t. All 9,195 legs moved to
version 4 reconcile; 0 refused, 0 invalid, 0 at or below zero, 0 estimates longer than their leg.
66 legs wait (all began before the hot buffer; the scratch run had no lake). Against a clean run
from the pre-PR-20 backup: 50,778 of 50,792 legs inside both Silver spans equal; 9 others use hot
and lake positions where Silver does not reach the leg's ends, 5 gained a Silver fix or vessel data.

### Fourth review of method 4, 27 December 2026

Each fix has a test that fails on 874432a.

1. High: the voyage export is not written while any emission method run is open; the first
   flush after completion writes it. Checked on a production copy with legs waiting: the
   flush wrote port_calls.parquet and no voyages.parquet.
2. High: positions are read from Silver and the hot buffer together for every stamped leg;
   coverage includes the stored gap bounds; real fixes of the other source inside a possible
   gap are merged (glitches over 50 kn left out); the lake is read only when neither covers the
   leg; any read error, or a needed lake that is missing, is a retry.
3. Refused legs count as kept on the previous method, with abandoned ones.
4. The Gold snapshot is deferred while legs wait, also when Silver nears the retention cap (the
   Gold tables are never pruned; the cap still holds; the snapshot follows completion).

Fresh read-only production copy (57,745 legs), method 3 to 4: 3,431 legs changed distance
(-40,171.2 km) and 3,146 CO2 (-3,569.26 t); totals 7,068,609.63 to 7,028,438.41 km and
754,811.72 to 751,242.46 t; CO2 change per leg -150.3 to +173.4 t. All 9,203 legs moved to
version 4 reconcile; 0 refused, 0 invalid, 0 at or below zero, 0 estimates longer than their
leg. 72 legs wait (all began before the hot buffer; the scratch run had no lake) and are
untouched. Against a clean run from the pre-PR-20 backup: 50,774 of 50,788 legs inside both
Silver spans equal; 12 others use or merge hot-buffer positions, 2 gained a Silver fix (at most
6.6 km and 0.77 t per leg).

### Fifth review of method 4, 27 December 2026

Each fix has a test that fails on 2f2977a.

1. Any failure on one leg (a lake row failing validation, IO, a partial read, a missing lake,
   an error while recomputing it) counts as an attempt; at the eighth the leg keeps method 3
   and is disclosed, so the run always completes. "Eight attempts" is now what the code does.
2. The voyage export gate looks only at the run of the current method version and is checked
   under the same writer lock as the copy.
3. Hot-buffer fixes inside a possible gap are merged for every leg, stamped or not.
4. The analysis page says legs kept on method 3 had unreadable positions or failed the checks
   (English and German).

Fresh read-only production copy (57,797 legs), method 3 to 4: 3,430 legs changed distance
(-40,162.7 km) and 3,145 CO2 (-3,571.11 t); totals 7,082,033.94 to 7,041,871.24 km and
757,863.47 to 754,292.35 t; CO2 change per leg -150.3 to +173.4 t. All 9,210 legs moved to
version 4 reconcile; 0 refused, 0 invalid, 0 at or below zero, 0 estimates longer than their
leg. 79 legs wait, all begun before the hot buffer (no lake in the scratch run), untouched; a
lake flush on the copy wrote port_calls.parquet and no voyages.parquet. Against a clean run
from the pre-PR-20 backup: 50,773 of 50,787 legs inside both Silver spans equal (at most 6.6 km
and 0.77 t per leg for the 14 others: hot positions merged, or a Silver fix gained).

## 2026-12-27 · Search and sharing quick wins (branch `seo/visibility-quick-wins`)

Same pattern as Faretakt PR 11, frontend only (no backend, schema or contract change).

- Files: `frontend/seo-build.ts` (new), `frontend/src/seo.ts` (new), `frontend/src/pages/NotFound.tsx` (new),
  `frontend/vite.config.ts` (plugin `seo-pages`), `frontend/index.html`, `frontend/src/main.tsx`,
  `frontend/src/components/LegalLinks.tsx`, `frontend/src/i18n/de.ts`, `frontend/public/_worker.js`,
  `frontend/public/robots.txt`, `frontend/public/_redirects` (removed), `frontend/tsconfig.json`,
  `frontend/tests/seo.test.mjs` (new), `frontend/tests/pages.test.mjs`, `frontend/tests/pages-worker.test.mjs`.
- The build writes one HTML file per page (about, analysis, analysis/heatmap, impressum, datenschutz, contact,
  contact/sent, contact/error) with its own title, description, canonical, og:url and Twitter tags; the answer pages and
  `404.html` are noindex with no canonical. `_redirects` (`/* /index.html 200`) is gone, so Pages answers unknown paths
  with 404 and the NotFound view instead of the map with 200. `sitemap.xml` lists the 7 indexable pages and robots.txt
  names it. JSON-LD: WebSite on the map page, Dataset (analysis aggregates, TTW only) on /analysis, Leosforge as publisher;
  no personal data. The legal links (map, layer sheet, every page) end with a link to Leosforge.
- Verification: `cd backend && uv run pytest -q` 552 passed; `uv run ruff check .` clean;
  `cd frontend && npm run typecheck && npm run build` clean; `node --test "tests/*.test.mjs"` all pass
  (8 browser tests skipped without the browser variables).
- Limitations: one URL serves both languages (the script picks one), so there is no hreflang; page bodies are still drawn
  by the script (Google renders them; other crawlers see head tags only). The Dataset names no licence: the derived data
  has none declared yet (owner decision).

## 2026-12-28 · Route repair method 5: estimated routes do not cross land (branch `lharaujo/route-land-check`)

- Owner decision: canals, rivers, port channels and narrow straits are allowed passage areas where
  land does not block a route; everywhere else every edge of the route passes the land check.
- Files: `backend/app/engines/passages.py` and `passages.json` (new, version 1: 38 areas, evidence,
  sources, size limits for Kiel, Corinth, Menai, Suez, Panama; Kiel Canal line from our AIS),
  `backend/app/engines/sea_gap.py` (`land_check`, per-edge verdict cache, `detour`, reroute loop,
  reasons `route_crosses_land` and `ship_too_large_for_passage`, `passages` on the stamp),
  `backend/app/engines/voyages.py` (ship dimensions to the repair), `backend/app/engines/emissions.py`
  (`METHOD_VERSION = 5`), `backend/app/db/emission_method.py` (docstring), tests
  (`test_sea_gap.py`, `test_analytics.py`, `test_api_analysis.py`, `test_lake_flusher.py`),
  `docs/ROUTE_REPAIR.md`, `docs/DATA_SOURCES.md`, `README.md`, `frontend/src/analysis/copy.ts`,
  `frontend/src/pages/About.tsx` (EN and DE).
- New tests, failing on main: an interior edge clipping Ibiza's north-east cape is avoided, a Kiel
  Canal transit is repaired through the canal (and refused for a 236 m ship), the Corinth Canal is
  refused to a ship wider than 22.5 m or deeper than 6.5 m, a route with no way round land is
  `route_crosses_land`. Plus a guard that an edge near an islet is bent, not dropped (Singapore to
  Colombo).
- Production copy (28 December, 66,001 legs, read-only, no lake): 11,142 legs to version 5, totals
  +4,404.7 km and +804.96 t, 1,401 routes changed, 831 newly repaired, 98 no longer repaired, 0
  refused or invalid; 0 version 5 routes with land outside the areas (475 method 4 routes before);
  125 legs wait for lake positions, as in earlier scratch runs. Details in `docs/ROUTE_REPAIR.md`.
- SICILIA at Ibiza (26 December): the stored route was already a pair of connectors clearing GSHHG
  by 0.56 km (an earlier version clipped the cape by 0.1 km) and is unchanged. The OpenStreetMap
  coastline of the basemap puts the cape 0.40 km from it, so on the map it can look as if it touches.
- Verification: `make test` exit 0 (backend pytest, ruff, frontend typecheck, build, node tests).
- No new credentials. Not merged or deployed.

### Review fixes for method 5, 28 December 2026

An independent review of c1f9d1e found these; the first two have tests that fail on c1f9d1e.

1. High: the graph's links across the antimeridian passed every box's longitude test, so Suez,
   the Dardanelles, Sabine-Neches and the Mississippi exempted a band round the globe (a gap from
   32.21E 30N to 32.5E 29.7N drawn 33 km inland). Seam links are never lines of an area; only the
   part of an edge inside an area's box and corridor is exempt.
2. High: the margin narrowed towards every vertex (two edges off Tainan accepted 210 m from land).
   The whole 0.5 km now holds along every edge and on a disc round every vertex; it narrows only on
   the join from one of the ship's own fixes, and for a port fix from 5 km out. The text says so.
3. Provenance: Menai limits marked as estimates with their sources. (The Kiel Canal line was
   first credited to Open Waters; replaced by the OpenStreetMap line in the second review.)
4. A public mention of the downstream repository removed from DATA_SOURCES, RELEASING and CHANGELOG
   (the contract file keeps its name).
5. Fresh copy (14:16, 66,384 legs): +4,080.8 km, +773.34 t; 1,418 routes changed, 821 newly
   repaired, 124 newly not repaired, 9 stamps gone; 514 method 4 routes with land or the margin
   outside the areas before, 0 version 5 routes after (17 on legs waiting for the lake), 0 seam
   links. `make test` exit 0.

### Second review of method 5, 28 December 2026

Each fix has a test that fails on the commit before it.

1. High: the margin was sampled (100 m, then 10 m) and missed land 491 m from an edge off Donegal
   and a cape tip 499.0 m from a join off Port Said. The test now uses the GSHHG boundary itself
   (`app/engines/coastline.py`, from roaring-landmask's own polygons, 0.3 GB): boundary samples
   every 5 m out to the margin plus 2.5 m, and the join's centre line; where a join meets an
   allowed area, a 10 m raster scan finds land beyond the corridor edge too (a Rotterdam join
   crossed land 15 m off its line outside the corridor). `numpy` added.
2. High: the Kiel Canal line now comes from the OpenStreetMap canal ways (© OpenStreetMap
   contributors, ODbL; OSM data as of 2026-12-28T14:00:50Z), the Kiel Fjord leg from GSHHG water;
   the Open Waters derivation and its licence text are gone.
3. The analysis text calls the Menai limits estimated (EN and DE).
4. Found on the rerun: edges over land were hidden for the whole process, so a gap repaired after
   others could lose its graph node (Berendrecht to Rostock through the Kiel Canal was refused as
   `route_crosses_land`, repaired alone). Each gap is now searched on its own; a detour counts only
   while the gap has closed its edge. `route_crosses_land` fell from 229 to 29 gaps.
5. Fresh copy (15:08, 66,669 legs, no lake), run 43 min: +4,042.6 km, +787.44 t; 1,561 routes
   changed, 817 newly repaired, 117 newly not repaired, 9 stamps gone. Independent checks: exact
   GSHHG boundary 650 method 4 routes within the margin before, 0 version 5 routes after; 5 m
   raster scan 625 before, 0 after (23 and 22 on legs waiting for the lake); 0 seam links; 0 size
   violations. `make test` exit 0.

### Third review of method 5: operational safeguards, 28 December 2026

1. High: the Silver prune ran only after the Silver/Gold job when the job was on, so a long method
   run kept positions past 90 days. It now runs on its own every 15 minutes (`periodic_jobs`),
   30 minutes before day 90; the early-snapshot look-ahead is one job interval plus that margin.
2. High: the land mask, coastline, passage areas and graph load at startup before the writer runs
   (`ROUTE_REPAIR_PRELOAD`, about 7 s). Per-leg repair with warm stores: 0.03 to 0.46 s (Kiel
   0.46 s), up to 0.72 s with cold edge caches (Kiel was 9.73 s cold inside the writer).
3. High: the coastline keeps one vertex array and an int32 segment index: 0.68 GB peak while
   loading (was 1.86 GB), 0.33 GB kept; every one-time load is serialised (`app/engines/once.py`).
4. Shutdown stops a method run after the leg at hand; the run resumes in the same pass.
5. 650 (not 514) in the change-of-method text, EN and DE.

Measured on the 15:08 copy: method run 12.4 min (was 43; same results: +4,042.6 km, +787.44 t,
0 method 5 land hits by the exact check), writer held at most 3.7 s at a time, a probe waited
at most 2.0 s; interrupted after 2 min (stopped 0.2 s after the signal) and resumed, the copy
ended identical to an uninterrupted run. The real API app on a copy (no feeds) peaked at 5.38 GB
RSS through the whole job; shut down in the middle of the method run in 3.6 s. `make test` exit 0.
