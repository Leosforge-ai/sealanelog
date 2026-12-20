# PROJECT_SPEC.md — SeaLaneLog (Free Maritime AIS, Port Call, Recognition & TTW Emissions Platform)

## 1. System Architecture

```text
[Live & Batch Data Sources]
  ├─ Digitraffic MQTT/REST (Finland/Baltic — Zero Auth, Phase 1 default)
  ├─ Open Waters AIS WebSocket (/v1/stream — Global terrestrial, free token)
  ├─ Historical Replay (Danish Maritime Authority CSV / NOAA GeoParquet)
  ├─ Port Seeders (NGA World Port Index Pub 150 CSV + UNECE UN/LOCODE CSV)
  ├─ Enrichment (OpenSanctions Maritime CSV)
  └─ Emissions Ground Truth (EU THETIS-MRV Annual .xlsx + EPA Emission Factor CSVs)
          │
          ▼
[backend/app/ingestion/ & engines/] (Async Workers)
  ├─ Normalizer (Unified AISPosition + VesselStatic schemas)
  ├─ In-Memory Live State Store (latest state per MMSI + 24h ring buffer)
  ├─ Port-Call & Voyage Builder (Geofence + SOG + Dwell -> Port Calls -> Voyages)
  ├─ Recognition & Anomaly Engine (AIS Type/MID/GLEC-class/Spoofing/Dark-Gap + ONNX CV)
  ├─ 2-Layer TTW Emissions Engine (EU THETIS-MRV ground truth + Live AIS physics)
  └─ Single-Writer Batch Queue (flushes every 5s to Hot Buffer)
          │
          ▼
[Local Embedded DuckDB Hot Buffer (`data/hot_buffer.duckdb`)]
  ├─ Keeps last 48h of live AIS + latest state + active reference tables
  └─ Periodic Lake Flusher (`lake_flusher.py`) via DuckDB `httpfs`
          │
          ▼  (ZSTD Hive-Partitioned Parquet — fallback: local `data/lake/`)
[Cloudflare R2 Parquet Lake (`r2://<R2_BUCKET>/`)]
  ├─ reference/{ports,vessels,thetis_mrv}.parquet
  ├─ ais/dt=YYYY-MM-DD/hour=HH.parquet   (days still in, or just out of, the hot buffer)
  ├─ ais/dt=YYYY-MM-DD/day.parquet       (compacted days: sorted by mmsi, ts; 122,880-row groups)
  ├─ events/{port_calls,voyages}.parquet   <── Direct zero-egress read for GLEC Carbon Agents
  └─ live/latest_snapshot.json             <── Optional read-only fallback when backend is offline
          │
          ▼
[FastAPI + WebSocket Server] (`backend/app/api/`)
  ├─ UI REST:    /api/vessels, /api/ports, /api/port-calls, /api/anomalies, /api/recognize
  ├─ Agent REST: /api/voyages, /api/voyages/context  <── Tool API for downstream GLEC Carbon Agents
  └─ Live WS:    /ws/live (viewport-filtered 1Hz delta broadcasts)
          │
          ▼
[Cloudflare Pages Static Frontend (`frontend/dist/`)]
  ├─ React + MapLibre GL + Deck.gl + Carto Dark Matter + OpenSeaMap seamarks
  └─ Connects to VITE_API_BASE_URL / VITE_WS_URL (or falls back to VITE_R2_PUBLIC_URL snapshot)
```

---

## 2. Repository Directory Structure

```text
maritime-tracker/
├── AGENTS.md
├── PROJECT_SPEC.md
├── PROGRESS.md
├── .env.example
├── Makefile
├── data/                         # Gitignored local hot_buffer.duckdb, local lake/, raw CSVs/XLSX
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py               # FastAPI lifespan (workers + DB writer + lake flusher + CORS)
│   │   ├── config.py             # pydantic-settings (.env: R2, feeds, CORS, retention)
│   │   ├── schemas.py            # Canonical Pydantic models
│   │   ├── db/
│   │   │   ├── connection.py     # Local DuckDB connector + spatial/httpfs + R2 secret setup
│   │   │   ├── migrations.sql    # Full DDL schema (incl. lake_watermarks)
│   │   │   ├── writer.py         # Single-writer batched queue
│   │   │   └── lake_flusher.py   # Hourly R2/local Parquet flusher + safe retention pruning
│   │   ├── state/
│   │   │   └── live_store.py     # In-memory MMSI state + viewport bbox filter
│   │   ├── ingestion/
│   │   │   ├── digitraffic.py    # Live MQTT + REST bootstrap (zero auth)
│   │   │   ├── openwaters.py     # Open Waters AIS WebSocket client
│   │   │   ├── ports_seeder.py   # NGA WPI + UN/LOCODE loader & joiner
│   │   │   ├── enrichment.py     # OpenSanctions CSV sync
│   │   │   ├── thetis_mrv.py     # EU THETIS-MRV .xlsx loader (Phase 6)
│   │   │   └── replay.py         # DMA CSV / NOAA GeoParquet historical replayer
│   │   ├── engines/
│   │   │   ├── port_calls.py     # Real-time geofence port-call state machine
│   │   │   ├── voyages.py        # Port-to-port voyage assembler (Phase 6)
│   │   │   ├── emissions.py      # 2-layer TTW emissions engine + EPA constants (Phase 6)
│   │   │   ├── mid_table.py      # ITU MMSI MID -> ISO-2 country lookup
│   │   │   ├── recognition.py    # Vessel classification, GLEC sub-class, anomaly detection
│   │   │   └── cv_classifier.py  # Optional ONNX image classifier (SeaShips 6 classes)
│   │   └── api/
│   │       ├── routes_vessels.py
│   │       ├── routes_ports.py
│   │       ├── routes_events.py
│   │       ├── routes_recognize.py
│   │       ├── routes_voyages.py # Voyages & carbon-agent context bridge (Phase 6)
│   │       └── ws_live.py
│   └── tests/
│       ├── test_schema.py
│       ├── test_port_calls.py
│       ├── test_lake_flusher.py
│       ├── test_recognition.py
│       ├── test_emissions_voyages.py
│       └── test_api.py
└── frontend/
    ├── package.json
    ├── vite.config.ts
    ├── wrangler.toml             # Cloudflare Pages static deploy config
    ├── index.html
    ├── public/
    │   └── _redirects            # Cloudflare Pages SPA fallback (`/* /index.html 200`)
    └── src/
        ├── App.tsx
        ├── config.ts             # VITE_API_BASE_URL, VITE_WS_URL, VITE_R2_PUBLIC_URL
        ├── types/maritime.ts
        ├── hooks/useLiveVessels.ts
        ├── components/
        │   ├── MaritimeMap.tsx       # MapLibre + Deck.gl + OpenSeaMap
        │   ├── VesselDrawer.tsx      # Specs, Port Calls, Anomalies, Emissions tab
        │   ├── SearchBar.tsx         # Instant search by MMSI, IMO, Name, Port
        │   ├── LayerControls.tsx     # Ship types, seamarks, ports, anomalies
        │   ├── RecognitionModal.tsx  # Upload vessel photo -> class + confidence
        │   └── ReplayBar.tsx         # Historical time scrubber
        └── utils/shipColors.ts
```

---

## 3. Canonical Database Schema (`backend/app/db/migrations.sql`)

Initialize local DuckDB (`data/hot_buffer.duckdb`) with `INSTALL spatial; LOAD spatial;` and `INSTALL httpfs; LOAD httpfs;`.

```sql
-- 1. Unified Global Port Registry (NGA World Port Index + UN/LOCODE)
CREATE TABLE IF NOT EXISTS ports (
    port_id            VARCHAR PRIMARY KEY,  -- e.g. 'UN:NLRTM' or 'WPI:31140'
    unlocode           VARCHAR,              -- 5-char UN/LOCODE (nullable if WPI-only)
    wpi_number         INTEGER,              -- NGA Pub 150 index number
    name               VARCHAR NOT NULL,
    country_code       VARCHAR(2) NOT NULL,
    latitude           DOUBLE NOT NULL,
    longitude          DOUBLE NOT NULL,
    harbor_size        VARCHAR,              -- L/M/S/V from WPI
    harbor_type        VARCHAR,
    max_vessel_draft_m DOUBLE,
    geofence_radius_m  DOUBLE DEFAULT 5000.0,
    source             VARCHAR NOT NULL,     -- 'WPI+UNLOCODE', 'WPI', 'UNLOCODE'
    updated_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Master Vessel Registry (Bootstrapped from AIS Type 5/24 + Enriched)
CREATE TABLE IF NOT EXISTS vessels (
    mmsi               BIGINT PRIMARY KEY,
    imo                BIGINT,
    name               VARCHAR,
    callsign           VARCHAR,
    flag_iso2          VARCHAR(2),           -- Derived from MMSI MID or registry
    ais_ship_type      INTEGER,              -- Raw AIS 0-99 code
    vessel_category    VARCHAR,              -- Cargo, Tanker, Passenger, Fishing, Tug, Pleasure, HighSpeed, Military, Other
    glec_vessel_class  VARCHAR,              -- e.g. 'container_gt_8000_teu', 'bulk_carrier', 'tanker', 'roro', 'general_cargo'
    length_m           DOUBLE,
    beam_m             DOUBLE,
    draught_m          DOUBLE,
    gross_tonnage      INTEGER,
    owner_name         VARCHAR,
    sanctioned         BOOLEAN DEFAULT FALSE,
    sanction_datasets  VARCHAR,              -- Comma-separated OpenSanctions dataset IDs
    data_sources       VARCHAR,              -- e.g. 'AIS,OPENSANCTIONS,THETIS_MRV'
    first_seen_at      TIMESTAMP,
    last_updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. Hot-Buffer Time-Series AIS Positions (Retained locally for HOT_BUFFER_RETENTION_HOURS, flushed hourly to Parquet)
CREATE TABLE IF NOT EXISTS ais_positions (
    mmsi               BIGINT NOT NULL,
    ts                 TIMESTAMP NOT NULL,
    latitude           DOUBLE NOT NULL,
    longitude          DOUBLE NOT NULL,
    sog_knots          DOUBLE,               -- Speed Over Ground
    cog_deg            DOUBLE,               -- Course Over Ground
    heading_deg        DOUBLE,               -- True Heading (0-359; 511 -> NULL)
    nav_status         INTEGER,              -- 0=Underway, 1=At anchor, 5=Moored, etc.
    destination        VARCHAR,
    eta_raw            VARCHAR,
    source             VARCHAR NOT NULL      -- 'digitraffic', 'openwaters_personal', 'openwaters_commercial', etc.
);

-- 4. Latest Snapshot per Vessel (Fast startup hydration)
CREATE TABLE IF NOT EXISTS vessel_latest_state (
    mmsi               BIGINT PRIMARY KEY,
    ts                 TIMESTAMP NOT NULL,
    latitude           DOUBLE NOT NULL,
    longitude          DOUBLE NOT NULL,
    sog_knots          DOUBLE,
    cog_deg            DOUBLE,
    heading_deg        DOUBLE,
    nav_status         INTEGER,
    destination        VARCHAR,
    current_port_id    VARCHAR,
    port_state         VARCHAR DEFAULT 'UNDERWAY', -- UNDERWAY, APPROACHING, BERTHED
    live_ttw_kg_co2_hr DOUBLE,               -- Live estimated TTW CO2 burn rate
    live_ttw_kg_co2_nm DOUBLE,               -- Live estimated TTW CO2 per nautical mile
    emissions_basis    VARCHAR,              -- 'MRV_CALIBRATED' or 'AIS_PHYSICS'
    source             VARCHAR NOT NULL
);

-- 5. Detected & Imported Port Calls
CREATE TABLE IF NOT EXISTS port_calls (
    call_id            VARCHAR PRIMARY KEY,
    mmsi               BIGINT NOT NULL,
    imo                BIGINT,
    port_id            VARCHAR NOT NULL,
    arrival_ts         TIMESTAMP NOT NULL,
    departure_ts       TIMESTAMP,            -- NULL if currently berthed
    dwell_hours        DOUBLE,
    detection_source   VARCHAR NOT NULL,     -- 'LOCAL_GEOFENCE', 'DIGITRAFFIC'
    confidence         DOUBLE DEFAULT 1.0
);

-- 6. Recognition & Anomaly Events
CREATE TABLE IF NOT EXISTS vessel_anomalies (
    event_id           VARCHAR PRIMARY KEY,
    mmsi               BIGINT NOT NULL,
    event_type         VARCHAR NOT NULL,     -- 'AIS_DARK_GAP', 'IMPOSSIBLE_SPEED', 'SPOOF_JUMP', 'SANCTIONED_MATCH', 'IDENTITY_MISMATCH'
    severity           VARCHAR NOT NULL,     -- 'LOW', 'MEDIUM', 'HIGH'
    detected_ts        TIMESTAMP NOT NULL,
    latitude           DOUBLE,
    longitude          DOUBLE,
    details_json       VARCHAR
);

-- 7. Verified Annual Emissions (EU THETIS-MRV Ground Truth — TTW Only)
CREATE TABLE IF NOT EXISTS vessel_emissions_mrv (
    imo                            BIGINT NOT NULL,
    reporting_year                 INTEGER NOT NULL,
    mrv_ship_type                  VARCHAR,
    technical_efficiency_raw       VARCHAR,
    total_fuel_tonnes              DOUBLE,
    total_co2_tonnes               DOUBLE,
    total_ch4_tonnes               DOUBLE,       -- Available from 2024+
    total_n2o_tonnes               DOUBLE,       -- Available from 2024+
    total_co2eq_tonnes             DOUBLE,       -- TTW CO2eq reported in THETIS-MRV
    ets_scope_co2eq_tonnes         DOUBLE,       -- EU ETS scope emissions
    ttw_kg_co2_per_nm              DOUBLE,       -- Average CO2 emissions per distance
    ttw_g_co2_per_transport_work   DOUBLE,       -- Mass or TEU transport work intensity
    transport_work_unit            VARCHAR,      -- 'g_co2_per_m_tonnes_nm' | 'g_co2_per_teu_nm' | 'other'
    time_spent_at_sea_hours        DOUBLE,
    source_file                    VARCHAR,
    ingested_at                    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (imo, reporting_year)
);

-- 8. Port-to-Port Voyages (Transport Chain Elements for Downstream Carbon Agents)
CREATE TABLE IF NOT EXISTS voyages (
    voyage_id                      VARCHAR PRIMARY KEY,
    mmsi                           BIGINT NOT NULL,
    imo                            BIGINT,
    origin_port_id                 VARCHAR NOT NULL,
    origin_unlocode                VARCHAR,
    dest_port_id                   VARCHAR NOT NULL,
    dest_unlocode                  VARCHAR,
    departure_ts                   TIMESTAMP NOT NULL,
    arrival_ts                     TIMESTAMP NOT NULL,
    actual_sailed_km               DOUBLE NOT NULL,
    actual_sailed_nm               DOUBLE NOT NULL,
    avg_sog_knots                  DOUBLE,
    ais_position_count             INTEGER,
    ais_coverage_pct               DOUBLE,       -- Fraction of expected hourly pings observed (0.0-1.0)
    estimated_voyage_ttw_t_co2     DOUBLE,       -- Total TTW tonnes CO2 for this leg
    ttw_kg_co2_per_nm              DOUBLE,       -- Effective leg TTW intensity
    intensity_source               VARCHAR NOT NULL, -- 'EU_THETIS_MRV' | 'AIS_PHYSICS'
    mrv_reporting_year             INTEGER,      -- NULL if pure AIS_PHYSICS
    boundary                       VARCHAR DEFAULT 'TTW',
    commercial_safe                BOOLEAN DEFAULT FALSE,
    created_at                     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 9. Parquet Lake Flush Watermarks (Guarantees Idempotent R2 Exports & Safe Hot-Buffer Pruning)
CREATE TABLE IF NOT EXISTS lake_watermarks (
    dataset            VARCHAR PRIMARY KEY,  -- e.g. 'ais_positions', 'vessels', 'ports', 'voyages'
    last_flushed_ts    TIMESTAMP NOT NULL,
    last_flush_uri     VARCHAR NOT NULL,
    row_count          BIGINT DEFAULT 0,
    updated_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 4. Data Source Connectors & Storage Contracts

### 4.1 Digitraffic Marine (Phase 1 Default — Zero Auth)
- **Initial Snapshot Bootstrap (on startup):**
  - `GET https://meri.digitraffic.fi/api/ais/v1/locations` (GeoJSON FeatureCollection of live vessels)
  - `GET https://meri.digitraffic.fi/api/ais/v1/vessels` (Static metadata array: MMSI, IMO, name, callSign, shipType, dimensions)
  - Require header `Accept-Encoding: gzip` and `Digitraffic-User: Sealanelog/1.0`.
- **Live Streaming:**
  - MQTT over WebSocket: `wss://meri.digitraffic.fi:443/mqtt`
  - Subscribe topics: `vessels-v2/+/location` and `vessels-v2/+/metadata`
  - Map `lat`, `lon`, `sog`, `cog`, `heading`, `navStat`, `timestampExternal` to canonical `AISPosition`.

### 4.2 Open Waters AIS (Phase 4 — Personal and Commercial Tiers)
- **Env Var:** `OPENWATERS_API_KEY` (if unset, log warning and skip cleanly without crashing).
- **WebSocket Endpoint:** `wss://api.openwaters.io/v1/stream` (configurable URL in `config.py`).
- **License Tag:** `OPENWATERS_TIER` defaults to `personal`. Set `commercial` with a commercial subscription. Both position and static ingestion record the corresponding canonical source.
- **Subscription Filter:** Bounding box array from `OPENWATERS_BBOX` env var (default European waters `[[35.0, -12.0], [66.0, 32.0]]`) OR explicit MMSI watchlist.
- **Handling:** Parse position reports (Messages 1, 2, 3, 18, 19) into `AISPosition` and static reports (Messages 5, 24) into `vessels` upserts.

### 4.3 Port Database Seeder (`ports_seeder.py`)
- **Primary Sources:**
  1. NGA World Port Index CSV (`https://msi.nga.mil/Publications/WPI` — support direct URL download + local file `data/UpdatedPub150.csv` fallback).
  2. UNECE UN/LOCODE CSV (filter rows where `Function` contains `1` for seaport and coordinates are non-empty).
- **Deduplication / Join Rule:**
  - Match WPI records to UN/LOCODE records if exact `country_code` matches AND Haversine distance is under 15 km AND normalized name similarity exceeds 0.75.
  - Set `geofence_radius_m` by WPI `harbor_size`: `L -> 8000`, `M -> 5000`, `S -> 3000`, `V/NULL -> 2000`.

### 4.4 Enrichment Connectors (`enrichment.py`)
- **OpenSanctions Maritime:** Download bulk targets CSV (`maritime` / `sanctions` entities with `imoNumber` or `mmsi`), match against `vessels.imo` / `vessels.mmsi`, set `sanctioned = TRUE` and log a `SANCTIONED_MATCH` anomaly for SeaLaneLog UI only.

### 4.5 EU THETIS-MRV Importer (`thetis_mrv.py` — Phase 6)
- **Source:** Official EMSA annual public `.xlsx` spreadsheets (`https://mrv.emsa.europa.eu/#public/emission-report`), loaded via CLI command `uv run python -m app.ingestion.thetis_mrv --file data/2025-v*-EU-MRV-Public-Report.xlsx --year 2025`.
- **Resilient Header Mapping:** Auto-detect the header row containing `IMO Number`, normalize column headers via fuzzy substring matching across 2023/2024/2025 releases, convert `"Division by zero!"` / `"N/A"` strings to `NULL`, upsert into `vessel_emissions_mrv`, and backfill `vessels.glec_vessel_class`.

### 4.6 Historical Replay Engine (`replay.py`)
- Ingest Danish Maritime Authority daily CSVs or NOAA AccessAIS GeoParquet files directly using DuckDB's native `read_csv_auto()` and `read_parquet()`.
- Provide CLI command `uv run python -m app.ingestion.replay --file data/sample.parquet --speed 60` to replay tracks through the live store, port-call detector, voyage builder, and emissions engine.

### 4.7 Cloudflare R2 Parquet Lake Flusher (`db/lake_flusher.py` — Phase 4)
- **Connection Setup (`db/connection.py`):**
  - When `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_BUCKET` are set in `.env`, register an in-memory DuckDB secret on startup:
    ```sql
    CREATE OR REPLACE SECRET r2_lake (
        TYPE r2,
        KEY_ID '<R2_ACCESS_KEY_ID>',
        SECRET '<R2_SECRET_ACCESS_KEY>',
        ACCOUNT_ID '<R2_ACCOUNT_ID>'
    );
    ```
  - Target URI base: `r2://<R2_BUCKET>` when R2 is configured, otherwise local directory `data/lake` (ensuring offline dev/testing works identically).
- **Bucket / Directory Layout:**
  - `ais/dt=YYYY-MM-DD/hour=HH.parquet` — Flushed for every completed UTC hour (`ts < date_trunc('hour', now())`) via:
    `COPY (SELECT * FROM ais_positions WHERE ts >= $start AND ts < $end ORDER BY mmsi, ts) TO '<BASE>/ais/dt=YYYY-MM-DD/hour=HH.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);`
  - `reference/ports.parquet`, `reference/vessels.parquet`, `reference/thetis_mrv.parquet` — Exported on seed/import and hourly.
  - `events/port_calls.parquet`, `events/voyages.parquet` — Exported every `LAKE_FLUSH_INTERVAL_MIN` (default `15` min) so downstream GLEC carbon agents always see fresh voyages.
  - `live/latest_snapshot.json` — Compact JSON snapshot of `vessel_latest_state` joined with `vessels` exported every `SNAPSHOT_INTERVAL_MIN` (default `5` min) for optional read-only Cloudflare Pages fallback.
- **Safe Retention Pruning:**
  - After every successful hourly AIS partition flush, record `last_flushed_ts` in `lake_watermarks`.
  - Daily compaction (`LakeFlusher.compact`, periodic in the API): a completed UTC day with no rows left in the hot buffer is copied to `ais/dt=YYYY-MM-DD/day.parquet` (`ORDER BY mmsi, ts, source`, ZSTD, `ROW_GROUP_SIZE 122880`), verified against its hourly files (row count, row-hash sum, min/max `ts`), then one transaction adds the `ais_daily/dt=…` watermark, marks the hourly files `ais_retired/…` and drops their `ais_positions/…` watermarks. Retired files are deleted after one hour. Readers (`app/db/bronze.py`) list files from the watermarks, so a day is read once, daily or hourly. Retention and the blocklist purge include daily files; late rows for a compacted day are merged into its daily file.
  - Delete rows from local `ais_positions` only where `ts < LEAST(last_flushed_ts, now() - INTERVAL '<HOT_BUFFER_RETENTION_HOURS> hours')` (default `48` hours).
- **Unified Historical Querying:**
  - When `GET /api/vessels/{mmsi}/track?hours=N` requests history older than the hot buffer, union local `ais_positions` with `read_parquet('<BASE>/ais/dt=*/hour=*.parquet', hive_partitioning = true)` filtered by `mmsi` and `dt` partition bounds.

---

## 5. Core Algorithms

### 5.1 Port-Call Detection State Machine (`engines/port_calls.py`)
Maintain per-MMSI state in memory, hydrated from `vessel_latest_state`.
- **Spatial Lookup:** Load all ports into an in-memory spatial grid/KD-Tree for fast nearest-port lookup per AIS tick.
- **State Transitions:**
  1. `UNDERWAY -> APPROACHING`: Distance to nearest port `P` is under `P.geofence_radius_m`.
  2. `APPROACHING -> BERTHED`: Vessel remains inside `P.geofence_radius_m` AND (`sog_knots <= 1.0` OR `nav_status IN (1, 5)`) for at least `15 minutes` (configurable `PORT_CALL_MIN_DWELL_MIN`).
     - **Action:** Emit new `port_calls` row (`arrival_ts = first slow timestamp`, `departure_ts = NULL`).
     - **Voyage Trigger (Phase 6):** If this vessel has a previously closed `port_call` (`origin`), call `voyages.py` to assemble and persist a completed `voyages` record from `origin.departure_ts` to `current.arrival_ts`.
  3. `BERTHED -> UNDERWAY`: Distance to `P` exceeds `P.geofence_radius_m * 1.25` AND `sog_knots >= 2.0`.
     - **Action:** Close open `port_calls` row (`departure_ts = current_ts`, `dwell_hours = (departure_ts - arrival_ts) / 3600`).
  4. `APPROACHING -> UNDERWAY`: Exits `P.geofence_radius_m * 1.25` without meeting berth dwell threshold (transit pass-by; no port call logged).

### 5.2 Vessel Recognition, GLEC Sub-Classing & Anomaly Engine (`engines/recognition.py`)
**Tier 1 — Deterministic AIS Recognition & Behavior Classification:**
- **Flag State Resolution:** Map first 3 digits of MMSI via full ITU MID lookup table (`engines/mid_table.py`) to ISO-2 country code.
- **Vessel Category Mapping (UI):** `70-79` Cargo, `80-89` Tanker, `60-69` Passenger, `30` Fishing, `31-32, 52` Tug/Work, `36-37` Pleasure, `40-49` HighSpeed, `35` Military, else Other.
- **GLEC-Aligned Vessel Sub-Class (`glec_vessel_class`):**
  - Priority 1: Use verified `mrv_ship_type` from `vessel_emissions_mrv` + hull `length_m` to assign granular classes (`container_lt_2000_teu`, `container_2000_8000_teu`, `container_gt_8000_teu`, `bulk_carrier`, `oil_tanker`, `chemical_tanker`, `lng_carrier`, `roro`, `general_cargo`, `passenger_ferry`).
  - Priority 2 (no MRV record): Infer from AIS `ship_type` + `length_m`/`beam_m` heuristics.
- **Anomaly Detectors:**
  - `IMPOSSIBLE_SPEED`: Geodesic speed between ticks exceeds 50 knots (excluding SAR/HighSpeed) OR `sog_knots > 60`.
  - `SPOOF_JUMP`: Position jumps over 50 km in under 10 minutes.
  - `AIS_DARK_GAP`: Vessel moving (`sog > 3 kn`) over 20 km from any port goes silent for over 6 hours, then reappears.
  - `IDENTITY_MISMATCH`: Same MMSI broadcasts two different valid IMO numbers.

**Tier 2 — Visual Ship Recognition Adapter (`engines/cv_classifier.py`):**
- `POST /api/recognize/image` accepting JPEG/PNG for the 6 SeaShips classes (`ore carrier`, `bulk cargo carrier`, `general cargo ship`, `container ship`, `fishing boat`, `passenger ship`).
- Load ONNX model from `CV_MODEL_PATH` if present; otherwise return HTTP 200 with `model_status: "weights_not_configured"` and setup instructions (never crash).

### 5.3 2-Layer TTW Emissions Engine (`engines/emissions.py` — Phase 6)
**Strict TTW boundary only (no WTT uplift, no cargo allocation).**
- **Layer 2 (Global AIS Physics Baseline — IMO 4th GHG Study / EPA Port Emissions Factors):**
  - Reference lookup table keyed by `glec_vessel_class` (fallback `vessel_category`): installed main engine power `P_me_kw` (scaled by `length_m`), reference service speed `V_ref_kn`, auxiliary power `P_aux_kw` by mode (`UNDERWAY`, `MANEUVERING`, `BERTHED`), boiler power `P_boil_kw`, `SFOC_g_kwh` (~190–210), and TTW carbon factor `CF_VLSFO = 3.114` kg CO2 / kg fuel.
  - Main engine load factor via cubic propeller law: `LF = clamp((sog_knots / V_ref_kn)^3, 0.02, 1.0)` when `sog_knots > 1.0`, else `0.0`.
  - Instantaneous TTW burn rate (kg CO2/hr): `((P_me_kw * LF + P_aux_kw + P_boil_kw) * SFOC_g_kwh / 1000.0) * CF_VLSFO / 1000.0`.
  - Intensity per nautical mile (when `sog_knots >= 1.0`): `live_ttw_kg_co2_nm = live_ttw_kg_co2_hr / sog_knots`.
- **Layer 1 (EU THETIS-MRV Calibration Override):**
  - If `imo` exists in `vessel_emissions_mrv` (latest `reporting_year`) with valid `ttw_kg_co2_per_nm`: anchor cruising intensity to `mrv.ttw_kg_co2_per_nm` adjusted by `(sog_knots / V_ref_kn)^2`, and tag `emissions_basis = "MRV_CALIBRATED"`.
- **Voyage Rollup (`engines/voyages.py`):**
  - Sum consecutive Haversine distances across `ais_positions` (and flushed Parquet partitions if the voyage spans over 48h) between `origin.departure_ts` and `dest.arrival_ts` to compute `actual_sailed_km`, `actual_sailed_nm`, `ais_coverage_pct`, and `estimated_voyage_ttw_t_co2`.

---

## 6. Backend API & WebSocket Specification

### UI & Core REST Endpoints
- `GET /api/health` -> `{status, lake_mode, lake_base_uri, last_lake_flush_ts, live_vessel_count, port_count, mrv_vessel_count, active_feeds[]}`
- `GET /api/vessels?bbox=minLon,minLat,maxLon,maxLat&category=Cargo&search=MAERSK&limit=2000`
  -> Compact array including `mmsi, imo, name, lat, lon, sog, cog, heading, category, glec_vessel_class, flag_iso2, sanctioned, port_state, live_ttw_kg_co2_hr, emissions_basis`.
- `GET /api/vessels/{mmsi}` -> Full vessel profile + latest position + 24h track + last 20 port calls + anomalies + **2-layer emissions object** (`live_estimate` + `verified_mrv` history).
- `GET /api/vessels/{mmsi}/track?hours=24` -> Ordered array of `[lon, lat, ts, sog]` (seamlessly queries hot buffer + Parquet lake when `hours > HOT_BUFFER_RETENTION_HOURS`).
- `GET /api/vessels/{mmsi}/history?hours=168` or `?from=<ISO 8601>&to=<ISO 8601>` -> The vessel panel's track window beyond the 24 h default, at most the last 30 days (422 otherwise; `hours` and `from`/`to` are exclusive; no parameters means 24 h). Reads the hot buffer + lake, thins to one fix per 30 s, cleans like `cleaned_track`, and returns `{mmsi, from, to, positions, first_ts, last_ts, distance_km, cleaned_track}`; `distance_km` is measured on the full cleaned track, `cleaned_track` is simplified to at most 2,000 `[lon, lat, ts, sog]` points.
- `GET /api/ports?bbox=...&search=...&limit=500` -> Port list with active berthed vessel counts.
- `GET /api/ports/{port_id}/calls?limit=50` -> Recent and active port calls.
- `GET /api/anomalies?severity=HIGH&limit=100` -> Recent detected anomalies.
- `POST /api/recognize/image` -> Multipart image upload -> SeaShips classification result.

### Carbon-Agent Bridge Endpoints (Phase 6 — No GLEC Math)
- `GET /api/voyages?imo=...&mmsi=...&origin=CNSHA&dest=NLRTM&from=...&to=...&limit=50&commercial_safe_only=false`
  -> Paginated list of port-to-port voyage Transport Chain Elements.
- `GET /api/voyages/context?imo=9811000&origin=CNSHA&dest=NLRTM&date=2026-11-15`
  -> Contract v1.1 uses `commercial_safe_only=true` by default and stitches eligible contiguous legs within 90 days. Consumers reading Parquet directly must apply `WHERE commercial_safe IS TRUE`. See [the Carbon-Agents contract](CONTRACT_CARBON_AGENTS.md) for the payload and fallbacks.

### WebSocket Stream (`WS /ws/live`)
- Client sends debounced viewport subscription:
  `{"action": "subscribe", "bbox": [minLon, minLat, maxLon, maxLat], "categories": ["Cargo", "Tanker"]}`
- Server pushes 1 Hz compact JSON delta frames capped at 5,000 vessels per frame.

---

## 7. Frontend & Cloudflare Pages Deployment Specification

Dark maritime operations aesthetic, built as a pure static SPA for **Cloudflare Pages**:
- **Cloudflare Pages Build & Routing:**
  - Build command: `npm run build` | Output directory: `dist` | Root directory: `frontend`.
  - `frontend/public/_redirects`: `/* /index.html 200` for SPA routing.
  - `frontend/wrangler.toml`: `name = "sealanelog"`, `pages_build_output_dir = "dist"`.
  - Environment config (`frontend/src/config.ts`):
    - `VITE_API_BASE_URL` (defaults to `http://localhost:8007` in dev)
    - `VITE_WS_URL` (defaults to `ws://localhost:8007/ws/live` in dev)
    - `VITE_R2_PUBLIC_URL` (optional; if live API/WS is unreachable and this URL is set, fetch `\${VITE_R2_PUBLIC_URL}/live/latest_snapshot.json` and display a clear `Snapshot Mode (R2)` banner).
  - Backend FastAPI `CORSMiddleware` reads comma-separated `CORS_ORIGINS` (defaults to localhost and the production Pages origin) and supports regex `CORS_ORIGIN_REGEX` (e.g., `https://.*\.pages\.dev`) for Cloudflare Pages preview deploys.
- **Full-Viewport Map (`MaritimeMap.tsx`):**
  - Carto Dark Matter base + toggleable OpenSeaMap seamarks raster layer (`https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png`).
  - Deck.gl `IconLayer` (rotated vessel chevrons, stationary circles, category colors, magenta halo for sanctioned), `PathLayer` (24h track), `ScatterplotLayer` (ports).
- **Floating Top-Left HUD (`SearchBar.tsx` + `LayerControls.tsx`):**
  - Instant fuzzy search (MMSI, IMO, Ship Name, Port Name/UNLOCODE) + category filter pills + layer toggles.
- **Right Slide-Over Inspector (`VesselDrawer.tsx`):**
  - Header: Name, Flag badge, Category + GLEC sub-class pill, Sanctioned warning badge, **Verified EU MRV** badge.
  - Specs grid: MMSI, IMO, Callsign, Dimensions, Draught, SOG, COG, Heading, Nav Status, Destination.
  - Tabs: **Port Calls** | **Emissions** (Live TTW kg CO2/hr + g CO2/nm gauge + Verified EU THETIS-MRV annual table & EU ETS scope) | **Anomalies** | **Track Stats**.
- **Bottom Utility Bar:** Live feed / R2 snapshot status indicator (vessel count, msg/sec), Visual Recognition upload (`RecognitionModal.tsx`), Historical Replay scrubber (`ReplayBar.tsx`).

---

## 8. Phased Implementation Plan & Verification Gates

### Phase 1: Foundation, Local DuckDB Hot Buffer & Zero-Auth Live Feed (Digitraffic)
- **Build:** Repo scaffold, `config.py` (with CORS + R2 settings), local DuckDB connector (`spatial` + `httpfs` + conditional `TYPE r2` secret), `migrations.sql`, single-writer `writer.py`, `live_store.py`, `digitraffic.py` (REST snapshot + MQTT live stream), and core REST endpoints (`/api/health`, `/api/vessels`, `/api/vessels/{mmsi}`).
- **Gate:** `pytest` passes schema + normalizer tests; starting backend populates real Baltic/Finnish vessels within 10 seconds and `GET /api/vessels` returns over 100 valid vessels.

### Phase 2: Global Port Database & Port-Call Detection Engine
- **Build:** `ports_seeder.py` (NGA WPI + UN/LOCODE loader + deduplicator + offline test fixture), spatial nearest-port index, `engines/port_calls.py` state machine, and `/api/ports` + `/api/ports/{port_id}/calls`.
- **Gate:** Unit tests verify `UNDERWAY -> APPROACHING -> BERTHED -> UNDERWAY`, transit pass-by rejection, hysteresis jitter resistance, and dwell calculation.

### Phase 3: Interactive Maritime Map Frontend (Cloudflare Pages Ready)
- **Build:** Vite/React/TS app with `config.ts`, `public/_redirects`, `wrangler.toml`, `MaritimeMap.tsx` (MapLibre + Carto Dark + OpenSeaMap + Deck.gl layers), `WS /ws/live`, `useLiveVessels.ts`, `SearchBar.tsx`, `LayerControls.tsx`, `VesselDrawer.tsx`.
- **Gate:** `npm run typecheck && npm run build` exits 0 and emits a clean static bundle in `frontend/dist/`. Live vessels render smoothly, clicking opens `VesselDrawer` with track, search flies to target.

### Phase 4: Cloudflare R2 Parquet Lake Flusher, Worldwide AIS, Enrichment & Replay
- **Build:** `db/lake_flusher.py` (Hive-partitioned ZSTD Parquet flush to R2 or local `data/lake/` fallback, `lake_watermarks` tracking, safe retention pruning, `latest_snapshot.json` export, unified hot+Parquet track query), `openwaters.py` (enabled via `OPENWATERS_API_KEY`), `enrichment.py` (OpenSanctions CSV), `replay.py` (DMA CSV / NOAA GeoParquet replayer) + `ReplayBar.tsx`.
- **Gate:**
  - `test_lake_flusher.py` verifies hourly Hive-partitioned Parquet write (`dt=.../hour=...parquet`), watermark persistence, refusal to prune unflushed rows, safe pruning of flushed expired rows, and reading back tracks via DuckDB `read_parquet(..., hive_partitioning=true)`.
  - Replay integration test triggers track storage + detected port call; OpenSanctions parser flags a known test IMO/MMSI.

### Phase 5: Recognition, GLEC Sub-Classing, Anomaly Detection & Visual Classifier
- **Build:** Full ITU MID flag table, `engines/recognition.py` (GLEC sub-class inference + impossible speed, spoof jump, AIS dark gap, identity mismatch), `/api/anomalies`, `engines/cv_classifier.py` (ONNX SeaShips adapter), `/api/recognize/image`, and `RecognitionModal.tsx`.
- **Gate:** Unit tests verify all 4 anomaly types and GLEC sub-class rules; image upload responds cleanly with or without ONNX weights installed.

### Phase 6: 2-Layer TTW Emissions, Voyages & Carbon-Agent Bridge
- **Build:** `ingestion/thetis_mrv.py` (`.xlsx` importer + test fixture), `engines/emissions.py` (Layer 1 MRV calibration + Layer 2 EPA/IMO AIS physics, strict TTW boundary), `engines/voyages.py` (auto-assembles port-to-port legs + flushes `events/voyages.parquet`), `api/routes_voyages.py` (`/api/voyages` + `/api/voyages/context`), and the **Emissions** tab in `VesselDrawer.tsx`.
- **Gate:**
  - Unit tests verify Layer 2 cubic speed law math, Layer 1 MRV calibration override, zero WTT/cargo-allocation leakage, multi-port voyage assembly (`intermediate_hubs`, `ais_coverage_pct`), and `events/voyages.parquet` schema validity.
  - `GET /api/voyages/context` returns schema-valid JSON with `boundary: "TTW"` and complete `provenance`.
  - Frontend builds cleanly with the new **Emissions** tab.

### Phase 7: Hardening, Cloudflare Pages/R2 Docs & Makefile
- **Build:** Root `Makefile` (`make dev`, `make seed-ports`, `make import-mrv`, `make flush-lake`, `make test`, `make replay`, `make deploy-pages`), `.env.example` (documenting R2, OpenWaters, CORS, and `VITE_*` vars), optional R2 snapshot fallback in `useLiveVessels.ts`, and `README.md` with step-by-step Cloudflare R2 + Pages deployment instructions.
- **Gate:** Clean checkout runs `make test`, `make flush-lake`, and `make dev` with zero manual fixes.