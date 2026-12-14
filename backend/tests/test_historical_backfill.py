import zipfile
from datetime import UTC, date, datetime, timedelta

import duckdb
import pytest

from app.db.connection import migrate
from app.db.writer import write_backfilled_calls
from app.ingestion import historical_backfill as hb
from app.schemas import Port, PortCall

PORT = Port(
    port_id="UN:DKTST",
    name="Test Bay",
    country_code="DK",
    unlocode="DKTST",
    latitude=55.0,
    longitude=10.0,
    geofence_radius_m=2000,
    source="UNLOCODE",
)
LIVE_START = datetime(2026, 12, 12, 13, 29, 10)
DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute)


def stop(mmsi: int, day: date, start_hour: int, hours: int, *, near=True):
    """A vessel at the quay: one slow fix every 10 minutes."""
    lon = 10.0 if near else 10.5
    return [
        (mmsi, at(day, start_hour) + timedelta(minutes=10 * i), 55.0, lon, 0.0, 5)
        for i in range(hours * 6)
    ]


def departure(mmsi: int, day: date, hour: int):
    return [(mmsi, at(day, hour), 55.0, 10.1, 8.0, 0)]


def loader(rows, flags=None):
    def load(scratch):
        hb._new_scratch(scratch)
        scratch.executemany("INSERT INTO day_rows VALUES (?, ?, ?, ?, ?, ?)", rows)
        return flags or {}

    return load


@pytest.fixture
def backfill():
    return hb.Backfill(duckdb.connect(), [PORT], "run-test", LIVE_START)


def run_day(backfill, source, day, rows, flags=None):
    with duckdb.connect() as scratch:
        return backfill.process_day(source, day, loader(rows, flags), scratch)


def staged(backfill):
    return backfill.staging.execute(
        "SELECT mmsi, port_id, arrival_ts, departure_ts FROM staged_calls ORDER BY arrival_ts"
    ).fetchall()


def call(mmsi, arrival, departure=None, port="UN:DKTST"):
    return PortCall(
        call_id=f"{mmsi}:{port}:{arrival.isoformat()}",
        mmsi=mmsi,
        port_id=port,
        arrival_ts=arrival.replace(tzinfo=UTC),
        departure_ts=departure.replace(tzinfo=UTC) if departure else None,
        detection_source="LOCAL_GEOFENCE",
    )


# ---- duplicate rule ----------------------------------------------------------------------


def test_overlapping_interval_is_a_duplicate():
    existing = [(230000001, "UN:DKTST", at(DAY1, 10), at(DAY1, 14))]
    deduper = hb.CallDeduper(existing)
    assert not deduper.accept(call(230000001, at(DAY1, 12), at(DAY1, 18)))


def test_arrival_within_30_minutes_is_a_duplicate_even_without_overlap():
    deduper = hb.CallDeduper([(230000001, "UN:DKTST", at(DAY1, 10), at(DAY1, 10, 20))])
    assert not deduper.accept(call(230000001, at(DAY1, 10, 29), at(DAY1, 13)))
    assert not deduper.accept(call(230000001, at(DAY1, 9, 31), at(DAY1, 9, 45)))
    assert deduper.accept(call(230000001, at(DAY1, 10, 51), at(DAY1, 13)))


def test_distinct_calls_are_kept():
    deduper = hb.CallDeduper([(230000001, "UN:DKTST", at(DAY1, 10), at(DAY1, 11))])
    assert deduper.accept(call(230000001, at(DAY1, 12), at(DAY1, 13)))  # later, > 30 min apart
    assert deduper.accept(call(230000002, at(DAY1, 10), at(DAY1, 11)))  # other vessel
    assert deduper.accept(
        call(230000001, at(DAY1, 10), at(DAY1, 11), port="UN:DKOTH")
    )  # other port


def test_open_live_call_blocks_later_backfill_overlap():
    deduper = hb.CallDeduper([(230000001, "UN:DKTST", at(DAY1, 10), None)])
    assert not deduper.accept(call(230000001, at(DAY1, 16), at(DAY1, 18)))


def test_stage_calls_keeps_live_rows_and_counts_duplicates(backfill):
    backfill.deduper = hb.CallDeduper([(230000001, "UN:DKTST", at(DAY1, 10), at(DAY1, 14))])
    added, duplicates = backfill.stage_calls(
        "dma_ais",
        [
            call(230000001, at(DAY1, 10, 20), at(DAY1, 15)),
            call(230000001, at(DAY1, 20), at(DAY1, 22)),
        ],
    )
    assert (added, duplicates) == (1, 1)
    assert backfill.staging.execute("SELECT reason FROM skipped_calls").fetchall() == [
        ("overlaps_existing",)
    ]


def test_calls_at_or_after_live_start_are_never_backfilled(backfill):
    added, duplicates = backfill.stage_calls(
        "dma_ais",
        [call(230000001, LIVE_START + timedelta(minutes=5), LIVE_START + timedelta(hours=2))],
    )
    assert (added, duplicates) == (0, 1)


# ---- midnight carry-over -----------------------------------------------------------------


def test_stop_spanning_midnight_is_one_call(backfill):
    mmsi = 230000010
    first = run_day(backfill, "dma_ais", DAY1, stop(mmsi, DAY1, 20, 4))
    assert first[1] == 0  # still berthed at midnight: nothing staged yet
    assert backfill.staging.execute("SELECT count(*) FROM carry").fetchone() == (1,)

    # A fresh Backfill object (new process) resumes from the persisted state.
    resumed = hb.Backfill(backfill.staging, [PORT], "run-test", LIVE_START)
    run_day(resumed, "dma_ais", DAY2, stop(mmsi, DAY2, 0, 2) + departure(mmsi, DAY2, 3))
    calls = staged(resumed)
    assert len(calls) == 1
    _, port_id, arrival, departed = calls[0]
    assert port_id == "UN:DKTST"
    assert arrival.date() == DAY1 and arrival.hour == 20
    assert departed == at(DAY2, 3)


def test_rerun_of_completed_day_is_a_noop(backfill):
    rows = stop(230000011, DAY1, 8, 3) + departure(230000011, DAY1, 12)
    assert run_day(backfill, "dma_ais", DAY1, rows)[1] == 1
    assert run_day(backfill, "dma_ais", DAY1, rows) == (0, 0, 0)
    assert len(staged(backfill)) == 1


def test_vessel_underway_at_midnight_is_not_carried(backfill):
    run_day(backfill, "dma_ais", DAY1, [(230000012, at(DAY1, 23), 55.0, 10.5, 12.0, 0)])
    assert backfill.staging.execute("SELECT count(*) FROM carry").fetchone() == (0,)


# ---- exclusions --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"mobile": "Class B"}, "class_b"),
        ({"mobile": "Class A", "ship_type": "Pleasure"}, "leisure"),
        ({"ship_type": 36}, "leisure"),
        ({"ship_type": 37}, "leisure"),
        ({"ship_type": "Sailing"}, "leisure"),
        ({"category": "Pleasure"}, "leisure"),
        ({"ship_type": 35}, "military"),
        ({"ship_type": "Military"}, "military"),
        ({"category": "Military"}, "military"),
        ({"mmsi": 992111000}, "not_a_vessel"),
        ({"mmsi": 109080108}, "not_a_vessel"),
        ({"mmsi": 111257012}, "not_a_vessel"),
        ({"mobile": "Class A", "ship_type": "Cargo", "mmsi": 230123000}, None),
        ({"ship_type": 70}, None),
    ],
)
def test_exclusion_reason(kwargs, reason):
    assert hb.exclusion_reason(**kwargs) == reason


def test_excluded_vessels_produce_no_calls(backfill):
    backfill.categories[230000023] = "Military"
    rows = []
    for mmsi in (230000020, 230000021, 230000022, 230000023, 230000024):
        rows += stop(mmsi, DAY1, 8, 3) + departure(mmsi, DAY1, 12)
    flags = {230000020: "class_b", 230000021: "leisure", 230000022: "military"}
    run_day(backfill, "dma_ais", DAY1, rows, flags)
    assert [row[0] for row in staged(backfill)] == [230000024]
    reasons = dict(backfill.staging.execute("SELECT mmsi, reason FROM excluded_vessels").fetchall())
    assert reasons == {
        230000020: "class_b",
        230000021: "leisure",
        230000022: "military",
        230000023: "military",
    }


def test_exclusion_persists_to_later_days(backfill):
    run_day(backfill, "dma_ais", DAY1, stop(230000030, DAY1, 8, 1), {230000030: "class_b"})
    run_day(backfill, "dma_ais", DAY2, stop(230000030, DAY2, 8, 3) + departure(230000030, DAY2, 12))
    assert staged(backfill) == []


def test_dma_zip_is_streamed_and_filtered(tmp_path):
    header = (
        "# Timestamp,Type of mobile,MMSI,Latitude,Longitude,Navigational status,ROT,SOG,COG,"
        "Heading,IMO,Callsign,Name,Ship type,Cargo type,Width,Length,"
        "Type of position fixing device,Draught,Destination,ETA,Data source type,A,B,C,D"
    )

    def row(mobile, mmsi, lat, lon, ship_type, nav="Moored", sog="0.0"):
        return (
            f"01/12/2026 08:00:00,{mobile},{mmsi},{lat},{lon},{nav},,{sog},0,0,Unknown,Unknown,,"
            f"{ship_type},,,,,,Unknown,,AIS,,,,"
        )

    rows = [
        row("Class A", 230000040, 55.0, 10.0, "Cargo"),
        row("Class A", 230000040, 56.5, 12.0, "Cargo"),  # far from any port
        row("Class B", 230000041, 55.0, 10.0, "Undefined"),
        row("Class A", 230000042, 55.0, 10.0, "Pleasure"),
        row("Class A", 230000043, 55.0, 10.0, "Military"),
        row("Base Station", 2190001, 55.0, 10.0, "Undefined"),
        row("Class A", 230000044, 91.0, 181.0, "Cargo"),
    ]
    archive = tmp_path / "aisdk-2026-12-01.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("aisdk-2026-12-01.csv", "\n".join([header, *rows]) + "\n")
    work = tmp_path / "work"
    work.mkdir()
    with duckdb.connect() as scratch:
        flags = hb.load_dma_day(scratch, hb.port_cells([PORT]), archive, work, chunk_lines=2)
        kept = scratch.execute("SELECT mmsi FROM day_rows ORDER BY mmsi").fetchall()
    assert flags == {230000041: "class_b", 230000042: "leisure", 230000043: "military"}
    assert kept == [(230000040,), (230000041,), (230000042,), (230000043,)]
    assert list(work.glob("chunk-*")) == []


# ---- provenance writes -------------------------------------------------------------------


def _staged_parquet(tmp_path, rows):
    db = duckdb.connect()
    db.execute(hb.STAGING_DDL)
    for r in rows:
        db.execute(
            "INSERT INTO staged_calls VALUES "
            "(?, ?, NULL, ?, ?, ?, ?, 'LOCAL_GEOFENCE', 1.0, ?, ?, ?, 'run-1')",
            r,
        )
    path = tmp_path / "staged.parquet"
    db.execute(f"COPY staged_calls TO '{path}' (FORMAT PARQUET)")
    return str(path)


def test_backfilled_calls_get_provenance_and_live_rows_win(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    db.execute(
        "INSERT INTO port_calls VALUES "
        "('live', 230000050, NULL, 'UN:DKTST', ?, ?, 4, 'LOCAL_GEOFENCE', 1)",
        [at(DAY1, 10), at(DAY1, 14)],
    )
    dma = ("dma_ais", "aisdk-2026-12-01.zip", hb.SOURCES["dma_ais"])
    bw = ("barentswatch_historic", "tracks", hb.SOURCES["barentswatch_historic"])
    path = _staged_parquet(
        tmp_path,
        [
            (
                "230000050:UN:DKTST:dup",
                230000050,
                "UN:DKTST",
                at(DAY1, 10, 10),
                at(DAY1, 15),
                5,
                *dma,
            ),
            ("230000050:UN:DKTST:late", 230000050, "UN:DKTST", at(DAY2, 10), at(DAY2, 12), 2, *dma),
            ("230000051:UN:DKTST:bw", 230000051, "UN:DKTST", at(DAY1, 6), at(DAY1, 9), 3, *bw),
        ],
    )
    result = write_backfilled_calls(
        db, path, "run-1", [("dma_ais", DAY1, 1), ("barentswatch_historic", DAY1, 1)]
    )
    assert result == {"staged": 3, "inserted": 2, "skipped": 1}
    assert db.execute("SELECT count(*) FROM port_calls").fetchone() == (3,)
    assert db.execute("SELECT DISTINCT detection_source FROM port_calls").fetchall() == [
        ("LOCAL_GEOFENCE",)
    ]
    provenance = db.execute(
        "SELECT call_id, source, source_file, source_licence, backfill_run_id, "
        "backfilled_at IS NOT NULL FROM port_call_provenance ORDER BY call_id"
    ).fetchall()
    assert provenance == [
        (
            "230000050:UN:DKTST:late",
            "dma_ais",
            "aisdk-2026-12-01.zip",
            hb.SOURCES["dma_ais"],
            "run-1",
            True,
        ),
        (
            "230000051:UN:DKTST:bw",
            "barentswatch_historic",
            "tracks",
            hb.SOURCES["barentswatch_historic"],
            "run-1",
            True,
        ),
    ]
    assert db.execute("SELECT count(*) FROM port_call_backfill_days").fetchone() == (2,)

    # Rerunning the same stage is a no-op.
    again = write_backfilled_calls(db, path, "run-2", [("dma_ais", DAY1, 1)])
    assert again["inserted"] == 0
    assert db.execute("SELECT count(*) FROM port_call_provenance").fetchone() == (2,)


def test_failed_backfill_write_rolls_back(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    dma = ("dma_ais", "f.zip", hb.SOURCES["dma_ais"])
    path = _staged_parquet(
        tmp_path,
        [
            ("a", 230000060, "UN:DKTST", at(DAY1, 10), at(DAY1, 12), 2, *dma),
        ],
    )
    db.execute("DROP TABLE port_call_provenance")
    with pytest.raises(duckdb.Error):
        write_backfilled_calls(db, path, "run-1", [])
    assert db.execute("SELECT count(*) FROM port_calls").fetchone() == (0,)
