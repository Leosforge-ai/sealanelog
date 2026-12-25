# Data model

Diagram sources and the generator are in [`docs/diagrams/`](diagrams) (`python3 docs/diagrams/build_diagrams.py`). Every diagram has a light and a dark version.

![Architecture](diagrams/architecture.svg)

## Layers

![Bronze, Silver, Gold](diagrams/medallion.svg)

| Layer | Tables | Kept | Notes |
| --- | --- | --- | --- |
| Bronze | `ais_positions` | 48 hours in the hot buffer, 30 days in the lake (`ais/`) | Raw positions after the privacy filter |
| Silver | `silver_ais_positions`, `silver_stay_state`, `silver_checkpoints` | positions at most 90 days (`SILVER_RETENTION_DAYS`, capped at 90) | Cleaned tracks. A Silver row is deleted once it is older than the retention, with or without a Gold snapshot covering it; the job writes a snapshot first when one is missing |
| Gold | `dim_vessel`, `dim_port`, `dim_source`, `fact_port_call`, `fact_stay`, `fact_voyage` | no fixed end | Weekly dated snapshots in the lake (`gold/snapshot=YYYY-MM-DD/`); the Silver and Gold job is off until it is enabled |

## Source tables (hot buffer)

![Source tables](diagrams/source-erd.svg)

Twelve tables in `backend/app/db/migrations.sql`. The links are logical: the DDL declares primary keys but no foreign keys.

| Table | One row is | Key | Notes |
| --- | --- | --- | --- |
| `ports` | a port | `port_id` | NGA World Port Index and UN/LOCODE |
| `vessels` | a vessel (current state) | `mmsi` | Static data; no owner column is filled |
| `ais_positions` | a position report | none (`mmsi`, `ts`, `source`) | Bronze |
| `vessel_latest_state` | the latest state of a vessel | `mmsi` | Includes the live TTW estimate and its basis |
| `port_calls` | an arrival and departure | `call_id` | Geofence detection and backfilled calls |
| `vessel_anomalies` | a flagged event | `event_id` | Impossible speed, jumps, sanctions match |
| `vessel_emissions_mrv` | a ship and a reporting year | `imo`, `reporting_year` | EMSA THETIS-MRV annual reports |
| `voyages` | a port-to-port leg | `voyage_id` | Sailed distance and TTW estimate |
| `lake_watermarks` | the last flush of a dataset | `dataset` | Guards safe pruning of the hot buffer |
| `port_call_provenance` | the source of a backfilled call | `call_id` | Source file and licence |
| `port_call_backfill_days` | a finished backfill day | `source`, `day` | Makes reruns no-ops |
| `mmsi_blocklist` | a blocked vessel | `mmsi` | Enforces removal requests at ingestion |

## Gold star

![Gold star](diagrams/gold-star.svg)

Every dimension and fact has the same kind of surrogate key: the first 16 hex characters of a SHA-256, named after the table. Hashes do not shift when rows are deleted and say nothing about the vessel. Facts hold no MMSI or IMO; they point at a `vessel_key`.

### `dim_vessel` (a view over `vessel_history`, one row per version)

| Column | Type | Meaning |
| --- | --- | --- |
| `vessel_key` | hash, PK | One version of a vessel |
| `imo`, `mmsi` | BIGINT | Identity. The IMO is the stable one; the MMSI can change with the flag |
| `name`, `callsign`, `flag_iso2` | VARCHAR | Tracked attributes: a change makes a new version |
| `vessel_category`, `glec_vessel_class` | VARCHAR | Type |
| `length_m`, `beam_m`, `gross_tonnage`, `draught_m` | DOUBLE, INTEGER | Size, refreshed in place on the latest version |
| `valid_from`, `valid_to`, `is_current` | TIMESTAMP, BOOLEAN | When this version applied; `valid_to` is empty on the current one |
| `is_stub` | BOOLEAN | A version made for an event whose vessel we know only by MMSI |

The first version of a vessel starts when we first saw it. Bought historical data would be compiled and the versions rebuilt with their real start dates.

### `dim_port` and `dim_source` (views)

| Table | Columns |
| --- | --- |
| `dim_port` | `port_key` PK, `port_id`, `unlocode`, `wpi_number`, `name`, `country_code`, `latitude`, `longitude`, `harbor_size`, `harbor_type`, `geofence_radius_m` |
| `dim_source` | `source_key` PK, `source`, `commercial_safe` (false for sources that are not cleared for commercial use, such as `openwaters_personal`) |

### Facts (tables of closed events, never rewritten)

| Fact | Keys | Measures and attributes |
| --- | --- | --- |
| `fact_port_call` | `port_call_key` PK, `vessel_key`, `port_key`, `source_key` | `vessel_match`, `arrival_ts`, `departure_ts`, `dwell_hours`, `detection_source`, `confidence`, `published_at` |
| `fact_stay` | `stay_key` PK, `vessel_key`, `port_key` | `vessel_match`, `entered_at`, `departed_at`, `duration_s`, `stay_type`, `published_at` |
| `fact_voyage` | `voyage_key` PK, `vessel_key`, `origin_port_key`, `dest_port_key` | `vessel_match`, `departure_ts`, `arrival_ts`, `actual_sailed_km`, `actual_sailed_nm`, `avg_sog_knots`, `ais_coverage_pct`, `estimated_voyage_ttw_t_co2`, `ttw_kg_co2_per_nm`, `intensity_source`, `mrv_reporting_year`, `boundary`, `commercial_safe`, `published_at` |

`vessel_match` says how the event found its vessel version: `exact`, `earliest_known` (the event is older than the first version we have) or `stub` (we know the MMSI only).

### Aggregate (anonymous, append-only per week)

| Table | Keys | Measures |
| --- | --- | --- |
| `agg_port_activity` | `week_start`, `port_key`, `vessel_category`, `length_band` (`<50 m`, `50-100 m`, `100-200 m`, `>=200 m`, `unknown`) | `vessels` (distinct, at least 5), `port_calls`, `dwell_hours` |

A week is built once, 14 days after it ended. A cell with fewer than five distinct vessels is left out. The table carries no vessel key, so a later removal does not touch it.

### Support tables

| Table | Purpose | Columns |
| --- | --- | --- |
| `vessel_history` | Append-only log behind `dim_vessel` | `vessel_key` PK, `identity_key`, `imo`, `mmsi`, `name`, `callsign`, `flag_iso2`, `vessel_category`, `glec_vessel_class`, size columns, `is_stub`, `observed_at` |
| `gold_snapshot` | Manifest of the weekly snapshots | `snapshot_date` PK, `built_at`, `data_through`, `row_counts` |
| `removal_requests` | Register of removal requests | `request_id` PK, `mmsi`, `imo`, `resolved_mmsis`, `received_at`, `decided_at`, `period_start`, `period_end`, `decision`, `justification_category`, `verification_method`, `justification_text`, `requester_contact`, `redaction_run` |
| `removal_actions` | Outcome of every step of a removal (one row per database table or snapshot file and attempt) | `request_id`, `attempt`, `target`, `rows_deleted`, `status` (`unchanged`, `done`, `failed`), `detail`, `recorded_at` |
| `agg_weeks` | Which weeks the aggregate was built for | `week_start` PK, `built_at`, `cells`, `suppressed_cells` |

## Removal requests

A request names a vessel by MMSI or IMO and says since when or for which period it applies. Bronze and Silver positions of the vessel are deleted inside that period. Port calls, voyages and stays that overlap the period, and their Gold facts, are deleted too, in the database and in the stored snapshot files. A request without a period also deletes the vessel's versions in `vessel_history` and its `vessels` row. There are no tombstones. `app/db/suppression.py` keeps the removed vessel out of every later run. The register keeps the MMSI or IMO, the dates, the decision and the reason category indefinitely, and the requester's contact data for three years. Details and the open points are in [SILVER_GOLD_RUNBOOK.md](SILVER_GOLD_RUNBOOK.md).
