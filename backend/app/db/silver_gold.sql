-- Silver/Gold drift-cleaning layer. Bronze (ais_positions) is never modified by it.
-- These tables are created by the drift pipeline on first run, not by migrations.sql.

-- Silver: the compressed track. Underway pings pass through; confirmed stays keep arrival,
-- departure and optional heartbeat pings carrying the stay metadata.
CREATE TABLE IF NOT EXISTS silver_ais_positions (
    mmsi                BIGINT NOT NULL,
    ts                  TIMESTAMP NOT NULL,
    latitude            DOUBLE NOT NULL,
    longitude           DOUBLE NOT NULL,
    sog_knots           DOUBLE,
    cog_deg             DOUBLE,
    heading_deg         DOUBLE,
    nav_status          INTEGER,
    source              VARCHAR NOT NULL,
    record_kind         VARCHAR NOT NULL,    -- underway | arrival | departure | heartbeat
    stay_entered_at     TIMESTAMP,           -- key of the Gold stay; NULL when underway
    collapsed_ping_count INTEGER,            -- raw Bronze pings the whole stay represents
    centroid_lat        DOUBLE,
    centroid_lon        DOUBLE,
    max_drift_m         DOUBLE,
    stop_type           VARCHAR              -- berth | anchorage
);

-- Gold: one row per stationary stay. port_id / anchorage_id are filled once NGA data is loaded.
CREATE TABLE IF NOT EXISTS gold_stationary_stays (
    mmsi                BIGINT NOT NULL,
    entered_at          TIMESTAMP NOT NULL,
    departed_at         TIMESTAMP NOT NULL,  -- last ping so far while is_open
    duration_s          DOUBLE NOT NULL,
    centroid_lat        DOUBLE NOT NULL,
    centroid_lon        DOUBLE NOT NULL,
    max_swing_m         DOUBLE NOT NULL,
    ping_count          INTEGER NOT NULL,
    stay_type           VARCHAR NOT NULL,    -- berth | anchorage
    is_open             BOOLEAN NOT NULL,
    port_id             VARCHAR,
    anchorage_id        VARCHAR,
    h3_cell             VARCHAR,             -- reserved; no H3 dependency yet
    PRIMARY KEY (mmsi, entered_at)
);

-- One row per processed window boundary; the newest is the processing watermark.
CREATE TABLE IF NOT EXISTS silver_checkpoints (
    as_of               TIMESTAMP PRIMARY KEY,
    window_start        TIMESTAMP NOT NULL,
    bronze_rows         BIGINT NOT NULL,
    silver_rows         BIGINT NOT NULL,
    glitches            BIGINT NOT NULL,
    strays              BIGINT NOT NULL,
    stays_closed        BIGINT NOT NULL
);

-- Per-vessel carry-over at each boundary: the open or pending stay and the last accepted ping.
CREATE TABLE IF NOT EXISTS silver_stay_state (
    as_of               TIMESTAMP NOT NULL,
    mmsi                BIGINT NOT NULL,
    last_ts             TIMESTAMP,
    last_lat            DOUBLE,
    last_lon            DOUBLE,
    phase               VARCHAR,             -- pending | stay | NULL (context only)
    first_ts            TIMESTAMP,
    origin_lat          DOUBLE,
    origin_lon          DOUBLE,
    ping_count          INTEGER,
    sum_east_m          DOUBLE,
    sum_north_m         DOUBLE,
    max_drift_m         DOUBLE,
    radius_m            DOUBLE,
    service             BOOLEAN,
    ref_ts              TIMESTAMP,
    ref_east_m          DOUBLE,
    ref_north_m         DOUBLE,
    last_emit_ts        TIMESTAMP,
    last_ping           VARCHAR,
    pending             VARCHAR,
    suspect             VARCHAR,             -- held pings (JSON list) awaiting the departure
    suspect_ts          TIMESTAMP,
    nav_anchor          INTEGER,             -- pings of the stay reporting at anchor
    nav_moored          INTEGER,             -- pings of the stay reporting moored
    PRIMARY KEY (as_of, mmsi)
);
-- Added in 0.2.0 to tables created before it.
ALTER TABLE silver_stay_state ADD COLUMN IF NOT EXISTS nav_anchor INTEGER;
ALTER TABLE silver_stay_state ADD COLUMN IF NOT EXISTS nav_moored INTEGER;

-- Which version of the stay rules (app.engines.drift.STAY_RULES) built Silver and the stays.
-- A newer version rebuilds them once from rebuild_from; finished_at is set when that is done.
CREATE TABLE IF NOT EXISTS silver_rules (
    version             INTEGER PRIMARY KEY,
    rebuild_from        TIMESTAMP,           -- NULL when there was nothing to rebuild
    started_at          TIMESTAMP NOT NULL,
    finished_at         TIMESTAMP,
    summary             VARCHAR
);
