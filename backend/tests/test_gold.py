"""Gold: versioned vessels, hashed keys, dated snapshots, the Silver 90-day cap, removals.

Every test uses its own in-memory or temporary DuckDB and lake folder, and never reads ``.env``.
"""

import asyncio
import threading
from datetime import UTC, date, datetime, timedelta

import duckdb
import pytest

from app import blocklist
from app.config import Settings
from app.db.connection import migrate
from app.db.drift_pipeline import DriftPipeline, ensure_schema
from app.db.gold import (
    FACT_KEY,
    FACTS,
    aggregate_weeks,
    apply_stay_rules,
    build_snapshot,
    ensure_gold_views,
    ensure_stub_vessels,
    make_silver_gold_job,
    make_silver_prune_job,
    publish_events,
    record_vessel_changes,
    snapshot_due,
    snapshot_uri,
)
from app.db.lake_flusher import LakeFlusher
from app.db.removal import (
    apply_removal,
    complete_pending_removals,
    covers_now,
    pending_requests,
    prepare_removal,
    prune_requester_data,
    purge_request,
    release_expired_blocks,
    resolve_targets,
    validate_removal,
)
from app.db.writer import (
    BatchWriter,
    prune_silver,
    purge_mmsis,
    removal_windows,
    silver_needs_snapshot,
    table_exists,
)
from app.engines.drift import STAY_RULES
from app.schemas import AISPosition
from app.state.live_store import LiveStore

MMSI = 230000001
OTHER = 230000002
IMO = 9000001
T0 = datetime(2026, 12, 1, 12, 0)
NOW = datetime(2026, 12, 15, 12, 0)


def settings_for(tmp_path, **extra):
    return Settings(**{
        "_env_file": None, "duckdb_path": tmp_path / "t.duckdb", "lake_path": tmp_path / "lake",
        "blocklist_spool_dir": tmp_path / "spool", "log_file": None, "r2_account_id": "",
        "enable_digitraffic": False,
    } | extra)


@pytest.fixture
def writer():
    db = duckdb.connect(":memory:")
    migrate(db)
    ensure_gold_views(db)
    yield BatchWriter(db)
    db.close()


@pytest.fixture
def db(writer):
    return writer.db


def vessel(db, mmsi=MMSI, imo=IMO, name="Alpha", flag="FI", callsign="OH1", category="Cargo",
           first_seen=None, length=None, ship_type=None):
    db.execute(
        "INSERT OR REPLACE INTO vessels (mmsi, imo, name, callsign, flag_iso2, vessel_category, "
        "first_seen_at, length_m, ais_ship_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [mmsi, imo, name, callsign, flag, category, first_seen, length, ship_type],
    )


def port(db, port_id="UN:FIHEL"):
    db.execute(
        "INSERT OR REPLACE INTO ports (port_id, name, country_code, latitude, longitude, source) "
        "VALUES (?, 'Helsinki', 'FI', 60.17, 24.95, 'UNLOCODE')",
        [port_id],
    )


def call(db, mmsi=MMSI, arrival=T0, hours=3, closed=True, port_id="UN:FIHEL"):
    departure = arrival + timedelta(hours=hours) if closed else None
    db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts, "
        "detection_source) VALUES (?, ?, ?, ?, ?, 'LOCAL_GEOFENCE')",
        [f"{mmsi}:{port_id}:{arrival.isoformat()}", mmsi, port_id, arrival, departure],
    )


def stay(db, mmsi=MMSI, entered=T0, is_open=False):
    db.execute(
        "INSERT INTO gold_stationary_stays (mmsi, entered_at, departed_at, duration_s, "
        "centroid_lat, centroid_lon, max_swing_m, ping_count, stay_type, is_open) "
        "VALUES (?, ?, ?, 3600, 60.0, 24.0, 10, 5, 'berth', ?)",
        [mmsi, entered, entered + timedelta(hours=1), is_open],
    )


def voyage(db, mmsi=MMSI, departure=T0):
    db.execute(
        "INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts, "
        "arrival_ts, actual_sailed_km, actual_sailed_nm, intensity_source) "
        "VALUES (?, ?, 'UN:FIHEL', 'UN:SESTO', ?, ?, 400, 216, 'AIS_PHYSICS')",
        [f"{mmsi}:v:{departure.isoformat()}", mmsi, departure, departure + timedelta(days=1)],
    )


def silver(db, mmsi, ts):
    db.execute(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, source, record_kind) "
        "VALUES (?, ?, 60.0, 24.0, 'digitraffic', 'underway')",
        [mmsi, ts],
    )


def bronze(db, mmsi, ts):
    db.execute(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, source) "
        "VALUES (?, ?, 60.0, 24.0, 5, 'digitraffic')",
        [mmsi, ts],
    )


def count(db, table, where=""):
    return db.execute(f"SELECT count(*) FROM {table} {where}").fetchone()[0]


def versions(db):
    return db.execute(
        "SELECT vessel_key, mmsi, name, flag_iso2, valid_from, valid_to, is_current "
        "FROM dim_vessel ORDER BY valid_from, vessel_key"
    ).fetchall()


def is_key(value):
    return isinstance(value, str) and len(value) == 16 and all(c in "0123456789abcdef"
                                                                 for c in value)


# --- 1. vessel history ---------------------------------------------------------------------


def test_the_first_version_starts_when_we_first_saw_the_vessel_and_keys_are_hashes(db):
    vessel(db, first_seen=datetime(2026, 11, 20))
    assert record_vessel_changes(db, T0) == 1
    assert record_vessel_changes(db, T0 + timedelta(days=1)) == 0
    (key, _, _, _, valid_from, valid_to, current) = versions(db)[0]
    assert valid_from == datetime(2026, 11, 20) and valid_to is None and current is True
    assert is_key(key)


def test_a_vessel_without_a_first_seen_time_starts_when_it_is_recorded(db):
    vessel(db)
    record_vessel_changes(db, T0)
    assert versions(db)[0][4] == T0


def test_rename_flag_callsign_and_category_changes_make_new_versions(db):
    vessel(db, first_seen=T0 - timedelta(days=5))
    record_vessel_changes(db, T0)
    base = {"name": "Alpha", "flag": "FI", "callsign": "OH1", "category": "Cargo"}
    changes = [{"name": "Beta"}, {"flag": "SE"}, {"callsign": "SM9"}, {"category": "Tanker"}]
    for step, change in enumerate(changes, start=1):
        base = base | change
        vessel(db, **base)
        record_vessel_changes(db, T0 + timedelta(days=step))
        assert count(db, "vessel_history") == step + 1
    rows = versions(db)
    assert [r[6] for r in rows] == [False, False, False, False, True]
    assert rows[0][5] == T0 + timedelta(days=1)  # the first version ends where the second begins
    assert len({r[0] for r in rows}) == 5  # distinct hashed keys


def test_size_corrections_update_the_latest_version_without_a_new_one(db):
    vessel(db)
    record_vessel_changes(db, T0)
    db.execute("UPDATE vessels SET length_m = 200, draught_m = 9, gross_tonnage = 40000")
    assert record_vessel_changes(db, T0 + timedelta(days=1)) == 0
    assert db.execute(
        "SELECT length_m, draught_m, gross_tonnage FROM dim_vessel"
    ).fetchone() == (200, 9, 40000)


def test_a_reflag_with_a_new_mmsi_but_the_same_imo_is_one_chain(db):
    vessel(db, mmsi=MMSI, flag="FI", first_seen=T0)
    record_vessel_changes(db, T0)
    db.execute("DELETE FROM vessels WHERE mmsi = ?", [MMSI])
    vessel(db, mmsi=OTHER, flag="SE")
    record_vessel_changes(db, T0 + timedelta(days=30))
    rows = versions(db)
    assert [r[1] for r in rows] == [MMSI, OTHER]
    assert rows[0][5] == T0 + timedelta(days=30)
    assert [r[6] for r in rows] == [False, True]


def test_an_imo_that_appears_later_joins_the_existing_chain(db):
    vessel(db, imo=None, first_seen=T0)
    record_vessel_changes(db, T0)
    vessel(db, imo=IMO, first_seen=T0)
    record_vessel_changes(db, T0 + timedelta(days=2))
    assert [r[6] for r in versions(db)] == [False, True]


def test_blocklisted_vessels_are_not_recorded(db):
    vessel(db)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
    assert record_vessel_changes(db, T0) == 0


# --- 2. facts and keys ---------------------------------------------------------------------


def test_only_closed_events_are_published_and_only_once(db):
    vessel(db, first_seen=T0 - timedelta(days=1))
    port(db)
    record_vessel_changes(db, T0)
    call(db)
    call(db, arrival=T0 + timedelta(days=1), closed=False)
    stay(db)
    stay(db, entered=T0 + timedelta(days=1), is_open=True)
    voyage(db)
    assert publish_events(db, T0 + timedelta(days=5)) == {
        "fact_port_call": 1, "fact_stay": 1, "fact_voyage": 1}
    assert publish_events(db, T0 + timedelta(days=6)) == {
        "fact_port_call": 0, "fact_stay": 0, "fact_voyage": 0}
    db.execute(
        "UPDATE port_calls SET departure_ts = arrival_ts + INTERVAL 2 HOUR "
        "WHERE departure_ts IS NULL"
    )
    assert publish_events(db, T0 + timedelta(days=7))["fact_port_call"] == 1
    assert count(db, "fact_port_call") == 2


def test_facts_point_at_the_vessel_version_valid_at_the_event(db):
    vessel(db, name="Alpha", first_seen=T0 - timedelta(days=10))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=10))
    vessel(db, name="Beta", first_seen=T0 - timedelta(days=10))
    record_vessel_changes(db, T0 + timedelta(days=10))
    call(db, arrival=T0)
    call(db, arrival=T0 + timedelta(days=20))
    publish_events(db, T0 + timedelta(days=30))
    rows = db.execute(
        "SELECT d.name, f.vessel_match FROM fact_port_call f JOIN dim_vessel d USING (vessel_key) "
        "ORDER BY f.arrival_ts"
    ).fetchall()
    assert rows == [("Alpha", "exact"), ("Beta", "exact")]


def test_an_event_before_the_first_version_attaches_to_the_earliest_one(db):
    vessel(db, first_seen=T0)
    port(db)
    record_vessel_changes(db, T0)
    call(db, arrival=T0 - timedelta(days=10))  # a back-filled call from before we saw the ship
    publish_events(db, T0 + timedelta(days=1))
    assert db.execute("SELECT vessel_match FROM fact_port_call").fetchone() == ("earliest_known",)


def test_every_dimension_and_fact_has_one_kind_of_hashed_key(db):
    vessel(db, first_seen=T0 - timedelta(days=1))
    port(db)
    record_vessel_changes(db, T0)
    call(db)
    stay(db)
    voyage(db)
    publish_events(db, T0 + timedelta(days=1))
    keys = {
        "dim_vessel": "vessel_key", "dim_port": "port_key", "dim_source": "source_key",
        **FACT_KEY,
    }
    assert FACT_KEY == {"fact_port_call": "port_call_key", "fact_stay": "stay_key",
                        "fact_voyage": "voyage_key"}
    for table, key in keys.items():
        values = [row[0] for row in db.execute(f"SELECT {key} FROM {table}").fetchall()]
        assert values and all(is_key(value) for value in values), table
        assert len(set(values)) == len(values), table
    for fact in FACTS:
        columns = {row[0] for row in db.execute(f"DESCRIBE {fact}").fetchall()}
        assert not {"mmsi", "imo", "name", "callsign", "port_id"} & columns
        assert "vessel_key" in columns and "vessel_match" in columns
    # Facts join to the dimensions through the keys.
    row = db.execute(
        "SELECT v.name, p.name, f.vessel_match FROM fact_port_call f "
        "JOIN dim_vessel v USING (vessel_key) JOIN dim_port p USING (port_key)"
    ).fetchone()
    assert row == ("Alpha", "Helsinki", "exact")
    voyage_row = db.execute(
        "SELECT o.unlocode, d.name FROM fact_voyage f "
        "LEFT JOIN dim_port o ON o.port_key = f.origin_port_key "
        "LEFT JOIN dim_port d ON d.port_key = f.dest_port_key"
    ).fetchone()
    assert voyage_row[1] is None  # SESTO is not in the fixture ports, but the key is present
    assert db.execute("SELECT count(*) FROM fact_voyage WHERE dest_port_key IS NULL").fetchone()[
        0] == 0


def test_the_source_key_of_a_backfilled_call_joins_dim_source(db):
    vessel(db, first_seen=T0 - timedelta(days=1))
    port(db)
    record_vessel_changes(db, T0)
    call(db)
    db.execute(
        "INSERT INTO port_call_provenance VALUES (?, 'dma_ais', 'f', 'l', ?, 'run')",
        [f"{MMSI}:UN:FIHEL:{T0.isoformat()}", T0],
    )
    publish_events(db, T0 + timedelta(days=1))
    assert db.execute(
        "SELECT s.source, s.commercial_safe FROM fact_port_call f "
        "JOIN dim_source s USING (source_key)"
    ).fetchone() == ("dma_ais", True)


def test_dim_source_marks_sources_that_are_not_cleared_for_commercial_use(db):
    sources = dict(db.execute("SELECT source, commercial_safe FROM dim_source").fetchall())
    assert sources["digitraffic"] is True and sources["openwaters_personal"] is False


def test_an_event_vessel_without_a_row_gets_a_stub_and_never_an_empty_key(db):
    port(db)
    call(db, mmsi=OTHER)
    stay(db, mmsi=OTHER, entered=T0 + timedelta(hours=1))
    assert publish_events(db, T0 + timedelta(days=1))["fact_port_call"] == 0  # no key yet
    record_vessel_changes(db, T0)
    assert ensure_stub_vessels(db) == 1
    assert ensure_stub_vessels(db) == 0
    publish_events(db, T0 + timedelta(days=1))
    assert db.execute("SELECT vessel_match FROM fact_port_call").fetchone() == ("stub",)
    assert db.execute("SELECT count(*) FROM fact_port_call WHERE vessel_key IS NULL").fetchone()[
        0] == 0
    row = db.execute(
        "SELECT mmsi, name, vessel_category, is_stub, valid_from FROM dim_vessel"
    ).fetchone()
    assert row == (OTHER, None, None, True, T0)  # starts at the vessel's earliest event


def test_blocklisted_event_vessels_get_neither_a_stub_nor_facts(db):
    port(db)
    call(db)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
    assert ensure_stub_vessels(db) == 0
    publish_events(db, T0 + timedelta(days=1))
    assert count(db, "fact_port_call") == 0


def test_the_old_view_definition_of_a_fact_is_replaced_by_a_table():
    db = duckdb.connect(":memory:")
    migrate(db)
    db.execute("CREATE VIEW fact_voyage AS SELECT * FROM voyages")
    ensure_gold_views(db)
    kind = db.execute(
        "SELECT table_type FROM information_schema.tables WHERE table_name = 'fact_voyage'"
    ).fetchone()[0]
    assert kind == "BASE TABLE"


# --- 3. snapshots --------------------------------------------------------------------------


def seed(db):
    vessel(db, first_seen=T0 - timedelta(days=2))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=1))
    call(db)
    stay(db)
    voyage(db)
    publish_events(db, T0 + timedelta(days=1))


def test_snapshot_writes_every_table_once_and_records_the_manifest(db, tmp_path):
    seed(db)
    counts = build_snapshot(db, str(tmp_path), date(2026, 12, 7), T0 + timedelta(days=2))
    assert counts["fact_port_call"] == 1 and counts["dim_vessel"] == 1
    for name in ("dim_vessel", "dim_port", "dim_source", "fact_port_call", "fact_stay",
                 "fact_voyage"):
        uri = snapshot_uri(str(tmp_path), date(2026, 12, 7), name)
        assert (tmp_path / "gold" / "snapshot=2026-12-07" / f"{name}.parquet").is_file()
        assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0] == (
            counts[name])
    manifest = db.execute("SELECT * FROM gold_snapshot").fetchall()
    assert manifest[0][0] == date(2026, 12, 7)


def test_a_snapshot_date_is_never_rewritten(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    path = tmp_path / "gold/snapshot=2026-12-07/fact_port_call.parquet"
    before = path.read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    assert path.read_bytes() == before
    build_snapshot(db, str(tmp_path), date(2026, 12, 14))
    assert count(db, "gold_snapshot") == 2


def test_snapshot_is_due_after_the_interval(db, tmp_path):
    assert snapshot_due(db, date(2026, 12, 7), 7)
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    assert not snapshot_due(db, date(2026, 12, 13), 7)
    assert snapshot_due(db, date(2026, 12, 14), 7)


def test_data_through_is_the_silver_checkpoint_when_there_is_one(db, tmp_path):
    seed(db)
    db.execute(
        "INSERT INTO silver_checkpoints VALUES (?, ?, 1, 1, 0, 0, 0)",
        [datetime(2026, 12, 6, 6, 0), datetime(2026, 12, 6, 0, 0)],
    )
    build_snapshot(db, str(tmp_path), date(2026, 12, 7), datetime(2026, 12, 7, 3, 0))
    assert db.execute("SELECT data_through FROM gold_snapshot").fetchone()[0] == datetime(
        2026, 12, 6, 6, 0)


# --- 3b. the Silver 90-day cap --------------------------------------------------------------


def snapshot_row(db, data_through, snapshot_date=date(2026, 12, 1)):
    db.execute("INSERT INTO gold_snapshot VALUES (?, ?, ?, '{}')",
               [snapshot_date, NOW, data_through])  # fmt: skip


def gold_counts(db):
    return {table: count(db, table) for table in (
        "fact_port_call", "fact_stay", "fact_voyage", "gold_stationary_stays", "vessel_history",
        "gold_snapshot")}  # fmt: skip


def test_silver_past_90_days_is_deleted_without_a_snapshot_and_warns(db, caplog):
    seed(db)
    bronze(db, MMSI, NOW - timedelta(days=200))
    silver(db, MMSI, NOW - timedelta(days=200))
    silver(db, OTHER, NOW - timedelta(days=91))
    silver(db, MMSI, NOW - timedelta(days=89))
    gold_before = gold_counts(db)
    with caplog.at_level("WARNING", logger="app.db.writer"):
        assert prune_silver(db, 90, now=NOW) == 2
    assert db.execute("SELECT ts FROM silver_ais_positions").fetchall() == [
        (NOW - timedelta(days=89),)]
    assert count(db, "ais_positions") == 1  # Bronze is never touched by the Silver cap
    assert gold_counts(db) == gold_before
    [record] = [r for r in caplog.records if r.levelname == "WARNING"]
    message = record.getMessage()
    assert "deleted 2 positions" in message
    assert str(NOW - timedelta(days=200)) in message and str(NOW - timedelta(days=91)) in message
    assert str(MMSI) not in message and str(OTHER) not in message  # aggregate only


def test_silver_past_90_days_is_deleted_with_a_snapshot_without_a_warning(db, caplog):
    seed(db)
    silver(db, MMSI, NOW - timedelta(days=100))
    silver(db, MMSI, NOW - timedelta(days=95))
    silver(db, MMSI, NOW - timedelta(days=50))
    snapshot_row(db, NOW - timedelta(days=10))
    gold_before = gold_counts(db)
    with caplog.at_level("WARNING", logger="app.db.writer"):
        assert prune_silver(db, 90, now=NOW) == 2
    assert count(db, "silver_ais_positions") == 1
    assert gold_counts(db) == gold_before  # Gold is never pruned
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_an_old_snapshot_no_longer_holds_silver_back(db, caplog):
    silver(db, MMSI, NOW - timedelta(days=100))
    silver(db, MMSI, NOW - timedelta(days=95))
    snapshot_row(db, NOW - timedelta(days=97))  # covers only the first row
    with caplog.at_level("WARNING", logger="app.db.writer"):
        assert prune_silver(db, 90, now=NOW) == 2
    assert count(db, "silver_ais_positions") == 0
    [record] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert "deleted 1 positions" in record.getMessage()


def test_the_cap_is_idempotent(db):
    silver(db, MMSI, NOW - timedelta(days=120))
    silver(db, MMSI, NOW - timedelta(days=30))
    assert prune_silver(db, 90, now=NOW) == 1
    assert prune_silver(db, 90, now=NOW) == 0
    assert count(db, "silver_ais_positions") == 1


def test_a_longer_retention_cannot_break_the_90_day_promise(db, tmp_path):
    with pytest.raises(ValueError):
        settings_for(tmp_path, silver_retention_days=365)
    silver(db, MMSI, NOW - timedelta(days=91))
    assert prune_silver(db, 365, now=NOW) == 1  # called directly, still capped at 90
    silver(db, MMSI, NOW - timedelta(days=40))
    assert prune_silver(db, 30, now=NOW) == 1  # a shorter retention is allowed


def test_the_margin_prunes_rows_that_would_pass_90_days_before_the_next_run(db):
    silver(db, MMSI, NOW - timedelta(days=90) + timedelta(hours=5))
    silver(db, MMSI, NOW - timedelta(days=90) + timedelta(hours=7))
    assert prune_silver(db, 90, now=NOW) == 0
    assert silver_needs_snapshot(db, 90, now=NOW, margin=timedelta(hours=6))
    assert prune_silver(db, 90, now=NOW, margin=timedelta(hours=6)) == 1
    assert count(db, "silver_ais_positions") == 1


def test_silver_needs_snapshot_only_for_uncovered_rows_past_the_cutoff(db):
    assert not silver_needs_snapshot(db, 90, now=NOW)
    silver(db, MMSI, NOW - timedelta(days=30))
    assert not silver_needs_snapshot(db, 90, now=NOW)
    silver(db, MMSI, NOW - timedelta(days=91))
    assert silver_needs_snapshot(db, 90, now=NOW)
    snapshot_row(db, NOW - timedelta(days=95))
    assert silver_needs_snapshot(db, 90, now=NOW)
    snapshot_row(db, NOW - timedelta(days=1), date(2026, 12, 14))
    assert not silver_needs_snapshot(db, 90, now=NOW)


def test_the_cap_leaves_the_blocklist_purge_working(db):
    vessel(db)
    vessel(db, mmsi=OTHER, imo=None)
    for mmsi in (MMSI, OTHER):
        silver(db, mmsi, NOW - timedelta(days=120))
        silver(db, mmsi, NOW - timedelta(days=10))
        bronze(db, mmsi, NOW - timedelta(days=10))
    assert prune_silver(db, 90, now=NOW) == 2
    deleted = purge_mmsis(db, [MMSI])
    assert deleted["silver_ais_positions"] == 1 and deleted["ais_positions"] == 1
    assert count(db, "silver_ais_positions", f"WHERE mmsi = {MMSI}") == 0
    assert count(db, "silver_ais_positions", f"WHERE mmsi = {OTHER}") == 1
    assert count(db, "ais_positions", f"WHERE mmsi = {OTHER}") == 1
    assert prune_silver(db, 90, now=NOW) == 0  # and a purge leaves nothing for the cap


def test_prune_before_silver_exists_is_a_no_op():
    db = duckdb.connect(":memory:")
    migrate(db)
    assert prune_silver(db, 90, now=NOW) == 0
    assert not silver_needs_snapshot(db, 90, now=NOW)


# --- 4. scoped purge -----------------------------------------------------------------------


def test_a_windowed_purge_deletes_only_rows_inside_the_period(db):
    vessel(db)
    for days in (10, 5, 1):
        bronze(db, MMSI, NOW - timedelta(days=days))
        silver(db, MMSI, NOW - timedelta(days=days))
    bronze(db, OTHER, NOW - timedelta(days=5))
    window = (NOW - timedelta(days=6), NOW - timedelta(days=2))  # a closed period
    deleted = purge_mmsis(db, [MMSI], {MMSI: [window]}, NOW)
    assert deleted["ais_positions"] == 1 and deleted["silver_ais_positions"] == 1
    assert count(db, "ais_positions", f"WHERE mmsi = {MMSI}") == 2
    assert count(db, "ais_positions", f"WHERE mmsi = {OTHER}") == 1
    assert count(db, "vessels") == 1  # the closed period does not cover the present


def test_an_ongoing_period_removes_the_vessel_row_too(db):
    vessel(db)
    bronze(db, MMSI, NOW - timedelta(days=10))
    bronze(db, MMSI, NOW - timedelta(days=1))
    purge_mmsis(db, [MMSI], {MMSI: [(NOW - timedelta(days=5), None)]}, NOW)
    assert count(db, "ais_positions") == 1  # before "since" stays
    assert count(db, "vessels") == 0


def test_the_unwindowed_purge_still_deletes_everything(db):
    vessel(db)
    bronze(db, MMSI, NOW - timedelta(days=10))
    purge_mmsis(db, [MMSI])
    assert count(db, "ais_positions") == 0 and count(db, "vessels") == 0


def test_a_blocklisted_vessel_without_a_request_is_removed_without_limit(db):
    bronze(db, MMSI, NOW - timedelta(days=10))
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
    assert removal_windows(db, [MMSI]) == {MMSI: [(None, None)]}  # a plain block: no limit
    purge_mmsis(db, [MMSI], removal_windows(db, [MMSI]) or None)
    assert count(db, "ais_positions") == 0


def test_lake_partitions_are_rewritten_only_inside_the_period(tmp_path):
    settings = settings_for(tmp_path)
    writer = BatchWriter.open(settings)
    try:
        old = datetime.now(UTC) - timedelta(days=3)
        writer.position(AISPosition(mmsi=MMSI, ts=old, latitude=60, longitude=24, sog_knots=5,
                                    source="digitraffic"))
        writer.position(AISPosition(mmsi=MMSI, ts=old - timedelta(hours=5), latitude=60,
                                    longitude=24, sog_knots=5, source="digitraffic"))
        asyncio.run(writer._flush())
        lake = LakeFlusher(writer, settings)
        lake.flush(datetime.now(UTC))
        floor = old.replace(tzinfo=None).replace(minute=0, second=0, microsecond=0)
        window = (floor - timedelta(hours=1), None)  # from an hour before the newer ping
        assert lake.purge_mmsis([MMSI], {MMSI: [window]}) >= 1
        rows = writer.db.execute(
            "SELECT count(*) FROM read_parquet(?, hive_partitioning = true)",
            [str(tmp_path / "lake/ais/*/*.parquet")],
        ).fetchone()[0]
        assert rows == 1  # the older ping stays
    finally:
        writer.db.close()


# --- 5. removal (erase only) ----------------------------------------------------------------


def removal(**extra):
    return {"justification_category": "owner_request",
            "verification_method": "ownership verified by email", "imo": IMO,
            "justification_text": "owner asked", "requester_contact": "owner@example.org"} | extra


def remove(db, base, mmsi=MMSI, now=NOW, **extra):
    entry = {"mmsi": mmsi, "requested_at": now, "reason": "x", "source": "mail",
             "removal": removal(**extra)}
    prep = prepare_removal(db, entry, now)
    purge_request(db, prep, now)
    return prep, apply_removal(db, base, prep, now)


def test_validation_rejects_unknown_categories_and_bad_periods():
    with pytest.raises(ValueError):
        validate_removal({"justification_category": "because"})
    with pytest.raises(ValueError, match="before"):
        validate_removal({"justification_category": "other", "since": "2026-05-01",
                          "until": "2026-04-01"})
    ok = validate_removal({"justification_category": "other", "since": "2026-04-01T00:00:00+00:00",
                           "mode": "tombstone"})
    assert ok["since"] == datetime(2026, 4, 1) and ok["until"] is None and "mode" not in ok


def test_covers_now_for_ongoing_and_future_periods():
    assert covers_now(None, NOW) and covers_now(NOW + timedelta(days=1), NOW)
    assert not covers_now(NOW - timedelta(days=1), NOW)


def test_resolving_by_imo_finds_every_mmsi_of_the_ship(db):
    vessel(db, mmsi=MMSI, first_seen=T0)
    record_vessel_changes(db, T0)
    db.execute("DELETE FROM vessels WHERE mmsi = ?", [MMSI])
    vessel(db, mmsi=OTHER, flag="SE")
    record_vessel_changes(db, T0 + timedelta(days=5))
    assert resolve_targets(db, None, IMO) == ([MMSI, OTHER], IMO)
    assert resolve_targets(db, OTHER, None) == ([MMSI, OTHER], IMO)  # the IMO is known


def test_resolving_by_mmsi_alone_covers_only_that_mmsi_when_the_imo_is_unknown(db):
    vessel(db, mmsi=MMSI, imo=None, first_seen=T0)
    vessel(db, mmsi=OTHER, imo=None, name="Other")
    record_vessel_changes(db, T0)
    assert resolve_targets(db, MMSI, None) == ([MMSI], None)
    assert resolve_targets(db, None, 9999999) == ([], 9999999)  # an IMO we have never seen
    with pytest.raises(ValueError):
        resolve_targets(db, None, None)


def test_a_whole_vessel_request_erases_versions_facts_and_snapshot_rows(db, tmp_path):
    seed(db)
    silver(db, MMSI, NOW)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    prep, done = remove(db, str(tmp_path))
    assert done["complete"] is True and done["snapshot_files_failed"] == []
    for table in ("fact_port_call", "fact_stay", "fact_voyage", "vessel_history",
                  "silver_ais_positions", "vessels", "port_calls", "voyages"):
        assert count(db, table) == 0, table
    for name in ("dim_vessel", "fact_port_call", "fact_stay", "fact_voyage"):
        uri = str(tmp_path / f"gold/snapshot=2026-12-07/{name}.parquet")
        assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0] == 0
    register = db.execute(
        "SELECT decision, justification_category, verification_method, requester_contact, "
        "resolved_mmsis, imo, redaction_run IS NOT NULL FROM removal_requests"
    ).fetchone()
    assert register == ("granted", "owner_request", "ownership verified by email",
                        "owner@example.org", str(MMSI), IMO, True)
    actions = dict(db.execute(
        "SELECT target, rows_deleted FROM removal_actions WHERE target LIKE 'db:%'").fetchall())
    assert actions["db:vessel_history"] == 1
    files = db.execute(
        "SELECT count(*) FROM removal_actions WHERE target LIKE '%.parquet' AND status = 'done'"
    ).fetchone()[0]
    assert files == 4


def test_no_stub_and_no_version_comes_back_after_a_whole_vessel_request(db, tmp_path):
    seed(db)
    remove(db, str(tmp_path))
    vessel(db, first_seen=T0)  # the feed sends the vessel again, a late event arrives
    call(db, arrival=T0 + timedelta(days=9))
    record_vessel_changes(db, NOW)
    ensure_stub_vessels(db)
    publish_events(db, NOW)
    assert count(db, "vessel_history") == 0 and count(db, "fact_port_call") == 0


def test_a_bounded_period_keeps_the_registry_identity(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=30))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=30))
    call(db, arrival=T0 + timedelta(days=10))
    publish_events(db, T0 + timedelta(days=20))
    remove(db, str(tmp_path), since=T0 + timedelta(days=5), until=T0 + timedelta(days=13))
    assert db.execute("SELECT imo, mmsi, name FROM dim_vessel").fetchall() == [
        (IMO, MMSI, "Alpha")]
    assert count(db, "fact_port_call") == 0


def test_event_boundaries_are_half_open_overlaps(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=30))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=30))
    since, until = T0 + timedelta(days=5), T0 + timedelta(days=13)
    call(db, arrival=since - timedelta(hours=1), hours=2)   # overlaps since: goes
    call(db, arrival=since - timedelta(hours=5), hours=5)   # ends exactly at since: stays
    call(db, arrival=until, hours=2)                        # starts exactly at until: stays
    call(db, arrival=until - timedelta(hours=1), hours=3)   # overlaps until: goes
    publish_events(db, T0 + timedelta(days=20))
    remove(db, str(tmp_path), since=since, until=until)
    kept = db.execute("SELECT arrival_ts FROM fact_port_call ORDER BY 1").fetchall()
    assert kept == [(since - timedelta(hours=5),), (until,)]
    left = db.execute("SELECT arrival_ts FROM port_calls ORDER BY 1").fetchall()
    assert left == kept  # the operational rows follow the same rule


def test_positions_at_the_boundaries(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=30))
    since, until = T0 + timedelta(days=5), T0 + timedelta(days=13)
    for ts in (since - timedelta(seconds=1), since, until - timedelta(seconds=1), until):
        bronze(db, MMSI, ts)
        silver(db, MMSI, ts)
    remove(db, str(tmp_path), since=since, until=until)
    for table in ("ais_positions", "silver_ais_positions"):
        kept = db.execute(f"SELECT ts FROM {table} ORDER BY 1").fetchall()
        assert kept == [(since - timedelta(seconds=1),), (until,)], table


def test_a_late_event_overlapping_a_closed_period_is_never_published(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=30))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=30))
    since, until = T0 + timedelta(days=5), T0 + timedelta(days=13)
    remove(db, str(tmp_path), since=since, until=until)
    call(db, arrival=since + timedelta(days=1), closed=False)  # still open at the purge
    db.execute("UPDATE port_calls SET departure_ts = arrival_ts + INTERVAL 3 HOUR")  # closes later
    call(db, arrival=until + timedelta(days=1))  # outside the period
    publish_events(db, NOW)
    assert db.execute("SELECT arrival_ts FROM fact_port_call").fetchall() == [
        (until + timedelta(days=1),)]


def test_applying_a_finished_request_again_deletes_nothing(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    prep, first = remove(db, str(tmp_path))
    again = apply_removal(db, str(tmp_path), prep, NOW)
    assert again["complete"] and sum(again["deleted"].values()) == 0
    assert again["snapshot_files_rewritten"] == 0
    statuses = {row[0] for row in db.execute(
        "SELECT status FROM removal_actions WHERE attempt = 2").fetchall()}
    assert statuses == {"unchanged"}


def test_a_missing_snapshot_file_keeps_the_request_incomplete_until_a_rerun(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    target = tmp_path / "gold/snapshot=2026-12-07/fact_port_call.parquet"
    moved = tmp_path / "away.parquet"
    target.rename(moved)
    prep, done = remove(db, str(tmp_path))
    dim = str(tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet")
    assert done["complete"] is False and done["snapshot_files_failed"] == [str(target), dim]
    assert db.execute(  # the dimension waits, so the retry can still map the facts
        "SELECT detail FROM removal_actions WHERE target = ?", [dim]).fetchone()[0].startswith(
        "deferred")
    assert count(db, "removal_requests", "WHERE redaction_run IS NULL") == 1
    assert [p["request_id"] for p in pending_requests(db)] == [prep["request_id"]]
    moved.rename(target)  # the file is back (R2 reachable again)
    (retried,) = complete_pending_removals(db, str(tmp_path), NOW)
    assert retried["complete"] is True
    assert db.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0] == 0
    assert pending_requests(db) == []


def test_other_vessels_are_untouched_by_a_removal(db, tmp_path):
    seed(db)
    vessel(db, mmsi=OTHER, imo=9000002, name="Other", first_seen=T0 - timedelta(days=2))
    record_vessel_changes(db, T0)
    call(db, mmsi=OTHER, arrival=T0 + timedelta(days=3))
    publish_events(db, T0 + timedelta(days=4))
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    remove(db, str(tmp_path))
    assert count(db, "fact_port_call") == 1
    assert db.execute("SELECT name FROM dim_vessel").fetchall() == [("Other",)]
    uri = str(tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet")
    assert db.execute("SELECT name FROM read_parquet(?)", [uri]).fetchall() == [("Other",)]


def test_a_new_mmsi_of_the_same_imo_is_covered_from_then_on(db, tmp_path):
    seed(db)
    remove(db, str(tmp_path))  # whole vessel, by IMO
    vessel(db, mmsi=OTHER, flag="SE", first_seen=NOW)  # the ship reappears under a new MMSI
    record_vessel_changes(db, NOW)
    assert count(db, "vessel_history") == 0


def test_expired_blocks_are_released_but_plain_blocks_stay(db, tmp_path):
    vessel(db, first_seen=T0)
    entry = {"mmsi": MMSI, "requested_at": NOW, "reason": "x", "source": "mail",
             "removal": removal(since=T0, until=NOW + timedelta(days=1))}
    prepare_removal(db, entry, NOW)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'request'), (?, 'plain')",
               [MMSI, OTHER])
    assert release_expired_blocks(db, NOW) == 0
    assert release_expired_blocks(db, NOW + timedelta(days=2)) == 1
    assert [row[0] for row in db.execute("SELECT mmsi FROM mmsi_blocklist").fetchall()] == [OTHER]


def test_requester_data_is_cleared_after_three_years_but_the_register_stays(db, tmp_path):
    seed(db)
    remove(db, str(tmp_path))
    assert prune_requester_data(db, NOW + timedelta(days=3 * 365 - 1)) == 0
    assert prune_requester_data(db, NOW + timedelta(days=3 * 365 + 1)) == 1
    row = db.execute(
        "SELECT decision, justification_category, justification_text, requester_contact "
        "FROM removal_requests"
    ).fetchone()
    assert row == ("granted", "owner_request", None, None)


def test_two_mmsis_with_the_same_imo_give_one_current_version(db):
    vessel(db, mmsi=MMSI, first_seen=T0)
    vessel(db, mmsi=OTHER, flag="SE", first_seen=T0)  # the old MMSI row is still in vessels
    db.execute("UPDATE vessels SET last_updated_at = ? WHERE mmsi = ?", [T0, MMSI])
    db.execute("UPDATE vessels SET last_updated_at = ? WHERE mmsi = ?",
               [T0 + timedelta(days=1), OTHER])
    assert record_vessel_changes(db, NOW) == 1
    assert record_vessel_changes(db, NOW + timedelta(days=1)) == 0  # no flip-flop
    assert db.execute("SELECT mmsi FROM dim_vessel").fetchall() == [(OTHER,)]


def test_an_old_tombstone_schema_is_migrated():
    db = duckdb.connect(":memory:")
    migrate(db)
    db.execute("CREATE TABLE vessel_history (vessel_key VARCHAR PRIMARY KEY, identity_key VARCHAR "
               "NOT NULL, imo BIGINT, mmsi BIGINT, name VARCHAR, callsign VARCHAR, flag_iso2 "
               "VARCHAR, vessel_category VARCHAR, glec_vessel_class VARCHAR, length_m DOUBLE, "
               "beam_m DOUBLE, gross_tonnage INTEGER, draught_m DOUBLE, is_stub BOOLEAN NOT NULL "
               "DEFAULT FALSE, observed_at TIMESTAMP NOT NULL, redaction_id VARCHAR)")
    db.execute("CREATE TABLE enrichment_attempts (mmsi BIGINT)")
    ensure_gold_views(db)
    columns = {r[0] for r in db.execute("DESCRIBE vessel_history").fetchall()}
    assert "redaction_id" not in columns
    assert count(db, "information_schema.tables", "WHERE table_name = 'enrichment_attempts'") == 0
    db.close()


# --- 6. aggregates ---------------------------------------------------------------------------


def fleet_calls(db, n, week_monday, port_id="UN:FIHEL", category="Cargo", length=150,
                first_mmsi=231000000):
    for i in range(n):
        mmsi = first_mmsi + i
        vessel(db, mmsi=mmsi, imo=9000000 + (mmsi // 1000000 - 230) * 100000 + mmsi % 1000000,
               name=f"V{i}", category=category,
               first_seen=week_monday - timedelta(days=30), length=length)
        call(db, mmsi=mmsi, arrival=datetime.combine(week_monday, datetime.min.time())
             + timedelta(days=1, hours=i), port_id=port_id)


def test_weekly_cells_are_suppressed_again_after_a_removal(db, tmp_path):
    port(db)
    port(db, "UN:SESTO")
    monday = date(2026, 11, 2)
    fleet_calls(db, 5, monday)                                           # kept
    fleet_calls(db, 4, monday, port_id="UN:SESTO", first_mmsi=232000000)  # suppressed
    record_vessel_changes(db, datetime(2026, 10, 1))
    publish_events(db, datetime(2026, 11, 20))
    result = aggregate_weeks(db, today=date(2026, 12, 15), now=NOW)
    assert result == {"weeks": 1, "cells": 1, "suppressed_cells": 1}
    row = db.execute("SELECT week_start, vessel_category, length_band, vessels, port_calls, "
                     "dwell_hours FROM agg_port_activity").fetchone()
    assert row == (monday, "Cargo", "100-200 m", 5, 5, 15.0)
    assert db.execute("SELECT cells, suppressed_cells FROM agg_weeks").fetchone() == (1, 1)
    day = date(2026, 12, 14)
    build_snapshot(db, str(tmp_path), day)
    uri = snapshot_uri(str(tmp_path), day, "agg_port_activity")
    remove(db, str(tmp_path), mmsi=231000000, imo=None)
    assert aggregate_weeks(db, today=date(2026, 12, 22), now=NOW)["weeks"] == 0
    assert count(db, "agg_port_activity") == 0
    assert db.execute("SELECT cells, suppressed_cells FROM agg_weeks").fetchone() == (0, 2)
    assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone() == (0,)


def test_plain_block_updates_week_and_snapshot_even_when_cell_count_is_unchanged(writer, tmp_path):
    db = writer.db
    settings = settings_for(tmp_path)
    port(db)
    fleet_calls(db, 6, date(2026, 11, 2))
    record_vessel_changes(db, datetime(2026, 10, 1))
    publish_events(db, datetime(2026, 11, 20))
    aggregate_weeks(db, today=date(2026, 12, 15))
    day = date(2026, 12, 14)
    build_snapshot(db, settings.lake_base_uri, day)
    uri = snapshot_uri(settings.lake_base_uri, day, "agg_port_activity")
    writer.add_blocklist([blocklist.make_entry(231000000, "test", "test")])
    for _ in range(2):
        blocklist.run_purge(writer, settings, lake=False)
        fields = "SELECT vessels, port_calls, dwell_hours FROM "
        assert db.execute(fields + "agg_port_activity").fetchall() == [(5, 5, 15)]
        assert db.execute(fields + "read_parquet(?)", [uri]).fetchall() == [(5, 5, 15)]


def test_a_week_is_aggregated_only_after_the_grace_period(db):
    port(db)
    monday = date(2026, 12, 7)
    fleet_calls(db, 5, monday)
    record_vessel_changes(db, datetime(2026, 11, 1))
    publish_events(db, NOW)
    assert aggregate_weeks(db, today=date(2026, 12, 15))["weeks"] == 0  # closed, but too recent
    assert aggregate_weeks(db, today=date(2026, 12, 29))["weeks"] == 1


def test_snapshots_include_the_aggregates(db, tmp_path):
    port(db)
    fleet_calls(db, 5, date(2026, 11, 2))
    record_vessel_changes(db, datetime(2026, 10, 1))
    publish_events(db, datetime(2026, 11, 20))
    aggregate_weeks(db, today=date(2026, 12, 15))
    counts = build_snapshot(db, str(tmp_path), date(2026, 12, 14))
    assert counts["agg_port_activity"] == 1


# --- 7. the CLI and the running service -------------------------------------------------------


def cli_settings(tmp_path, monkeypatch):
    settings = settings_for(tmp_path)
    monkeypatch.setenv("DUCKDB_PATH", str(settings.duckdb_path))
    monkeypatch.setenv("LAKE_PATH", str(tmp_path / "lake"))
    monkeypatch.setenv("BLOCKLIST_SPOOL_DIR", str(tmp_path / "spool"))
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(Settings, "model_config", {**Settings.model_config, "env_file": None})
    return settings


def test_cli_records_a_removal_by_imo_with_a_period_and_blocks_while_it_is_open(
    tmp_path, monkeypatch, capsys
):
    settings = cli_settings(tmp_path, monkeypatch)
    writer = BatchWriter.open(settings)
    try:
        ensure_gold_views(writer.db)
        vessel(writer.db, first_seen=T0 - timedelta(days=1))
        port(writer.db)
        call(writer.db)
        bronze(writer.db, MMSI, T0 - timedelta(days=60))
        bronze(writer.db, MMSI, T0)
    finally:
        writer.db.close()
    monkeypatch.setattr("sys.argv", [
        "blocklist", "add", "--imo", str(IMO), "--reason", "owner request", "--source", "mail",
        "--justification-category", "owner_request", "--since", "2026-11-20",
        "--verification", "email proof", "--requester-contact", "owner@example.org",
    ])
    blocklist.main()
    assert "until further notice" in capsys.readouterr().out
    writer = BatchWriter.open(settings)
    try:
        db = writer.db
        assert count(db, "ais_positions") == 1  # the ping from before "since" stays
        assert count(db, "vessels") == 0 and count(db, "port_calls") == 0
        assert writer.blocklisted() == [MMSI]
        register = db.execute(
            "SELECT mmsi, imo, period_start, period_end, resolved_mmsis, decision "
            "FROM removal_requests"
        ).fetchone()
        assert register == (None, IMO, datetime(2026, 11, 20), None, str(MMSI), "granted")
    finally:
        writer.db.close()


def test_cli_with_a_closed_period_purges_but_does_not_block(tmp_path, monkeypatch, capsys):
    settings = cli_settings(tmp_path, monkeypatch)
    writer = BatchWriter.open(settings)
    try:
        ensure_gold_views(writer.db)
        vessel(writer.db, first_seen=T0 - timedelta(days=1))
        bronze(writer.db, MMSI, datetime(2026, 5, 10))
        bronze(writer.db, MMSI, datetime(2026, 8, 10))
    finally:
        writer.db.close()
    monkeypatch.setattr("sys.argv", [
        "blocklist", "add", "--mmsi", str(MMSI), "--reason", "sold",
        "--justification-category", "owner_request", "--since", "2026-05-01",
        "--until", "2026-06-01",
    ])
    blocklist.main()
    assert "no ingestion block" in capsys.readouterr().out
    writer = BatchWriter.open(settings)
    try:
        assert writer.blocklisted() == []
        assert count(writer.db, "ais_positions") == 1 and count(writer.db, "vessels") == 1
    finally:
        writer.db.close()


def test_cli_rejects_missing_targets_and_periods_without_a_category(tmp_path, monkeypatch):
    cli_settings(tmp_path, monkeypatch)
    for argv in (
        ["blocklist", "add", "--reason", "x"],
        ["blocklist", "add", "--mmsi", str(MMSI), "--reason", "x", "--since", "2026-01-01"],
        ["blocklist", "add", "--mmsi", str(MMSI), "--reason", "x", "--mode", "delete"],
    ):
        monkeypatch.setattr("sys.argv", argv)
        with pytest.raises(SystemExit):
            blocklist.main()


def test_cli_retry_finishes_incomplete_requests(tmp_path, monkeypatch, capsys):
    settings = cli_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.argv", ["blocklist", "retry"])
    blocklist.main()  # no register yet: nothing to do
    assert '"retried": []' in capsys.readouterr().out
    writer = BatchWriter.open(settings)
    writer.db.close()


def test_a_removal_by_imo_survives_the_spool_to_the_running_service(tmp_path):
    settings = settings_for(tmp_path)
    entry = blocklist.make_entry(None, "owner request", "mail", removal=removal(
                                 since=datetime(2026, 5, 1), until=None))
    blocklist.spool_entry(settings, entry)
    entries, purge = blocklist.drain_spool(settings)
    assert purge is False and entries[0]["mmsi"] is None and entries[0]["removal"]["imo"] == IMO
    assert entries[0]["removal"]["since"] == datetime(2026, 5, 1)
    with pytest.raises(ValueError):
        blocklist.make_entry(None, "x", "mail")


def test_the_running_service_applies_a_spooled_removal(tmp_path):
    settings = settings_for(tmp_path)
    writer = BatchWriter.open(settings)
    store = LiveStore(writer)
    try:
        ensure_gold_views(writer.db)
        vessel(writer.db, first_seen=T0 - timedelta(days=1))
        port(writer.db)
        call(writer.db)
        bronze(writer.db, MMSI, T0)
        record_vessel_changes(writer.db, T0)
        publish_events(writer.db, T0 + timedelta(days=1))
        entry = blocklist.make_entry(MMSI, "owner request", "mail", removal=removal())
        blocklist.spool_entry(settings, entry)

        async def once():
            stop = asyncio.Event()
            task = asyncio.create_task(blocklist.sync(store, settings, stop))
            await asyncio.sleep(1.0)
            stop.set()
            await task

        asyncio.run(once())
        assert count(writer.db, "ais_positions") == 0 and count(writer.db, "vessels") == 0
        assert count(writer.db, "fact_port_call") == 0 and count(writer.db, "vessel_history") == 0
        assert writer.blocklisted() == [MMSI]
        assert count(writer.db, "removal_requests", "WHERE redaction_run IS NOT NULL") == 1
    finally:
        writer.db.close()


# --- the Gold job ---------------------------------------------------------------------------


def test_job_runs_every_gold_step_and_snapshots_once(writer, tmp_path):
    now = datetime.now(UTC).replace(tzinfo=None)
    vessel(writer.db, first_seen=now - timedelta(days=5))
    port(writer.db)
    call(writer.db, arrival=now - timedelta(days=2))
    call(writer.db, mmsi=OTHER, arrival=now - timedelta(days=2))  # an unknown vessel: a stub
    settings = settings_for(tmp_path, gold_snapshot_interval_days=7)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "vessel_history") == 2
    assert count(writer.db, "vessel_history", "WHERE is_stub") == 1
    assert count(writer.db, "fact_port_call") == 2
    assert count(writer.db, "gold_snapshot") == 1
    make_silver_gold_job(writer, settings)()  # not due again, nothing is rewritten
    assert count(writer.db, "gold_snapshot") == 1


def test_job_publishes_analysis_only_once_the_method_change_is_complete(
    writer, tmp_path, monkeypatch,
):
    from app.db import gold

    def unfinished(serialized, **_):
        raise ValueError("No reference legs yet for the method migration")

    settings = settings_for(tmp_path)
    monkeypatch.setattr(gold, "apply_emission_method", unfinished)
    make_silver_gold_job(writer, settings)()
    assert not table_exists(writer.db, "analysis_runs") or count(writer.db, "analysis_runs") == 0
    monkeypatch.setattr(gold, "apply_emission_method", lambda serialized, **_: None)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "analysis_runs") == 1


def test_failed_analysis_rebuild_still_writes_the_gold_snapshot(writer, tmp_path, monkeypatch):
    from app.db import gold

    monkeypatch.setattr(gold, "run_analysis", lambda serialized: 1 / 0)
    make_silver_gold_job(writer, settings_for(tmp_path, gold_snapshot_interval_days=7))()
    assert count(writer.db, "gold_snapshot") == 1


def test_job_prunes_old_silver_after_its_first_snapshot(writer, tmp_path):
    ensure_schema(writer.db)
    silver(writer.db, MMSI, datetime(2020, 1, 1))
    settings = settings_for(tmp_path, silver_retention_days=90)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "gold_snapshot") == 1
    assert count(writer.db, "silver_ais_positions") == 0


def test_job_snapshots_early_when_silver_reaches_the_cap_uncovered(writer, tmp_path):
    ensure_schema(writer.db)
    today = datetime.now(UTC).replace(tzinfo=None)
    snapshot_row(writer.db, today - timedelta(days=100), today.date() - timedelta(days=2))
    silver(writer.db, MMSI, today - timedelta(days=95))
    silver(writer.db, MMSI, today - timedelta(days=5))
    settings = settings_for(tmp_path, gold_snapshot_interval_days=7)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "gold_snapshot") == 2  # not due for 5 more days, written anyway
    assert count(writer.db, "silver_ais_positions") == 1


def test_job_prunes_silver_even_when_the_run_fails(writer, tmp_path, monkeypatch):
    from app.db import gold

    ensure_schema(writer.db)
    silver(writer.db, MMSI, datetime.now(UTC).replace(tzinfo=None) - timedelta(days=95))
    monkeypatch.setattr(gold, "record_vessel_changes", lambda db: 1 / 0)
    make_silver_gold_job(writer, settings_for(tmp_path))()
    assert count(writer.db, "gold_snapshot") == 0
    assert count(writer.db, "silver_ais_positions") == 0


def test_the_prune_job_alone_applies_the_cap(writer, tmp_path):
    ensure_schema(writer.db)
    now = datetime.now(UTC).replace(tzinfo=None)
    silver(writer.db, MMSI, now - timedelta(days=95))
    silver(writer.db, MMSI, now - timedelta(days=5))
    bronze(writer.db, MMSI, now - timedelta(days=5))
    make_silver_prune_job(writer, settings_for(tmp_path))()
    assert count(writer.db, "silver_ais_positions") == 1
    assert count(writer.db, "ais_positions") == 1
    assert count(writer.db, "gold_snapshot") == 0  # the prune job never writes Gold


# --- stay rule corrections --------------------------------------------------------------------

def at_rest(db, start, hours, mmsi=MMSI, stray_every=None):
    """A ship lying still for `hours` from `start`, one ping a minute; every `stray_every`-th ping
    is a single GPS jump of 700 m."""
    rows = []
    for i in range(int(hours * 60)):
        north = 700.0 if stray_every and i % stray_every == stray_every - 1 else (i % 7) * 2.0
        rows.append((mmsi, start + timedelta(minutes=i), 60.0 + north / 111_195.0, 24.0, 0.1,
                     None, None, None, "digitraffic"))  # fmt: skip
    db.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, cog_deg,"
        " heading_deg, nav_status, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows,
    )


def sail_away(db, start, mmsi=MMSI):
    db.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, source)"
        " VALUES (?, ?, ?, 24.0, 8.0, 'digitraffic')",
        [(mmsi, start + timedelta(minutes=i), 60.0 + 0.01 * (i + 1)) for i in range(4)],
    )


def old_rules_build(writer, start, end):
    """Silver and the stays as an older rule set built them (each stray splits the stay)."""
    from app.engines.drift import DriftConfig

    DriftPipeline(writer, DriftConfig(stray_tolerance=False)).run(start, end)
    vessel(writer.db, length=100, ship_type=70)
    writer.serialized(ensure_stub_vessels)
    writer.serialized(lambda db: publish_events(db, NOW))


def to_lake(db, base, hour):
    """Move one hour of Bronze to a lake file, as the hourly flush and the 48 h prune do."""
    path = base / "ais" / f"dt={hour:%Y-%m-%d}" / f"hour={hour:%H}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    db.execute(f"COPY (SELECT * FROM ais_positions WHERE ts >= ? AND ts < ?) TO '{path}'",
               [hour, hour + timedelta(hours=1)])  # fmt: skip
    db.execute("DELETE FROM ais_positions WHERE ts >= ? AND ts < ?",
               [hour, hour + timedelta(hours=1)])  # fmt: skip
    db.execute("INSERT INTO lake_watermarks (dataset, last_flushed_ts, last_flush_uri)"
               " VALUES (?, ?, ?)", [f"ais_positions/dt={hour:%Y-%m-%d}/hour={hour:%H}",
                                     hour + timedelta(hours=1), str(path)])  # fmt: skip


def test_a_fresh_install_has_nothing_to_rebuild(writer):
    assert apply_stay_rules(writer, NOW) is None
    assert writer.db.execute("SELECT version, summary FROM silver_rules").fetchall() == [
        (STAY_RULES, "nothing to rebuild")
    ]
    assert apply_stay_rules(writer, NOW) is None


def test_new_stay_rules_rebuild_silver_stays_and_facts_once(writer, tmp_path):
    db = writer.db
    start = datetime(2026, 12, 14, 12)
    at_rest(db, start, 6, stray_every=90)
    sail_away(db, start + timedelta(hours=6))
    old_rules_build(writer, start, start + timedelta(hours=7))
    assert count(db, "fact_stay") == 4  # each stray split the stay
    db.execute("DELETE FROM silver_rules")  # built before the rules were versioned
    to_lake(db, tmp_path, start)  # the first hour has left the hot buffer

    summary = apply_stay_rules(writer, start + timedelta(hours=7))
    assert summary["lake_hours"] == 1 and summary["bronze_rows"] == 364
    assert (summary["stays_before"], summary["stays_after"]) == (4, 1)
    assert (summary["fact_stay_before"], summary["fact_stay_after"]) == (4, 1)
    (stay,) = db.execute("SELECT entered_at, departed_at FROM gold_stationary_stays").fetchall()
    assert stay == (start, start + timedelta(hours=6, minutes=-2))  # the last minute is a jump
    (fact,) = db.execute("SELECT entered_at, departed_at FROM fact_stay").fetchall()
    assert fact == stay
    assert db.execute("SELECT count(*) FROM information_schema.tables"
                      " WHERE table_name LIKE 'stay_rebuild%'").fetchone() == (0,)  # fmt: skip
    finished = db.execute("SELECT finished_at IS NOT NULL FROM silver_rules").fetchone()
    assert finished == (True,)
    assert apply_stay_rules(writer, start + timedelta(hours=8)) is None


def test_a_lake_hour_that_is_missing_stops_the_rebuild_before_any_change(writer, tmp_path):
    db = writer.db
    start = datetime(2026, 12, 14, 12)
    at_rest(db, start, 4, stray_every=90)
    old_rules_build(writer, start, start + timedelta(hours=4))
    db.execute("DELETE FROM silver_rules")
    to_lake(db, tmp_path, start)
    lost = db.execute("SELECT last_flush_uri FROM lake_watermarks").fetchone()[0]
    db.execute("DELETE FROM lake_watermarks")
    before = count(db, "silver_ais_positions"), count(db, "fact_stay")
    with pytest.raises(RuntimeError, match="neither the hot buffer nor the lake"):
        apply_stay_rules(writer, start + timedelta(hours=4))
    assert (count(db, "silver_ais_positions"), count(db, "fact_stay")) == before
    db.execute("INSERT INTO lake_watermarks (dataset, last_flushed_ts, last_flush_uri)"
               " VALUES ('ais_positions/dt=2026-12-14/hour=12', ?, ?)",
               [start + timedelta(hours=1), lost])  # fmt: skip
    assert apply_stay_rules(writer, start + timedelta(hours=4))["lake_hours"] == 1


def test_analysis_and_snapshot_wait_while_legs_wait_for_their_positions(
    writer, tmp_path, monkeypatch,
):
    # A method run with legs left for a retry would publish two method versions as one.
    from app.db import gold

    settings = settings_for(tmp_path)
    monkeypatch.setattr(gold, "apply_emission_method",
                        lambda serialized, **_: {"retry": {"a>b": 1}})  # fmt: skip
    make_silver_gold_job(writer, settings)()
    assert not table_exists(writer.db, "analysis_runs") or count(writer.db, "analysis_runs") == 0
    assert not table_exists(writer.db, "gold_snapshot") or count(writer.db, "gold_snapshot") == 0
    monkeypatch.setattr(gold, "apply_emission_method",
                        lambda serialized, **_: {"retry": {}, "repaired": 1})  # fmt: skip
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "analysis_runs") == 1


def test_a_retention_snapshot_is_deferred_too_while_legs_wait(writer, tmp_path, monkeypatch):
    # The snapshot would record legs under two method versions; it waits for the method run.
    from app.db import gold

    settings = settings_for(tmp_path)
    monkeypatch.setattr(gold, "apply_emission_method",
                        lambda serialized, **_: {"retry": {"a>b": 1}})  # fmt: skip
    monkeypatch.setattr(gold, "silver_needs_snapshot", lambda *_, **__: True)
    monkeypatch.setattr(gold, "snapshot_wanted", lambda *_: True)
    make_silver_gold_job(writer, settings)()
    assert not table_exists(writer.db, "gold_snapshot") or count(writer.db, "gold_snapshot") == 0


# --- operational safeguards of a long emission method run -------------------------------------


def test_the_silver_prune_has_its_own_schedule_also_when_the_job_is_on(tmp_path):
    # The prune ran only after the Silver/Gold job when the job was on: a 43-minute method run
    # (or any long step) kept positions past 90 days. It now runs every 15 minutes on its own.
    from app.db.gold import PRUNE_INTERVAL_MIN, prune_margin
    from app.main import periodic_jobs

    settings = settings_for(tmp_path, silver_gold_enabled=True)
    lake = type("Lake", (), {"flush": lambda: None, "snapshot": lambda: None,
                             "compact_niced": lambda: None})  # fmt: skip
    jobs = periodic_jobs(None, settings, lake, threading.Event())
    prunes = [interval for operation, interval in jobs if operation.__name__ == "silver_prune_job"]
    assert prunes == [PRUNE_INTERVAL_MIN] and PRUNE_INTERVAL_MIN <= 15
    # One interval plus as long again for the writer: deleted before day 90, not 6 h early.
    assert prune_margin(settings) == timedelta(minutes=2 * PRUNE_INTERVAL_MIN)


def test_positions_are_pruned_while_a_method_run_is_in_progress(tmp_path, monkeypatch):
    from app.db import gold

    settings = settings_for(tmp_path, silver_gold_enabled=True)
    writer = BatchWriter.open(settings)
    try:
        ensure_gold_views(writer.db)
        ensure_schema(writer.db)
        now = datetime.now(UTC).replace(tzinfo=None)
        silver(writer.db, MMSI, now - timedelta(days=90, minutes=-10))  # 90 days in 10 min
        silver(writer.db, MMSI, now - timedelta(days=30))
        running, release = threading.Event(), threading.Event()

        def long_run(serialized, **_):
            running.set()
            assert release.wait(30)
            return None

        monkeypatch.setattr(gold, "apply_emission_method", long_run)
        job = threading.Thread(target=gold.make_silver_gold_job(writer, settings))
        job.start()
        assert running.wait(30)
        # The method run is under way (the job holds HEAVY_JOBS against compaction); the prune
        # on its own schedule must not wait for it.
        prune = threading.Thread(target=gold.make_silver_prune_job(writer, settings))
        prune.start()
        prune.join(10)
        finished = not prune.is_alive()
        release.set()
        job.join(30)
        prune.join(30)
        assert finished, "the prune waited for the Silver/Gold job"
        assert count(writer.db, "silver_ais_positions") == 1
    finally:
        writer.db.close()
