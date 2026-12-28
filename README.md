# SeaLaneLog

SeaLaneLog maps live AIS, tracks port calls and voyages, and estimates vessel-level tank-to-wheel (TTW) emissions. FastAPI normalizes the feeds into an in-memory vessel store. A single DuckDB writer persists five-second batches and exports Parquet to local storage or Cloudflare R2. The React map receives viewport updates over WebSocket.

**Licence:** [PolyForm Noncommercial 1.0.0](LICENSE) (SPDX `PolyForm-Noncommercial-1.0.0`) · **Code of conduct:** [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

**Live site:** https://sealanelog.leosforge.xyz · [Documentation](https://sealanelog.leosforge.xyz/about) · [Contact](https://sealanelog.leosforge.xyz/contact) · English and German

> A free, open-data map of commercial shipping in European waters: live AIS positions, derived port calls and voyages, and auditable tank-to-wheel CO₂ estimates. Built as a portfolio project to show how a person can direct AI agents to acquire data, organise a database and ship a working product, with the rules, tests and decisions kept in the repository.

Not for navigation or any safety-critical use. Best-effort, self-hosted, no uptime guarantee.

## What it shows

- **Data acquisition:** three open AIS feeds (MQTT, REST and WebSocket) with backoff, validation and dead-letter logging, plus reference data from NGA, UN/LOCODE, EMSA THETIS-MRV and OpenSanctions.
- **Database design:** a single-writer DuckDB 2.0 hot buffer, hourly Parquet exports to a Cloudflare R2 lake, and a Bronze, Silver and Gold layering ([data model](#data-model)). Bulk writes go through typed polars DataFrames read by DuckDB over the Arrow C stream (no pandas, no pyarrow).
- **Privacy by design:** commercial vessels only; leisure, military and Class B are dropped before anything is stored; a blocklist for removal requests; 30-day retention for raw positions.
- **Vessel tracks:** the vessel panel shows the last 24 hours from memory, or 7 days, 30 days or a custom range within the last 30 days read from the hot buffer and the lake (`GET /api/vessels/{mmsi}/history`). Longer windows are cleaned like the live track (jumps dropped, stays at their centre), measured, and only then simplified to at most 2,000 drawn points.
- **Auditable emissions:** tank-to-wheel only, with the method (`AIS_PHYSICS` or `MRV_CALIBRATED`) and its limits shown next to every number.
- **Working with AI agents:** phase-gated work under written rules, parallel worktrees, tests and CI as the gate ([workflow](#how-it-is-built-with-ai-agents)).

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/architecture-dark.svg">
  <img alt="Architecture" src="docs/diagrams/architecture.svg">
</picture>

The diagrams are drawn by [`docs/diagrams/build_diagrams.py`](docs/diagrams/build_diagrams.py) (SVG and PNG, light and dark). Tables and columns: [docs/DATA_MODEL.md](docs/DATA_MODEL.md).

## Data model

Twelve tables in `backend/app/db/migrations.sql`. The relationships below are logical: the DDL declares primary keys but no foreign-key constraints, so the single writer stays fast and the lake exports stay independent.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/source-erd-dark.svg">
  <img alt="Source tables" src="docs/diagrams/source-erd.svg">
</picture>

Bronze, Silver and Gold:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/medallion-dark.svg">
  <img alt="Bronze, Silver and Gold" src="docs/diagrams/medallion.svg">
</picture>

- **Bronze** is the raw position table, kept 30 days (48 hours in the hot buffer, `LAKE_RETENTION_DAYS` in the lake).
- **Silver** is the cleaned track (drift removed, berth jitter collapsed), kept at most 90 days (`SILVER_RETENTION_DAYS`, which cannot be set higher), deleted after that even when no Gold snapshot covers it.
- **Gold** is a small star: facts for port calls, stays and voyages with vessel, port and source dimensions. It has no fixed end. The vessel dimension keeps one row per version (a new name or flag makes a new row), and facts point at the version that applied at the time. Every key is a hash of the same kind. Gold is written weekly as a dated Parquet snapshot, which is also its backup. Full columns: [docs/DATA_MODEL.md](docs/DATA_MODEL.md).
- A removal request names a vessel by MMSI or IMO and a period. Positions and derived records inside the period are deleted, in Gold and in the stored snapshots; there are no tombstones. Anonymous weekly counts per port are kept only for groups of at least five vessels. The register keeps the decision; the requester's contact data is kept for three years.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/gold-star-brief-dark.svg">
  <img alt="Gold star, key columns" src="docs/diagrams/gold-star-brief.svg">
</picture>

- The Silver and Gold job (`SILVER_GOLD_ENABLED`) runs in production since 2026-12-16, after the privacy notice described it; see [docs/SILVER_GOLD_RUNBOOK.md](docs/SILVER_GOLD_RUNBOOK.md).

## How it is built with AI agents

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/ai-workflow-dark.svg">
  <img alt="How it is built with AI agents" src="docs/diagrams/ai-workflow.svg">
</picture>

- [`AGENTS.md`](AGENTS.md) holds the written rules: locked stack, one phase at a time, no silent mocks in production paths, single-writer database rule, secrets only from the environment, and a strict emissions boundary.
- [`PROJECT_SPEC.md`](PROJECT_SPEC.md) and the frozen interface [`CONTRACT_CARBON_AGENTS.md`](CONTRACT_CARBON_AGENTS.md) define what is built and what must not change.
- [`PROGRESS.md`](PROGRESS.md) records, per phase, the files changed, the verification output and the known limits. [`docs/progress/`](docs/progress) keeps the earlier phase reports.
- Gate: `make test` (backend tests, lint, frontend typecheck, build and tests) and GitHub CI with a secret scan on every push. Commits made with an assistant carry a `Co-Authored-By` trailer.
- Human decisions stay with the maintainer: licences, privacy rules, retention, scope and every release.

## Local quickstart

Install Python 3.12+, `uv`, and Node.js 22.12+. From the repository root:

```sh
cp .env.example .env
cd frontend && npm ci && cd ..
make test
make dev
```

Open `http://localhost:5173`. The API listens on port 8007 by default. Override the ports with `API_PORT` and `VITE_PORT`, update `CORS_ORIGINS` for the frontend origin, and point `VITE_API_BASE_URL` and `VITE_WS_URL` at the chosen API address. Stop the dev stack with Ctrl+C. The first run may download DuckDB's `spatial` and `httpfs` extensions.

## Live AIS coverage and terms

| Feed | Coverage and access | License and provenance |
| --- | --- | --- |
| Digitraffic | Finland and surrounding Baltic waters. REST and MQTT, no account required. | CC BY 4.0. Credit Fintraffic / digitraffic.fi. [Terms](https://www.digitraffic.fi/en/terms-of-service/) |
| BarentsWatch | Norwegian economic zone and the protection zones near Svalbard and Jan Mayen. Create a BarentsWatch API client, then set `BARENTSWATCH_CLIENT_ID` and `BARENTSWATCH_CLIENT_SECRET` (`BARENTSWATCH_SECRET` also works). `BARENTSWATCH_SECRET_ID` is optional metadata. | Norwegian Licence for Open Government Data (NLOD) allows commercial use with attribution to BarentsWatch and data owner Norwegian Coastal Administration. The open service omits fishing vessels under 15 m and leisure/sailing vessels under 45 m. [Live API](https://developer.barentswatch.no/docs/AIS/live-ais-api/) · [Terms](https://www.barentswatch.no/en/articles/api-terms-and-conditions/) |
| Open Waters | Global receiver network with uneven terrestrial coverage. Set `OPENWATERS_API_KEY` to connect. | Personal use by default. Set `OPENWATERS_TIER=commercial` only with commercial entitlement. Voyage provenance tracks the configured tier. [API and limits](https://openwaters.io/api/ais/) |

Leave `OPENWATERS_BBOX` empty to use `OPENWATERS_PRESET=global_ports_non_nordic`. Its 60 two-by-two-degree boxes use 240 square degrees and cover selected port approaches across seven regions, outside Finland and Norway. See the [complete preset](backend/app/ingestion/presets.py). Dover, Felixstowe and London share a box, as do Gibraltar and Tangier Med. Port Said shares a box with the southern Suez Canal. Jeddah and Bab el-Mandeb have their own boxes. Jebel Ali and Buenos Aires take precedence over Hormuz and Montevideo. Cartagena and Callao are each covered.

`OPENWATERS_PRESET=global_ports_wide` is built for port calls. It has 140 boxes and 399.3825 square degrees. Each box holds one port or a cluster of neighbouring ports, with the outer anchorage and about half a degree of approach on every side. It covers only ports that Open Waters receivers hear, including Spain's main ports, the Canary Islands, Salvador and Aratu. It leaves out waters that Digitraffic and BarentsWatch already cover live.

A single explicit box uses `[[south,west],[north,east]]`. Multiple boxes use `[[south,west,north,east], ...]` and match if a report falls within any box. Open Waters sends a welcome frame with the token's role and limits on every connection. The app logs the role, the feeder flag and the limits, never the token or its subject, and refuses boxes whose summed area exceeds the stated `area`. An absent `area` means unlimited. If no welcome arrives, the personal tier falls back to 400. When events reach the stated per-second `rate`, where Open Waters thins the stream, the app logs a warning at most once a minute. `OPENWATERS_STREAMS=2` shares the boxes over two connections with the same token. Each connection has its own rate limit. Preset boxes are balanced by measured message share, explicit boxes by area. The app never opens more connections than the welcome's `conns`, and it keeps all streams together within the `area` claim, since Open Waters does not say whether area counts per connection. A report heard on two streams is ingested once. `/api/health` lists each stream under `openwaters_streams` with its msg/s, rate limit, capped seconds, `thinned` flag, boxes and area. A nonempty `OPENWATERS_WATCHLIST` subscribes by MMSI instead. Set `BARENTSWATCH_ENABLE=false` to turn off BarentsWatch.

Open Waters box and MMSI quotas depend on the token, and some commercial plans support MMSI watchlists only. BarentsWatch's open API limits history to 14 days. Its terms ask operators to contact BarentsWatch before high-traffic use, which can incur handling fees. [Open Waters limits](https://openwaters.io/api/ais/#limits) · [BarentsWatch live API](https://developer.barentswatch.no/docs/AIS/live-ais-api/) · [BarentsWatch terms](https://www.barentswatch.no/en/articles/api-terms-and-conditions/)

## Reference data and maintenance

- Download **UpdatedPub150.csv** from the NGA World Port Index Pub. 150 download options and save it under `data/`. Download the UNECE UN/LOCODE production release and extract its CSV. [NGA World Port Index](https://msi.nga.mil/Publications/WPI) · [UNECE UN/LOCODE releases](https://unlocode.unece.org/publications/)
- Seed the registry with `make seed-ports WPI_FILE=data/UpdatedPub150.csv UNLOCODE_FILE=data/locode.csv`. For UNECE archives split into parts, pass the extracted CSVs together to `uv run python -m app.ingestion.ports_seeder --write --wpi-file ../data/UpdatedPub150.csv --locode ../data/part1.csv ../data/part2.csv ../data/part3.csv` from `backend/`.
- In the THETIS-MRV public emissions report, select a reporting year and download the annual public XLSX workbook. Run `make import-mrv MRV_FILE=data/mrv-report.xlsx MRV_YEAR=2025` with that workbook's reporting year. [EMSA THETIS-MRV](https://www.emsa.europa.eu/thetis-mrv.html) · [Public emissions report](https://mrv.emsa.europa.eu/#public/emission-report)
- Run `make flush-lake` once to export completed AIS hours, reference and event tables, and the latest snapshot. Run it while the backend is stopped so it can acquire the local DuckDB writer lock.
- Run `make replay REPLAY_FILE=data/sample.csv SPEED=60` for a DMA CSV or NOAA GeoParquet extract.
- Run `make smoke-live` to check configured credentials. It validates the Open Waters subscription and WebSocket acknowledgement, requests a BarentsWatch OAuth token, and writes, reads, and deletes a unique `_healthcheck/<run>/_healthcheck.parquet` object on R2. If cleanup fails, check that prefix in R2. Output is limited to configuration and check statuses.

## Cloudflare R2

1. Create a Standard storage bucket. Issue an Object Read & Write token scoped to that bucket, and configure `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET` on the backend. For an EU-jurisdiction bucket, set `R2_ENDPOINT_URL=https://<ACCOUNT_ID>.eu.r2.cloudflarestorage.com`. Leaving credentials unset selects local storage under `data/lake/`. [R2 authentication and endpoints](https://developers.cloudflare.com/r2/api/tokens/)
2. Under **R2 → bucket → Settings → Object Lifecycle Rules**, add an Infrequent Access transition after **30 days** for object keys with prefix **`ais/`**. Keep the bucket's default storage class Standard so `reference/`, `events/`, and `live/` stay there. [R2 lifecycle rules](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)
3. For browser fallback, serve only `live/latest_snapshot.json` through a read-only HTTPS origin, for example a Worker with an R2 binding and a single allowed path. Return CORS headers allowing the Pages origin. Use `VITE_R2_PUBLIC_URL` for that origin. Keep the lake private and enable browser access only when the snapshot's source licenses permit it. The snapshot can contain personal-tier observations, and access to a public R2 bucket exposes all its objects. [R2 public buckets](https://developers.cloudflare.com/r2/buckets/public-buckets/) · [R2 CORS](https://developers.cloudflare.com/r2/buckets/cors/)

## Cloudflare Pages and Access

1. Run FastAPI on a separate host behind HTTPS and WSS. Configure `CORS_ORIGINS` with the Pages domain and use `CORS_ORIGIN_REGEX` for any allowed preview origins.
2. In Pages, use `frontend` as the root, `npm run build` as the build command, and `dist` as the output directory. Set `VITE_API_BASE_URL`, `VITE_WS_URL` and optionally `VITE_R2_PUBLIC_URL` at build time. For a Direct Upload project, authenticate Wrangler for the intended Cloudflare account and run `make deploy-pages`. Treat every `VITE_*` value as public. [Pages Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/)
   For the included Pages proxy, point both frontend URLs at the public map origin (HTTPS for `VITE_API_BASE_URL` and WSS with `/ws/live` for `VITE_WS_URL`). In the Pages deployment environment, set `API_ORIGIN` to the separate HTTPS FastAPI origin and store the Access service token as `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` secrets. Use a Service Auth policy on the API origin. [Pages Functions bindings](https://developers.cloudflare.com/pages/functions/bindings/)

3. For private access, put the app's custom domain behind Cloudflare Access with an interactive login policy. Route `/api/*` and `/ws/live` through the same authenticated origin to FastAPI using a reverse proxy that supports upgrades. Serve the Pages assets on the remaining routes, and use that origin in both frontend endpoint settings so browser requests use the same session. Configure separate preview access as needed. [Pages and Access](https://developers.cloudflare.com/pages/platform/known-issues/)
4. For a machine client of the voyage data, add an Access **Service Auth** policy on the API covering the required voyage routes. Store the service token server-side in that client. Send it in `CF-Access-Client-Id` and `CF-Access-Client-Secret` to `/api/voyages/context`. Direct R2 reads use separate object credentials and must apply `WHERE commercial_safe IS TRUE`. [Cloudflare Access service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/)

When the live API or WebSocket is unavailable, the map can show the last exported vessel positions as **Snapshot Mode (R2)**. Vessel details, port data, and replay still depend on the API. **Retry Live** reconnects immediately.

## Privacy filter, MMSI blocklist and retention

SeaLaneLog holds no personal data. One filter (`backend/app/privacy.py`, applied inside `LiveStore`) runs on every intake path (Digitraffic MQTT and REST, BarentsWatch, Open Waters, replay) before anything reaches the hot buffer, the lake, the WebSocket stream or the API:

- Class B transponders are dropped (AIS messages 18, 19 and 24; BarentsWatch `messageType` 18/19). Digitraffic carries no class flag, so a Digitraffic vessel is treated as Class B once any other feed has shown it to be.
- Military (35), sailing (36) and leisure (37) ship types are dropped, plus non-vessel MMSIs (aids to navigation, SAR, beacons). These are the `historical_backfill.py` rules.
- A vessel with no ship type yet is held in memory only, out of the API and every store, until static data shows it is not excluded.
- Drops are counted per rule in `/api/health` under `privacy_dropped`. MMSIs are never logged.

Removal requests: `make block-mmsi MMSI=123456789 REASON="owner request" SOURCE=email` records the MMSI in `mmsi_blocklist`, drops it at ingestion, hides it from every API response and lake export, and deletes its stored rows. `make purge-blocklist` removes any stored rows of all blocklisted MMSIs from every table and rewrites raw lake partitions that still hold them. While the API runs it owns the database, so both commands queue a request in `BLOCKLIST_SPOOL_DIR` (default `data/blocklist_spool`) that the service applies within a minute. There is no HTTP endpoint for this. `deploy/systemd/sealanelog-purge.timer` runs the purge monthly.

Retention: the hot buffer keeps 48 hours. The lake flusher deletes raw `ais/dt=…` partitions older than `LAKE_RETENTION_DAYS` (default 30) and their `lake_watermarks`, using signed S3 requests with the R2 credentials already configured (DuckDB cannot delete objects). Hot buffer rows are still pruned only after their hourly partition has been flushed.

Daily compaction: once every position of a UTC day has left the 48-hour hot buffer, the API re-files that day's hourly files as one `ais/dt=YYYY-MM-DD/day.parquet`, sorted by MMSI then time, ZSTD, 122,880-row groups. A pass runs every `LAKE_COMPACTION_INTERVAL_MIN` (30), so a day is compacted shortly after UTC midnight two days after it ends. Nothing in the rows changes: the daily file is checked against the hourly files (row count, a hash of every row, first and last time) before one transaction records it in `lake_watermarks` (`ais_daily/dt=…`) and retires the hourly watermarks. Readers take their files from the watermarks of their own snapshot, so every day is read exactly once, from the daily file or from its hourly files. Retired hourly files are deleted an hour later. Late positions for a compacted day are added to its daily file. Retention and the blocklist purge cover daily files too. A 30-day read touches 30 daily files instead of 720 hourly ones; the benchmark is in [benchmarks/README.md](benchmarks/README.md). DuckDB runs with `DUCKDB_THREADS` (4) and `DUCKDB_MEMORY_LIMIT` (2GB, spilling to `DUCKDB_TEMP_DIRECTORY`, at most `DUCKDB_MAX_TEMP_DIRECTORY_SIZE` 5GB); the compaction has its own instance (`LAKE_COMPACTION_THREADS` 2, `LAKE_COMPACTION_MEMORY_LIMIT` 1GB, spill cap 2GB, nice 10) and never runs while the Silver/Gold job does and pauses below `LAKE_COMPACTION_MIN_AVAILABLE_GB` (4) of free memory. As a second layer you can add an R2 lifecycle rule in the Cloudflare dashboard: **R2 → bucket → Settings → Object lifecycle rules → Add rule**, prefix `ais/`, action *Delete objects* after 31 days. The in-app prune keeps the `lake_watermarks` table in step, so keep the rule at or above `LAKE_RETENTION_DAYS`.

## Data sources and attribution

SeaLaneLog is built on openly published data. The same list, with the same credit text, is on the app's About page (`/about#sources`). Please follow each provider's terms if you reuse what you see here.

| Source | Used for | Licence and credit |
| --- | --- | --- |
| [Fintraffic / Digitraffic](https://www.digitraffic.fi/en/terms-of-service/) | Live AIS positions in Finnish and surrounding Baltic waters. | CC BY 4.0. Source: Fintraffic / digitraffic.fi. |
| [BarentsWatch / Norwegian Coastal Administration](https://developer.barentswatch.no/docs/AIS/live-ais-api/) | Live AIS positions in the Norwegian economic zone and around Svalbard and Jan Mayen. The open service leaves out fishing vessels under 15 m and leisure vessels under 45 m. | Norwegian Licence for Open Government Data (NLOD). Data delivered by BarentsWatch, data owner the Norwegian Coastal Administration. |
| [Kystverket / BarentsWatch Historic AIS](https://developer.barentswatch.no/docs/AIS/historic-ais-api) | Historic AIS from 1 December 2026 near Norwegian ports, used only to derive earlier port calls. The raw positions are not stored. | NLOD 2.0. Contains data from the Norwegian Coastal Administration (Kystverket), delivered by BarentsWatch. The data was processed to derive port calls. |
| [Danish Maritime Authority AIS data](https://www.dma.dk/safety-at-sea/navigational-information/ais-data) | Daily AIS files for Danish waters from 1 December 2026, used only to derive earlier port calls. The raw positions are not stored. Class B transponders, leisure craft and military vessels are left out. | Contains data from the Danish Maritime Authority that is used in accordance with the conditions for the use of Danish public data. |
| [Hong Kong Marine Department vessel arrivals and departures](https://data.gov.hk/en-data/dataset/hk-md-mardep-vessel-arrivals-and-departures) | Port calls at Hong Kong from 1 December 2026 (actual arrival and departure times, polled every 20 minutes). Vessels are matched by IMO number or call sign to ships already tracked; agent names are not stored. A call detected from AIS takes precedence. | Source: Marine Department, The Government of the Hong Kong Special Administrative Region, via DATA.GOV.HK. The Government of the HKSAR owns the intellectual property rights in the data. Used under the DATA.GOV.HK Terms and Conditions of Use. |
| [Open Waters](https://openwaters.io/api/ais/) | AIS positions from a global receiver network, used for selected port approaches outside Finland and Norway. Coverage is uneven. | Used under the Open Waters API terms and limits. |
| [NGA World Port Index](https://msi.nga.mil/Publications/WPI) | Port locations and names for the port registry. | Publication 150 of the U.S. National Geospatial-Intelligence Agency. |
| [UNECE UN/LOCODE](https://unlocode.unece.org/) | Standard port and location codes. | Published by UNECE; see the terms on the UN/LOCODE site. |
| [EMSA THETIS-MRV](https://mrv.emsa.europa.eu/#public/emission-report) | Verified annual CO₂ reports of large ships calling at EU/EEA ports, used to calibrate emission estimates. | Public annual report of the European Maritime Safety Agency (EMSA). |
| [OpenSanctions](https://www.opensanctions.org/licensing/) | Sanctions flag on vessels. The backend downloads the OpenSanctions maritime vessel list once a day and matches IMO and MMSI numbers. A matching vessel gets a Sanctioned badge in its vessel panel, and the names of the sanctions lists it appears on (for example us_ofac_sdn, eu_sanctions_map) are stored with it. No names of people or companies are taken from the dataset. | CC BY-NC 4.0 (non-commercial). Data from OpenSanctions.org, https://www.opensanctions.org/, licensed CC BY-NC 4.0. |
| [OpenFreeMap / OpenStreetMap](https://openfreemap.org/) | Navy and Chart basemaps. | © OpenStreetMap contributors (ODbL). Tiles by OpenFreeMap. |
| [GEBCO](https://www.gebco.net/) | Bathymetry (sea depth) shading on the Chart basemap. | © GEBCO. See gebco.net for terms of use. |
| [OpenSeaMap](https://www.openseamap.org/) | Seamark overlay (buoys, beacons, lights). | © OpenSeaMap contributors. |
| [EOX Sentinel-2 cloudless](https://s2maps.eu/) | Satellite basemap. | Sentinel-2 cloudless by EOX, CC BY-NC-SA 4.0 (non-commercial, share-alike). Contains modified Copernicus Sentinel data. |
| [searoute-py / Eurostat SeaRoute / ORNL](https://github.com/genthalili/searoute-py) | Maritime network for estimating the sea route of a finished leg where AIS positions are missing. Only the estimated route is drawn and measured; the network itself is not published. | searoute-py by Gent Halili, Apache 2.0. Network based on Oak Ridge National Laboratory CTA Transportation Network Group, Global Shipping Lane Network, World, 2000, enriched by Eurostat SeaRoute (EUPL 1.2) and extended by searoute-py. |
| [GSHHG / roaring-landmask](https://www.soest.hawaii.edu/pwessel/gshhg/) | Land checks on direct joins and on every part of an estimated sea route outside listed canals, rivers and straits. | GSHHG by Wessel and Smith (J. Geophys. Res. 101, 8741-8743, 1996), GNU LGPL 3.0, read through roaring-landmask (MIT). |
| Kiel Canal line | Route of the Kiel Canal, which the sea-lane network lacks, derived from Open Waters AIS positions in the canal. | Contains data from Open Waters, ODbL 1.0; non-commercial use only. |
| Canal and strait size limits | Closing the Kiel and Corinth canals, the Menai Strait, Suez and Panama to estimated routes of ships too large for them. | Size limits of the Kiel Canal (WSV: 235 m length, 32.5 m beam, 9.5 m draught), Corinth Canal (Corinth Canal S.A. 2026: 22.5 m beam, 6.5 m draught), Menai Strait (estimated, no published limit: Caernarfon's accepted size in the UK Ports Directory, 75 m and 3.0 m), Suez Canal (Suez Canal Authority: 20.1 m draught) and Panama Canal (Autoridad del Canal de Panamá, Neopanamax locks: 366 m, 51.25 m, 15.2 m). |

The full list with retrieval notes is in [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). The source is free to read, run, modify and share for noncommercial purposes; commercial use needs written permission (contact@leosforge.xyz). Forks must keep the required notice in `LICENSE`.

The licence covers the code only. Data and dependencies keep their own licences (see [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md)); in particular OpenSanctions data (CC BY-NC) and the EOX Sentinel-2 basemap (CC BY-NC-SA) are noncommercial.

## Versions

Releases follow [docs/RELEASING.md](docs/RELEASING.md) (what raises a major, minor or patch version); changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Contributing and security

Issues are welcome; pull requests may not be merged. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to write an issue, and [SECURITY.md](SECURITY.md) to report a security problem.
