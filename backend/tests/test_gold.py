import json
from datetime import UTC, date, datetime, timedelta

import duckdb
import pytest

from app import blocklist
from app.config import Settings
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema
from app.db.gold import (
    build_snapshot,
    ensure_gold_views,
    make_silver_gold_job,
    publish_events,
    record_vessel_changes,
    snapshot_due,
    snapshot_uri,
)
from app.db.removal import (
    apply_removal,
    prepare_removal,
    prune_requester_data,
    validate_removal,
)
from app.db.writer import BatchWriter, prune_silver, purge_mmsis

MMSI = 230000001
OTHER = 230000002
IMO = 9000001
T0 = datetime(2026, 12, 1, 12, 0)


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


def vessel(db, mmsi=MMSI, imo=IMO, name="Alpha", flag="FI", callsign="OH1", category="Cargo"):
    db.execute(
        "INSERT OR REPLACE INTO vessels (mmsi, imo, name, callsign, flag_iso2, vessel_category) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [mmsi, imo, name, callsign, flag, category],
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


def count(db, table, where=""):
    return db.execute(f"SELECT count(*) FROM {table} {where}").fetchone()[0]


def versions(db):
    return db.execute(
        "SELECT vessel_key, mmsi, name, flag_iso2, valid_from, valid_to, is_current "
        "FROM dim_vessel ORDER BY vessel_key"
    ).fetchall()


# --- 1. vessel history ---------------------------------------------------------------------


def test_first_record_creates_one_version_and_an_unchanged_vessel_adds_none(db):
    vessel(db)
    assert record_vessel_changes(db, T0) == 1
    assert record_vessel_changes(db, T0 + timedelta(days=1)) == 0
    (key, _, _, _, valid_from, valid_to, current) = versions(db)[0]
    assert valid_from == datetime(1900, 1, 1) and valid_to is None and current is True
    assert key == 1


def test_rename_flag_callsign_and_category_changes_make_new_versions(db):
    vessel(db)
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
    assert rows[1][4] == T0 + timedelta(days=1)


def test_untracked_attribute_changes_do_not_make_a_version(db):
    vessel(db)
    record_vessel_changes(db, T0)
    db.execute("UPDATE vessels SET length_m = 200, draught_m = 9 WHERE mmsi = ?", [MMSI])
    assert record_vessel_changes(db, T0 + timedelta(days=1)) == 0


def test_a_reflag_with_a_new_mmsi_but_the_same_imo_is_one_chain(db):
    vessel(db, mmsi=MMSI, flag="FI")
    record_vessel_changes(db, T0)
    db.execute("DELETE FROM vessels WHERE mmsi = ?", [MMSI])
    vessel(db, mmsi=OTHER, flag="SE")
    record_vessel_changes(db, T0 + timedelta(days=30))
    rows = versions(db)
    assert [r[1] for r in rows] == [MMSI, OTHER]
    assert rows[0][5] == T0 + timedelta(days=30)  # old version ends when the new one begins
    assert [r[6] for r in rows] == [False, True]


def test_an_imo_that_appears_later_joins_the_existing_chain(db):
    vessel(db, imo=None)
    record_vessel_changes(db, T0)
    vessel(db, imo=IMO)
    record_vessel_changes(db, T0 + timedelta(days=2))
    rows = versions(db)
    assert len(rows) == 2 and [r[6] for r in rows] == [False, True]


def test_blocklisted_vessels_are_not_recorded(db):
    vessel(db)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
    assert record_vessel_changes(db, T0) == 0


# --- 2. facts --------------------------------------------------------------------------------


def test_only_closed_events_are_published_and_only_once(db):
    vessel(db)
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=1))
    call(db)
    call(db, arrival=T0 + timedelta(days=1), closed=False)
    stay(db)
    stay(db, entered=T0 + timedelta(days=1), is_open=True)
    voyage(db)
    first = publish_events(db, T0 + timedelta(days=5))
    assert first == {"fact_port_call": 1, "fact_stay": 1, "fact_voyage": 1}
    assert publish_events(db, T0 + timedelta(days=6)) == {
        "fact_port_call": 0, "fact_stay": 0, "fact_voyage": 0
    }
    # The open call closes later and is then published; the first row is not rewritten.
    db.execute(
        "UPDATE port_calls SET departure_ts = arrival_ts + INTERVAL 2 HOUR "
        "WHERE departure_ts IS NULL"
    )
    assert publish_events(db, T0 + timedelta(days=7))["fact_port_call"] == 1
    assert count(db, "fact_port_call") == 2


def test_facts_point_at_the_vessel_version_valid_at_the_event(db):
    vessel(db, name="Alpha")
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=10))
    vessel(db, name="Beta")
    record_vessel_changes(db, T0 + timedelta(days=10))
    call(db, arrival=T0)
    call(db, arrival=T0 + timedelta(days=20))
    publish_events(db, T0 + timedelta(days=30))
    rows = db.execute(
        "SELECT d.name FROM fact_port_call f JOIN dim_vessel d USING (vessel_key) "
        "ORDER BY f.arrival_ts"
    ).fetchall()
    assert rows == [("Alpha",), ("Beta",)]


def test_gold_facts_hold_no_mmsi_or_imo_and_hash_their_ids(db):
    vessel(db)
    port(db)
    record_vessel_changes(db, T0 - timedelta(days=1))
    call(db)
    stay(db)
    voyage(db)
    publish_events(db, T0 + timedelta(days=1))
    for fact, key in (("fact_port_call", "call_id"), ("fact_stay", "stay_id"),
                      ("fact_voyage", "voyage_id")):
        columns = {row[0] for row in db.execute(f"DESCRIBE {fact}").fetchall()}
        assert not {"mmsi", "imo", "name", "callsign"} & columns
        (identifier,) = db.execute(f"SELECT {key} FROM {fact}").fetchone()
        assert len(identifier) == 16 and str(MMSI) not in identifier and ":" not in identifier


def test_blocklisted_and_unknown_vessels(db):
    port(db)
    call(db)  # a vessel without a row in vessels: published with an empty key
    call(db, mmsi=OTHER)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [OTHER])
    publish_events(db, T0 + timedelta(days=1))
    assert db.execute("SELECT vessel_key FROM fact_port_call").fetchall() == [(None,)]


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
    vessel(db)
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
        rows = db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0]
        assert rows == counts[name]
    manifest = db.execute("SELECT * FROM gold_snapshot").fetchall()
    assert manifest[0][0] == date(2026, 12, 7) and json.loads(manifest[0][3].replace("'", '"'))


def test_a_snapshot_date_is_never_rewritten(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    before = (tmp_path / "gold/snapshot=2026-12-07/fact_port_call.parquet").read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    assert (tmp_path / "gold/snapshot=2026-12-07/fact_port_call.parquet").read_bytes() == before
    build_snapshot(db, str(tmp_path), date(2026, 12, 14))  # a correction goes to the next date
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
        2026, 12, 6, 6, 0
    )


# --- 3b. the Silver prune guard ------------------------------------------------------------


NOW = datetime(2026, 12, 15, 12, 0)


def test_silver_is_not_pruned_without_a_snapshot(db):
    silver(db, MMSI, NOW - timedelta(days=200))
    assert prune_silver(db, 90, now=NOW) == 0
    assert count(db, "silver_ais_positions") == 1


def test_silver_is_pruned_only_when_old_enough_and_covered_by_a_snapshot(db, tmp_path):
    seed(db)
    silver(db, MMSI, NOW - timedelta(days=100))  # old and covered
    silver(db, MMSI, NOW - timedelta(days=95))  # old, newer than the snapshot cover
    silver(db, MMSI, NOW - timedelta(days=50))  # younger than the retention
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


# --- 4. removal ------------------------------------------------------------------------------


def removal(mode="tombstone", **extra):
    return {"mode": mode, "justification_category": "owner_request",
            "verification_method": "ownership verified by email", "imo": IMO,
            "justification_text": "owner asked", "requester_contact": "owner@example.org"} | extra


def remove(db, base, mode="tombstone"):
    entry = {"mmsi": MMSI, "requested_at": NOW, "removal": removal(mode)}
    prepare_removal(db, entry)
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [MMSI])
    purge_mmsis(db, [MMSI])
    return apply_removal(db, base, entry, NOW)


def test_validation_rejects_unknown_modes_and_categories():
    with pytest.raises(ValueError):
        validate_removal({"mode": "erase", "justification_category": "other"})
    with pytest.raises(ValueError):
        validate_removal({"mode": "delete", "justification_category": "because"})
    assert validate_removal({"justification_category": "other"})["mode"] == "tombstone"


def test_tombstone_keeps_the_index_and_empties_the_identity(db, tmp_path):
    seed(db)
    silver(db, MMSI, NOW)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    done = remove(db, str(tmp_path))
    assert done["mode"] == "tombstone" and done["vessel_versions"] == 1
    # Positions and operational rows are gone.
    assert count(db, "silver_ais_positions") == 0 and count(db, "vessels") == 0
    assert count(db, "port_calls") == 0 and count(db, "voyages") == 0
    # Gold keeps every key, time and port; the dimension row has no identity.
    assert count(db, "fact_port_call") == 1 and count(db, "fact_voyage") == 1
    row = db.execute(
        "SELECT vessel_key, imo, mmsi, name, callsign, flag_iso2, valid_from, valid_to, "
        "redaction_id FROM dim_vessel"
    ).fetchone()
    assert row[0] == 1 and row[1:5] == (None, None, None, None)
    assert row[5] == "FI" and row[6] == datetime(1900, 1, 1) and row[8] == done["request_id"]
    # The stored snapshot was rewritten the same way; its facts are unchanged.
    dim = tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet"
    assert db.execute(
        "SELECT vessel_key, mmsi, name, redaction_id FROM read_parquet(?)", [str(dim)]
    ).fetchone() == (1, None, None, done["request_id"])
    assert done["snapshot_files_rewritten"] == 1
    # The register keeps the request.
    register = db.execute(
        "SELECT decision, justification_category, verification_method, requester_contact "
        "FROM removal_requests"
    ).fetchone()
    assert register == ("granted_tombstone", "owner_request", "ownership verified by email",
                        "owner@example.org")


def test_tombstone_publishes_closed_events_before_the_operational_rows_go(db, tmp_path):
    vessel(db)
    port(db)
    call(db)  # nothing has been published yet
    remove(db, str(tmp_path))
    assert count(db, "fact_port_call") == 1
    assert db.execute("SELECT vessel_key FROM fact_port_call").fetchone()[0] is not None


def test_delete_mode_removes_the_vessel_from_gold_and_the_snapshots(db, tmp_path):
    seed(db)
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    done = remove(db, str(tmp_path), mode="delete")
    for table in ("fact_port_call", "fact_stay", "fact_voyage", "vessel_history"):
        assert count(db, table) == 0
    for name in ("dim_vessel", "fact_port_call", "fact_stay", "fact_voyage"):
        uri = str(tmp_path / f"gold/snapshot=2026-12-07/{name}.parquet")
        assert db.execute("SELECT count(*) FROM read_parquet(?)", [uri]).fetchone()[0] == 0
    assert done["snapshot_files_rewritten"] == 4
    assert db.execute("SELECT decision FROM removal_requests").fetchone()[0] == "granted_delete"


def test_other_vessels_are_untouched_by_a_removal(db, tmp_path):
    seed(db)
    vessel(db, mmsi=OTHER, imo=9000002, name="Other")
    record_vessel_changes(db, T0)
    call(db, mmsi=OTHER, arrival=T0 + timedelta(days=3))
    publish_events(db, T0 + timedelta(days=4))
    build_snapshot(db, str(tmp_path), date(2026, 12, 7))
    remove(db, str(tmp_path), mode="delete")
    assert count(db, "fact_port_call") == 1
    assert db.execute("SELECT name FROM dim_vessel").fetchall() == [("Other",)]
    uri = str(tmp_path / "gold/snapshot=2026-12-07/dim_vessel.parquet")
    assert db.execute("SELECT name FROM read_parquet(?)", [uri]).fetchall() == [("Other",)]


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


def test_cli_records_a_justified_removal_end_to_end(tmp_path, monkeypatch, capsys):
    settings = Settings(
        duckdb_path=tmp_path / "t.duckdb", lake_path=tmp_path / "lake", log_file=None,
        blocklist_spool_dir=tmp_path / "spool", enable_digitraffic=False,
    )
    writer = BatchWriter.open(settings)
    try:
        ensure_gold_views(writer.db)
        vessel(writer.db)
        port(writer.db)
        call(writer.db)
    finally:
        writer.db.close()
    monkeypatch.setenv("DUCKDB_PATH", str(settings.duckdb_path))
    monkeypatch.setenv("LAKE_PATH", str(tmp_path / "lake"))
    monkeypatch.setenv("BLOCKLIST_SPOOL_DIR", str(tmp_path / "spool"))
    monkeypatch.setattr("sys.argv", [
        "blocklist", "add", "--mmsi", str(MMSI), "--reason", "owner request", "--source", "mail",
        "--mode", "tombstone", "--justification-category", "owner_request", "--imo", str(IMO),
        "--verification", "email proof", "--requester-contact", "owner@example.org",
    ])
    blocklist.main()
    assert "Removal recorded" in capsys.readouterr().out
    writer = BatchWriter.open(settings)
    try:
        db = writer.db
        assert count(db, "vessels") == 0 and count(db, "port_calls") == 0
        assert count(db, "fact_port_call") == 1
        assert db.execute("SELECT decision FROM removal_requests").fetchone()[0] == (
            "granted_tombstone"
        )
        assert writer.blocklisted() == [MMSI]
    finally:
        writer.db.close()
    # A mode needs a justification category.
    monkeypatch.setattr("sys.argv", ["blocklist", "add", "--mmsi", str(OTHER), "--reason", "x",
                                     "--mode", "delete"])
    with pytest.raises(SystemExit):
        blocklist.main()


def test_a_removal_survives_the_spool_to_the_running_service(tmp_path):
    settings = Settings(blocklist_spool_dir=tmp_path / "spool", log_file=None)
    entry = blocklist.make_entry(MMSI, "owner request", "mail", removal=removal("delete"))
    blocklist.spool_entry(settings, entry)
    entries, purge = blocklist.drain_spool(settings)
    assert purge is False and entries[0]["removal"]["mode"] == "delete"
    assert blocklist.blocklist_rows(entries) == [
        {k: entry[k] for k in ("mmsi", "reason", "source", "requested_at")}
    ]


# --- the job ------------------------------------------------------------------------------


def test_job_on_an_empty_buffer_runs_every_gold_step_without_error(writer, tmp_path):
    vessel(writer.db)
    port(writer.db)
    call(writer.db, arrival=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2))
    settings = Settings(lake_path=tmp_path, log_file=None, gold_snapshot_interval_days=7)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "vessel_history") == 1
    assert count(writer.db, "fact_port_call") == 1
    assert count(writer.db, "gold_snapshot") == 1
    make_silver_gold_job(writer, settings)()  # not due again, nothing is rewritten
    assert count(writer.db, "gold_snapshot") == 1


def test_job_prunes_old_silver_only_after_its_first_snapshot(writer, tmp_path):
    ensure_schema(writer.db)
    silver(writer.db, MMSI, datetime(2020, 1, 1))
    settings = Settings(lake_path=tmp_path, log_file=None, silver_retention_days=90)
    make_silver_gold_job(writer, settings)()
    assert count(writer.db, "gold_snapshot") == 1
    assert count(writer.db, "silver_ais_positions") == 0
