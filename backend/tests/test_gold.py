"""Gold: versioned vessels, hashed keys, dated snapshots, Silver prune guard, removals.

Every test uses its own in-memory or temporary DuckDB and lake folder, and never reads ``.env``.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta

import duckdb
import httpx
import pytest

from app import blocklist
from app.config import Settings
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema
from app.db.gold import (
    FACT_KEY,
    FACTS,
    build_snapshot,
    ensure_gold_views,
    ensure_stub_vessels,
    make_silver_gold_job,
    publish_events,
    record_vessel_changes,
    snapshot_due,
    snapshot_uri,
)
from app.db.lake_flusher import LakeFlusher
from app.db.removal import (
    apply_removal,
    covers_now,
    prepare_removal,
    prune_requester_data,
    purge_request,
    resolve_targets,
    validate_removal,
)
from app.db.writer import BatchWriter, prune_silver, purge_mmsis, removal_windows
from app.ingestion import vessel_backfill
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


# --- 3b. the Silver prune guard ------------------------------------------------------------


def test_silver_is_not_pruned_without_a_snapshot(db):
    silver(db, MMSI, NOW - timedelta(days=200))
    assert prune_silver(db, 90, now=NOW) == 0
    assert count(db, "silver_ais_positions") == 1


def test_silver_is_pruned_only_when_old_enough_and_covered_by_a_snapshot(db):
    seed(db)
    silver(db, MMSI, NOW - timedelta(days=100))
    silver(db, MMSI, NOW - timedelta(days=95))
    silver(db, MMSI, NOW - timedelta(days=50))
    db.execute(
        "INSERT INTO gold_snapshot VALUES (?, ?, ?, '{}')",
        [date(2026, 12, 1), NOW, NOW - timedelta(days=97)],
    )
    assert prune_silver(db, 90, now=NOW) == 1
    assert count(db, "silver_ais_positions") == 2
    assert count(db, "fact_port_call") == 1  # Gold is never pruned


def test_prune_before_silver_exists_is_a_no_op():
    db = duckdb.connect(":memory:")
    migrate(db)
    assert prune_silver(db, 90, now=NOW) == 0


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
    assert removal_windows(db, [MMSI]) == {}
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


# --- 5. removal ------------------------------------------------------------------------------


def removal(mode="tombstone", **extra):
    return {"mode": mode, "justification_category": "owner_request",
            "verification_method": "ownership verified by email", "imo": IMO,
            "justification_text": "owner asked", "requester_contact": "owner@example.org"} | extra


def remove(db, base, mode="tombstone", mmsi=MMSI, now=NOW, **extra):
    entry = {"mmsi": mmsi, "requested_at": now, "reason": "x", "source": "mail",
             "removal": removal(mode, **extra)}
    prep = prepare_removal(db, entry, now)
    purge_request(db, prep, now)
    return prep, apply_removal(db, base, prep, now)


def test_validation_rejects_unknown_modes_categories_and_bad_periods():
    with pytest.raises(ValueError):
        validate_removal({"mode": "erase", "justification_category": "other"})
    with pytest.raises(ValueError):
        validate_removal({"mode": "delete", "justification_category": "because"})
    with pytest.raises(ValueError, match="before"):
        validate_removal({"justification_category": "other", "since": "2026-05-01",
                          "until": "2026-04-01"})
    ok = validate_removal({"justification_category": "other", "since": "2026-04-01T00:00:00+00:00"})
    assert ok["mode"] == "tombstone" and ok["since"] == datetime(2026, 4, 1) and ok["until"] is None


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


def test_tombstone_empties_identity_but_keeps_type_size_flag_and_the_index(db, tmp_path):
    seed(db)
    db.execute("UPDATE vessels SET length_m = 200, beam_m = 30, gross_tonnage = 40000, "
               "draught_m = 9, glec_vessel_class = 'bulk_carrier'")
    record_vessel_changes(db, T0)
    silver(db, MMSI, NOW)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    (key,) = db.execute("SELECT vessel_key FROM dim_vessel").fetchone()
    prep, done = remove(db, str(tmp_path))
    assert done["mode"] == "tombstone" and done["vessel_versions"] == 1
    assert count(db, "silver_ais_positions") == 0 and count(db, "vessels") == 0
    assert count(db, "port_calls") == 0 and count(db, "voyages") == 0
    assert count(db, "fact_port_call") == 1 and count(db, "fact_voyage") == 1
    row = db.execute(
        "SELECT vessel_key, imo, mmsi, name, callsign, flag_iso2, vessel_category, length_m, "
        "beam_m, gross_tonnage, draught_m, redaction_id FROM dim_vessel"
    ).fetchone()
    assert row == (key, None, None, None, None, "FI", "Cargo", 200, 30, 40000, 9,
                   done["request_id"])
    dim = tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet"
    assert db.execute(
        "SELECT vessel_key, mmsi, name, flag_iso2, length_m, redaction_id FROM read_parquet(?)",
        [str(dim)],
    ).fetchone() == (key, None, None, "FI", 200, done["request_id"])
    assert done["snapshot_files_rewritten"] == 1
    register = db.execute(
        "SELECT decision, justification_category, verification_method, requester_contact, "
        "resolved_mmsis, imo FROM removal_requests"
    ).fetchone()
    assert register == ("granted_tombstone", "owner_request", "ownership verified by email",
                        "owner@example.org", str(MMSI), IMO)


def test_tombstone_publishes_closed_events_before_the_operational_rows_go(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=1))
    port(db)
    call(db)
    remove(db, str(tmp_path))
    assert count(db, "fact_port_call") == 1
    assert db.execute("SELECT vessel_key FROM fact_port_call").fetchone()[0] is not None


def test_delete_mode_removes_the_vessel_from_gold_and_the_snapshots(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    prep, done = remove(db, str(tmp_path), mode="delete")
    for table in ("fact_port_call", "fact_stay", "fact_voyage", "vessel_history"):
        assert count(db, table) == 0
    for name in ("dim_vessel", "fact_port_call", "fact_stay", "fact_voyage"):
        uri = str(tmp_path / f"gold/snapshot=2026-12-07/{name}.parquet")
        assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0] == 0
    assert done["snapshot_files_rewritten"] == 4
    assert db.execute("SELECT decision FROM removal_requests").fetchone()[0] == "granted_delete"


def test_other_vessels_are_untouched_by_a_removal(db, tmp_path):
    seed(db)
    vessel(db, mmsi=OTHER, imo=9000002, name="Other", first_seen=T0 - timedelta(days=2))
    record_vessel_changes(db, T0)
    call(db, mmsi=OTHER, arrival=T0 + timedelta(days=3))
    publish_events(db, T0 + timedelta(days=4))
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    remove(db, str(tmp_path), mode="delete")
    assert count(db, "fact_port_call") == 1
    assert db.execute("SELECT name FROM dim_vessel").fetchall() == [("Other",)]
    uri = str(tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet")
    assert db.execute("SELECT name FROM read_parquet(?)", [uri]).fetchall() == [("Other",)]


def test_a_period_limits_what_a_delete_removes(db, tmp_path):
    vessel(db, first_seen=T0 - timedelta(days=30))
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=30))
    for days in (0, 10, 20):
        call(db, arrival=T0 + timedelta(days=days))
        bronze(db, MMSI, T0 + timedelta(days=days))
    publish_events(db, T0 + timedelta(days=30))
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    since, until = T0 + timedelta(days=5), T0 + timedelta(days=13)
    prep, done = remove(db, str(tmp_path), mode="delete", since=since, until=until)
    assert covers_now(prep["until"], NOW) is False
    remaining = db.execute("SELECT arrival_ts FROM fact_port_call ORDER BY 1").fetchall()
    assert remaining == [(T0,), (T0 + timedelta(days=20),)]
    assert count(db, "ais_positions") == 2 and count(db, "vessels") == 1
    uri = str(tmp_path / "gold/snapshot=2026-12-07/fact_port_call.parquet")
    assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0] == 2
    # The version overlaps the period, so it loses its identity: the version is the smallest unit.
    assert db.execute("SELECT name FROM dim_vessel").fetchone() == (None,)


def test_requester_data_is_cleared_after_three_years_but_the_register_stays(db, tmp_path):
    seed(db)
    remove(db, str(tmp_path))
    assert prune_requester_data(db, NOW + timedelta(days=3 * 365 - 1)) == 0
    assert prune_requester_data(db, NOW + timedelta(days=3 * 365 + 1)) == 1
    row = db.execute(
        "SELECT decision, justification_category, justification_text, requester_contact "
        "FROM removal_requests"
    ).fetchone()
    assert row == ("granted_tombstone", "owner_request", None, None)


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
        "--mode", "tombstone", "--justification-category", "owner_request",
        "--since", "2026-11-20", "--verification", "email proof",
        "--requester-contact", "owner@example.org",
    ])
    blocklist.main()
    assert "until further notice" in capsys.readouterr().out
    writer = BatchWriter.open(settings)
    try:
        db = writer.db
        assert count(db, "ais_positions") == 1  # the ping from before "since" stays
        assert count(db, "vessels") == 0 and count(db, "fact_port_call") == 1
        assert writer.blocklisted() == [MMSI]
        register = db.execute(
            "SELECT mmsi, imo, period_start, period_end, resolved_mmsis FROM removal_requests"
        ).fetchone()
        assert register == (None, IMO, datetime(2026, 11, 20), None, str(MMSI))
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
        "blocklist", "add", "--mmsi", str(MMSI), "--reason", "sold", "--mode", "delete",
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


def test_cli_rejects_missing_targets_and_periods_without_a_mode(tmp_path, monkeypatch):
    cli_settings(tmp_path, monkeypatch)
    for argv in (
        ["blocklist", "add", "--reason", "x"],
        ["blocklist", "add", "--mmsi", str(MMSI), "--reason", "x", "--since", "2026-01-01"],
        ["blocklist", "add", "--mmsi", str(MMSI), "--reason", "x", "--mode", "delete"],
    ):
        monkeypatch.setattr("sys.argv", argv)
        with pytest.raises(SystemExit):
            blocklist.main()


def test_a_removal_by_imo_survives_the_spool_to_the_running_service(tmp_path):
    settings = settings_for(tmp_path)
    entry = blocklist.make_entry(None, "owner request", "mail", removal=removal("delete",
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
        entry = blocklist.make_entry(MMSI, "owner request", "mail", removal=removal("tombstone"))
        blocklist.spool_entry(settings, entry)

        async def once():
            stop = asyncio.Event()
            task = asyncio.create_task(blocklist.sync(store, settings, stop))
            await asyncio.sleep(1.0)
            stop.set()
            await task

        asyncio.run(once())
        assert count(writer.db, "ais_positions") == 0 and count(writer.db, "vessels") == 0
        assert count(writer.db, "fact_port_call") == 1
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


def test_job_prunes_old_silver_only_after_its_first_snapshot(writer, tmp_path):
    ensure_schema(writer.db)
    silver(writer.db, MMSI, datetime(2020, 1, 1))
    settings = settings_for(tmp_path, silver_retention_days=90)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "gold_snapshot") == 1
    assert count(writer.db, "silver_ais_positions") == 0


# --- the weekly static-data backfill ------------------------------------------------------------


def digitraffic_answer(mmsi, ship_type=70, name="Backfilled", imo=9111111):
    return {
        "callSign": "OHXX", "destination": "HELSINKI", "draught": 55, "eta": 0, "imo": imo,
        "mmsi": mmsi, "name": name, "posType": 1, "referencePointA": 100, "referencePointB": 40,
        "referencePointC": 10, "referencePointD": 10, "shipType": ship_type,
        "timestamp": 1_796_000_000_000,
    }


def backfill_env(tmp_path, handler):
    settings = settings_for(tmp_path, enrich_backfill_delay_s=0, enrich_backfill_batch=10)
    writer = BatchWriter.open(settings)
    ensure_gold_views(writer.db)
    store = LiveStore(writer)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return settings, writer, store, client


def test_backfill_fills_a_stub_through_the_open_digitraffic_endpoint(tmp_path):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=digitraffic_answer(MMSI))

    settings, writer, store, client = backfill_env(tmp_path, handler)
    try:
        port(writer.db)
        call(writer.db)
        record_vessel_changes(writer.db, T0)
        ensure_stub_vessels(writer.db)
        counts = asyncio.run(vessel_backfill.run_pass(
            store, settings, client, vessel_backfill.DigitrafficVessels()))
        asyncio.run(writer._flush())
        assert counts == {"asked": 1, "filled": 1, "not_found": 0, "failed": 0}
        assert seen == [f"https://meri.digitraffic.fi/api/ais/v1/vessels/{MMSI}"]
        assert writer.db.execute(
            "SELECT name, imo, callsign, ais_ship_type FROM vessels"
        ).fetchone() == ("Backfilled", 9111111, "OHXX", 70)
        # The next history pass records the data as a new version of the same ship.
        record_vessel_changes(writer.db, T0 + timedelta(days=1))
        assert count(writer.db, "vessel_history", "WHERE NOT is_stub") == 1
        # It is not asked about again inside the retry window.
        again = asyncio.run(vessel_backfill.run_pass(
            store, settings, client, vessel_backfill.DigitrafficVessels()))
        assert again["asked"] == 0 and len(seen) == 1
    finally:
        writer.db.close()


def test_backfill_skips_blocklisted_vessels_and_privacy_excluded_types(tmp_path):
    asked = []

    def handler(request):
        mmsi = int(str(request.url).rsplit("/", 1)[1])
        asked.append(mmsi)
        return httpx.Response(200, json=digitraffic_answer(mmsi, ship_type=37))  # leisure

    settings, writer, store, client = backfill_env(tmp_path, handler)
    try:
        vessel(writer.db, mmsi=MMSI, name=None, imo=None)
        vessel(writer.db, mmsi=OTHER, name=None, imo=None)
        writer.db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
        counts = asyncio.run(vessel_backfill.run_pass(
            store, settings, client, vessel_backfill.DigitrafficVessels()))
        asyncio.run(writer._flush())
        assert asked == [OTHER] and counts["asked"] == 1
        # A leisure craft is forgotten by the privacy filter instead of being stored.
        assert OTHER not in store.vessels
        assert writer.db.execute(
            "SELECT count(*) FROM vessels WHERE mmsi = ? AND name IS NOT NULL", [OTHER]
        ).fetchone()[0] == 0
    finally:
        writer.db.close()


def test_backfill_records_not_found_and_stops_on_a_rate_limit(tmp_path):
    def handler(request):
        mmsi = int(str(request.url).rsplit("/", 1)[1])
        if mmsi == MMSI:
            return httpx.Response(404)
        if mmsi == OTHER:
            return httpx.Response(429, headers={"Retry-After": "60"})
        return httpx.Response(200, json=digitraffic_answer(mmsi))

    settings, writer, store, client = backfill_env(tmp_path, handler)
    try:
        for mmsi in (MMSI, OTHER, OTHER + 1):
            vessel(writer.db, mmsi=mmsi, name=None, imo=None)
        counts = asyncio.run(vessel_backfill.run_pass(
            store, settings, client, vessel_backfill.DigitrafficVessels()))
        assert counts == {"asked": 1, "filled": 0, "not_found": 1, "failed": 1}  # stopped at 429
        outcomes = dict(writer.db.execute(
            "SELECT mmsi, outcome FROM enrichment_attempts").fetchall())
        assert outcomes == {MMSI: "not_found"}  # the rate-limited one is retried next time
    finally:
        writer.db.close()


def test_backfill_is_due_weekly(db):
    assert vessel_backfill.is_due(db, "digitraffic_vessels", 7, NOW)
    db.execute("INSERT INTO enrichment_attempts VALUES (?, 'digitraffic_vessels', ?, 'filled')",
               [MMSI, NOW - timedelta(days=3)])
    assert not vessel_backfill.is_due(db, "digitraffic_vessels", 7, NOW)
    assert vessel_backfill.is_due(db, "digitraffic_vessels", 7, NOW + timedelta(days=5))

