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

-- 10. Backfilled port-call provenance (side table; port_calls keeps detection_source = LOCAL_GEOFENCE)
CREATE TABLE IF NOT EXISTS port_call_provenance (
    call_id            VARCHAR PRIMARY KEY,
    source             VARCHAR NOT NULL,     -- 'barentswatch_historic', 'dma_ais'
    source_file        VARCHAR,
    source_licence     VARCHAR,
    backfilled_at      TIMESTAMP NOT NULL,
    backfill_run_id    VARCHAR NOT NULL
);

-- 11. Completed (source, day) backfill units, so reruns are no-ops
CREATE TABLE IF NOT EXISTS port_call_backfill_days (
    source             VARCHAR NOT NULL,
    day                DATE NOT NULL,
    backfill_run_id    VARCHAR NOT NULL,
    calls_added        BIGINT DEFAULT 0,
    completed_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source, day)
);

-- 12. MMSI blocklist: removal requests. Blocked vessels are dropped at ingestion, hidden from
-- every API response and lake export, and purged from all tables by the purge job.
CREATE TABLE IF NOT EXISTS mmsi_blocklist (
    mmsi               BIGINT PRIMARY KEY,
    reason             VARCHAR,
    requested_at       TIMESTAMP,
    source             VARCHAR,
    added_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 13. Whether a leg between two different ports ever left both port areas (side table; voyages
--     unchanged). Filled while the leg's positions still exist; see app/db/legs.py.
CREATE TABLE IF NOT EXISTS voyage_port_areas (
    voyage_id          VARCHAR PRIMARY KEY,
    positions          INTEGER NOT NULL,     -- positions from departure to arrival, inclusive
    outside            INTEGER NOT NULL,     -- of them, outside both port areas
    classified_at      TIMESTAMP NOT NULL
);

-- 14. Main port of a terminal-level registry port (side table; ports unchanged). Rewritten from
--     the registry at startup; see app/ingestion/port_parents.py.
CREATE TABLE IF NOT EXISTS port_parents (
    port_id            VARCHAR PRIMARY KEY,
    parent_port_id     VARCHAR NOT NULL,
    link               VARCHAR NOT NULL,     -- 'hand' or 'inferred'
    distance_m         DOUBLE,
    updated_at         TIMESTAMP NOT NULL
);

-- 15. Terminal and main port of each port call, as linked when the call was stored (side table;
--     port_calls unchanged). parent_port_id = port_id for a call at a main port.
CREATE TABLE IF NOT EXISTS port_call_parents (
    call_id            VARCHAR PRIMARY KEY,
    port_id            VARCHAR NOT NULL,     -- the terminal (port_calls.port_id)
    parent_port_id     VARCHAR NOT NULL,
    link               VARCHAR               -- 'hand', 'inferred', or NULL without a parent
);

-- 16. CO2 of each leg by phase, and the emission method version of its stored CO2 (side table;
--     voyages unchanged). Written when a leg is assembled, and when a newer method version
--     rescales the stored legs (app/db/emission_method.py).
CREATE TABLE IF NOT EXISTS voyage_emissions (
    voyage_id          VARCHAR PRIMARY KEY,
    method_version     INTEGER NOT NULL,
    basis              VARCHAR NOT NULL,     -- 'assembled', 'positions', 'class_ratio'
    sea_kg             DOUBLE,               -- above 5 kn
    manoeuvring_kg     DOUBLE,               -- over 3 and up to 5 kn
    anchored_kg        DOUBLE,               -- up to 3 kn, not moored
    berthed_kg         DOUBLE,               -- up to 1 kn and moored
    anchored_h         DOUBLE,
    berthed_h          DOUBLE,
    previous_t_co2     DOUBLE,               -- stored value before the method change; NULL if new
    computed_at        TIMESTAMP NOT NULL
);

-- 17. Emission method versions applied to the stored legs, one row per version.
CREATE TABLE IF NOT EXISTS emission_method_runs (
    version            INTEGER PRIMARY KEY,
    started_at         TIMESTAMP NOT NULL,
    finished_at        TIMESTAMP,
    summary            VARCHAR
);

-- Separate from the published annual MRV schema. Missing reports are not zeroes.
CREATE TABLE IF NOT EXISTS mrv_berth (
    imo INTEGER NOT NULL,
    reporting_year INTEGER NOT NULL,
    co2_tonnes DOUBLE CHECK (co2_tonnes >= 0),
    PRIMARY KEY (imo, reporting_year)
);

CREATE TABLE IF NOT EXISTS voyage_repairs (
    voyage_id VARCHAR PRIMARY KEY,
    repaired BOOLEAN NOT NULL,
    gap_fill VARCHAR NOT NULL,
    filled_km DOUBLE NOT NULL,
    filled_share DOUBLE NOT NULL,
    segments JSON NOT NULL
);
