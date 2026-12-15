from datetime import datetime, timedelta

import duckdb
import pytest

from app.config import Settings
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema
from app.db.gold import ensure_gold_views, make_silver_gold_job
from app.db.writer import BatchWriter, prune_silver, purge_mmsis

MMSI = 230000001
OTHER = 230000002
NOW = datetime(2026, 12, 15, 12, 0)


@pytest.fixture
def writer():
    db = duckdb.connect(":memory:")
    migrate(db)
    yield BatchWriter(db)
    db.close()


def add_silver(db, mmsi, ts):
    db.execute(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, source, record_kind) "
        "VALUES (?, ?, 60.0, 24.0, 'digitraffic', 'underway')",
        [mmsi, ts],
    )


def add_stay(db, mmsi, entered):
    db.execute(
        "INSERT INTO gold_stationary_stays (mmsi, entered_at, departed_at, duration_s, "
        "centroid_lat, centroid_lon, max_swing_m, ping_count, stay_type, is_open) "
        "VALUES (?, ?, ?, 3600, 60.0, 24.0, 10, 5, 'berth', FALSE)",
        [mmsi, entered, entered + timedelta(hours=1)],
    )


def count(db, table, mmsi=None):
    where = "" if mmsi is None else f" WHERE mmsi = {mmsi}"
    return db.execute(f"SELECT count(*) FROM {table}{where}").fetchone()[0]


def test_purge_removes_silver_and_gold_rows_of_the_vessel_only(writer):
    db = writer.db
    ensure_schema(db)
    for mmsi in (MMSI, OTHER):
        add_silver(db, mmsi, NOW)
        add_stay(db, mmsi, NOW)
    deleted = purge_mmsis(db, [MMSI])
    assert deleted["silver_ais_positions"] == 1
    assert deleted["gold_stationary_stays"] == 1
    assert count(db, "silver_ais_positions", MMSI) == 0
    assert count(db, "gold_stationary_stays", MMSI) == 0
    assert count(db, "silver_ais_positions", OTHER) == 1
    assert count(db, "gold_stationary_stays", OTHER) == 1


def test_purge_works_before_silver_and_gold_exist(writer):
    deleted = purge_mmsis(writer.db, [MMSI])
    assert "silver_ais_positions" not in deleted


def test_silver_is_pruned_after_the_retention_and_gold_is_not(writer):
    db = writer.db
    ensure_schema(db)
    add_silver(db, MMSI, NOW - timedelta(days=91))
    add_silver(db, MMSI, NOW - timedelta(days=89))
    add_stay(db, MMSI, NOW - timedelta(days=400))
    assert prune_silver(db, 90, now=NOW) == 1
    assert count(db, "silver_ais_positions") == 1
    assert count(db, "gold_stationary_stays") == 1  # Gold has no fixed end


def test_prune_before_silver_exists_is_a_no_op(writer):
    assert prune_silver(writer.db, 90, now=NOW) == 0


def test_gold_star_has_dimensions_and_facts_without_owner_names(writer):
    db = writer.db
    db.execute(
        "INSERT INTO vessels (mmsi, imo, name, owner_name) "
        "VALUES (?, 9000001, 'Test', 'Hidden Owner')",
        [MMSI],
    )
    db.execute(
        "INSERT INTO ports (port_id, name, country_code, latitude, longitude, source) "
        "VALUES ('UN:FIHEL', 'Helsinki', 'FI', 60.17, 24.95, 'UNLOCODE')"
    )
    db.execute(
        "INSERT INTO port_calls "
        "(call_id, mmsi, port_id, arrival_ts, departure_ts, detection_source) "
        "VALUES ('c1', ?, 'UN:FIHEL', ?, ?, 'LOCAL_GEOFENCE')",
        [MMSI, NOW, NOW + timedelta(hours=3)],
    )
    ensure_gold_views(db)
    add_stay(db, MMSI, NOW)

    columns = {row[0] for row in db.execute("DESCRIBE dim_vessel").fetchall()}
    assert "owner_name" not in columns
    assert {"mmsi", "imo", "vessel_category"} <= columns
    assert db.execute("SELECT name FROM dim_port").fetchone()[0] == "Helsinki"
    joined = db.execute(
        "SELECT v.name, p.name FROM fact_port_call f "
        "JOIN dim_vessel v USING (mmsi) JOIN dim_port p USING (port_id)"
    ).fetchall()
    assert joined == [("Test", "Helsinki")]
    assert count(db, "fact_stay") == 1
    sources = dict(db.execute("SELECT source, commercial_safe FROM dim_source").fetchall())
    assert sources["digitraffic"] is True
    assert sources["openwaters_personal"] is False


def test_ensure_gold_views_can_run_twice(writer):
    ensure_gold_views(writer.db)
    ensure_gold_views(writer.db)
    assert count(writer.db, "fact_voyage") == 0


def test_job_on_an_empty_buffer_is_skipped_without_error(writer):
    make_silver_gold_job(writer, Settings())()
    assert count(writer.db, "silver_ais_positions") == 0


def test_job_builds_views_and_prunes_old_silver(writer):
    db = writer.db
    db.execute(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, source) "
        "VALUES (?, ?, 60.0, 24.0, 8.0, 'digitraffic')",
        [MMSI, datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)],
    )
    ensure_schema(db)
    add_silver(db, OTHER, datetime(2020, 1, 1))
    make_silver_gold_job(writer, Settings(silver_retention_days=90))()
    assert count(db, "silver_ais_positions", OTHER) == 0
    assert count(db, "fact_voyage") == 0  # the views exist
