"""Gold: a small star over the event tables, and the optional periodic Silver/Gold job.

The views hold no data of their own, so they follow the tables they read. Dimensions describe
vessels, ports and sources; facts are one row per port call, stay or voyage. ``dim_vessel`` leaves
out ``owner_name`` on purpose. Silver positions are kept for ``SILVER_RETENTION_DAYS``; Gold has no
fixed end.
"""

import logging

import duckdb

from app.config import Settings
from app.db.drift_pipeline import DriftPipeline, ensure_schema
from app.db.writer import BatchWriter, prune_silver
from app.ingestion.source_licenses import AIS_SOURCE_REGISTRY

logger = logging.getLogger(__name__)


def _source_rows() -> str:
    return ", ".join(
        f"('{source}', {'TRUE' if safe else 'FALSE'})"
        for source, safe in sorted(AIS_SOURCE_REGISTRY.items())
    )


def gold_views_sql() -> str:
    return f"""
CREATE OR REPLACE VIEW dim_vessel AS
SELECT mmsi, imo, name, callsign, flag_iso2, ais_ship_type, vessel_category, glec_vessel_class,
       length_m, beam_m, draught_m, gross_tonnage, sanctioned, sanction_datasets, data_sources,
       first_seen_at
FROM vessels;

CREATE OR REPLACE VIEW dim_port AS
SELECT port_id, unlocode, wpi_number, name, country_code, latitude, longitude, harbor_size,
       harbor_type, geofence_radius_m
FROM ports;

CREATE OR REPLACE VIEW dim_source AS
SELECT * FROM (VALUES {_source_rows()}) AS t(source, commercial_safe);

CREATE OR REPLACE VIEW fact_port_call AS
SELECT c.call_id, c.mmsi, c.port_id, c.arrival_ts, c.departure_ts, c.dwell_hours,
       c.detection_source, c.confidence, p.source AS backfill_source
FROM port_calls c LEFT JOIN port_call_provenance p USING (call_id);

CREATE OR REPLACE VIEW fact_stay AS
SELECT mmsi, entered_at, departed_at, duration_s, centroid_lat, centroid_lon, max_swing_m,
       ping_count, stay_type, is_open, port_id
FROM gold_stationary_stays;

CREATE OR REPLACE VIEW fact_voyage AS
SELECT voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts, arrival_ts, actual_sailed_km,
       actual_sailed_nm, avg_sog_knots, ais_coverage_pct, estimated_voyage_ttw_t_co2,
       ttw_kg_co2_per_nm, intensity_source, mrv_reporting_year, boundary, commercial_safe
FROM voyages;
"""


def ensure_gold_views(db: duckdb.DuckDBPyConnection) -> None:
    ensure_schema(db)  # fact_stay reads the Gold stays table
    db.execute(gold_views_sql())


def make_silver_gold_job(writer: BatchWriter, settings: Settings):
    """The periodic job: clean new Bronze into Silver/Gold, refresh the views, prune Silver."""

    def silver_gold_job() -> None:
        try:
            stats = DriftPipeline(writer).run()
            writer.serialized(ensure_gold_views)
            pruned = writer.serialized(lambda db: prune_silver(db, settings.silver_retention_days))
            logger.info("Silver/Gold run: %s; Silver rows pruned: %s", stats, pruned)
        except ValueError as error:  # nothing to process yet
            logger.info("Silver/Gold run skipped: %s", error)
        except Exception:
            logger.exception("Silver/Gold run failed")

    return silver_gold_job
