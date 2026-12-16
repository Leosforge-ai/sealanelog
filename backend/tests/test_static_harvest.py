import zipfile
from datetime import date, datetime

import duckdb
import pytest

from app.db.connection import migrate
from app.ingestion import historical_backfill as hb
from app.ingestion.static_harvest import (
    harvest_dma_zip,
    insert_missing_vessels,
    majority,
    vessel_rows,
)

HEADER = (
    "# Timestamp,Type of mobile,MMSI,Latitude,Longitude,Navigational status,ROT,SOG,COG,"
    "Heading,IMO,Callsign,Name,Ship type,Cargo type,Width,Length,"
    "Type of position fixing device,Draught,Destination,ETA,Data source type,A,B,C,D"
)
CARGO, LEISURE, CLASS_B, KNOWN = 230000050, 230000051, 230000052, 230000053


def row(mmsi, name="ALPHA", imo="9300001", callsign="OXAB", ship_type="Cargo", width="20",
        length="120", draught="6.5", mobile="Class A", day="01/12/2026"):
    return (
        f"{day} 08:00:00,{mobile},{mmsi},55.0,10.0,Moored,,0.0,0,0,{imo},{callsign},{name},"
        f"{ship_type},,{width},{length},GPS,{draught},Unknown,,AIS,,,,"
    )


def day_zip(tmp_path, day: date, rows):
    archive = tmp_path / f"aisdk-{day}.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(f"aisdk-{day}.csv", "\n".join([HEADER, *rows]) + "\n")
    return archive


@pytest.fixture
def work(tmp_path):
    path = tmp_path / "work"
    path.mkdir()
    return path


def test_majority_values_ignore_unknown_and_zero_and_exclude_filtered_vessels(tmp_path, work):
    first = day_zip(tmp_path, date(2026, 12, 2), [
        row(CARGO), row(CARGO), row(CARGO, name="ALPH"),            # majority: ALPHA
        row(CARGO, imo="Unknown", width="0", length="Unknown"),     # ignored values
        row(LEISURE, ship_type="Pleasure"),
        row(CLASS_B, mobile="Class B"),                              # Class B rows: not counted
    ])
    second = day_zip(tmp_path, date(2026, 12, 1), [
        row(CARGO, name="ALPH", day="01/12/2026"),
    ])
    counts = (harvest_dma_zip(first, work, date(2026, 12, 2), chunk_lines=2)
              + harvest_dma_zip(second, work, date(2026, 12, 1)))
    best = majority(counts)
    assert CLASS_B not in best
    assert best[CARGO]["name"] == "ALPHA"  # 3 rows against 2
    assert best[CARGO]["imo"] == "9300001" and best[CARGO]["length"] == "120.0"
    assert best[CARGO]["first_day"] == date(2026, 12, 1)
    rows, excluded = vessel_rows(best, "dma_ais")
    assert excluded == {LEISURE: "leisure"}
    (vessel,) = rows
    mmsi, imo, name, callsign, flag, code, category, _glec = vessel[:8]
    length, beam, draught, src, first = vessel[8:]
    assert (mmsi, imo, name, callsign, code, category) == (CARGO, 9300001, "ALPHA", "OXAB", 70,
                                                          "Cargo")
    assert (length, beam, draught, src) == (120.0, 20.0, 6.5, "DMA_AIS")
    assert first == datetime(2026, 12, 1) and flag is not None
    assert list(work.glob("chunk-*")) == []


def test_a_tie_goes_to_the_smallest_value():
    counts = [(CARGO, "name", "BRAVO", 2, date(2026, 12, 1)),
              (CARGO, "name", "ALPHA", 2, date(2026, 12, 2))]
    assert majority(counts)[CARGO]["name"] == "ALPHA"


def test_existing_vessel_rows_and_blocked_vessels_are_never_overwritten():
    db = duckdb.connect(":memory:")
    migrate(db)
    db.execute("INSERT INTO vessels (mmsi, name, imo) VALUES (?, 'LIVE NAME', 9111111)", [KNOWN])
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'x')", [LEISURE])
    best = {
        KNOWN: {"name": "FILE NAME", "ship_type": "Cargo", "first_day": date(2026, 12, 1)},
        CARGO: {"name": "ALPHA", "ship_type": "Tanker", "first_day": date(2026, 12, 1)},
        LEISURE: {"name": "BLOCKED", "ship_type": "Cargo", "first_day": date(2026, 12, 1)},
    }
    rows, _ = vessel_rows(best, "dma_ais")
    assert insert_missing_vessels(db, rows) == 1
    assert db.execute("SELECT name FROM vessels WHERE mmsi = ?", [KNOWN]).fetchone() == (
        "LIVE NAME",)
    assert db.execute(
        "SELECT name, vessel_category, data_sources, first_seen_at FROM vessels WHERE mmsi = ?",
        [CARGO],
    ).fetchone() == ("ALPHA", "Tanker", "DMA_AIS", datetime(2026, 12, 1))
    assert db.execute("SELECT count(*) FROM vessels WHERE mmsi = ?", [LEISURE]).fetchone() == (0,)
    db.close()


def test_the_backfill_stages_static_counts_of_vessels_it_keeps(tmp_path, work):
    archive = day_zip(tmp_path, date(2026, 12, 1), [
        row(CARGO), row(CARGO), row(LEISURE, ship_type="Pleasure"),
    ])
    port = hb.Port(port_id="UN:DKTST", name="Test", country_code="DK", latitude=55.0,
                   longitude=10.0, source="UNLOCODE")
    backfill = hb.Backfill(duckdb.connect(), [port], "run-test", datetime(2026, 12, 13))
    with duckdb.connect() as scratch:
        backfill.process_day(
            "dma_ais", date(2026, 12, 1),
            lambda s: hb.load_dma_day(s, hb.port_cells([port]), archive, work), scratch,
        )
    staged = backfill.staging.execute(
        "SELECT DISTINCT mmsi FROM staged_static WHERE source = 'dma_ais'").fetchall()
    assert staged == [(CARGO,)]  # the excluded vessel's values are not kept
    names = backfill.staging.execute(
        "SELECT value, n FROM staged_static WHERE field = 'name'").fetchall()
    assert names == [("ALPHA", 2)]


def test_the_commit_step_writes_harvested_vessels_from_the_merge_file(tmp_path):
    from app.ingestion.backfill_commit import harvest_from_parquet

    path = tmp_path / "merged.static.parquet"
    db = duckdb.connect(":memory:")
    migrate(db)
    db.execute("CREATE TABLE s (source VARCHAR, mmsi BIGINT, field VARCHAR, value VARCHAR, "
               "n BIGINT, day DATE)")
    db.execute("INSERT INTO s VALUES ('dma_ais', ?, 'name', 'ALPHA', 3, '2026-12-01'), "
               "('barentswatch_historic', ?, 'name', 'NORDLYS', 2, '2026-12-03'), "
               "('barentswatch_historic', ?, 'ais_ship_type', '60', 2, '2026-12-03')",
               [CARGO, KNOWN, KNOWN])
    db.execute(f"COPY s TO '{path}' (FORMAT PARQUET)")
    assert harvest_from_parquet(db, str(path)) == {"inserted": 2, "excluded": 0}
    assert db.execute("SELECT mmsi, name, vessel_category, data_sources FROM vessels "
                      "ORDER BY mmsi").fetchall() == [
        (CARGO, "ALPHA", None, "DMA_AIS"), (KNOWN, "NORDLYS", "Passenger", "BARENTSWATCH_HISTORIC")]
    db.close()
