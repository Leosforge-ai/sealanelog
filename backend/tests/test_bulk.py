import math
from datetime import UTC, date, datetime, timedelta, timezone

import duckdb
import pytest

from app.db import drift_pipeline
from app.db.bulk import bulk_insert, bulk_temp_table
from app.db.connection import migrate
from app.db.drift_pipeline import DriftPipeline
from app.db.writer import BatchWriter
from app.engines.drift import DriftConfig

COLUMNS = ("id", "label", "note", "ratio", "flag", "stamp", "day", "count_small", "big")
DDL = """CREATE TABLE t (id BIGINT, label VARCHAR, note VARCHAR, ratio DOUBLE, flag BOOLEAN,
    stamp TIMESTAMP, day DATE, count_small INTEGER, big BIGINT)"""


def old_insert(db, table, columns, rows, *, replace=False):
    """The previous implementation, kept here as the reference the new one must equal."""
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    lists = [list(column) for column in zip(*rows, strict=True)]
    values = ", ".join(f"unnest(?) AS {name}" for name in columns)
    db.execute(f"{verb} INTO {table} ({', '.join(columns)}) SELECT {values}", lists)


@pytest.fixture
def db():
    connection = duckdb.connect(":memory:")
    connection.execute(DDL)
    yield connection
    connection.close()


def test_values_survive_exactly(db):
    stamp = datetime(2026, 12, 15, 10, 30, 15, 123456)
    rows = [
        (1, "plain", "", 0.1 + 0.2, True, stamp, date(2026, 12, 15), 7, 2**40),
        (2, "comma, \"quote\" and\nnewline ünï©ode", None, -1e-300, False, None, None, None, None),
        (3, "NULL", " padded ", 1.7976931348623157e308, None, stamp, date(1999, 1, 1), -5,
         -(2**40)),
    ]
    bulk_insert(db, "t", COLUMNS, rows)
    stored = db.execute("SELECT * FROM t ORDER BY id").fetchall()
    assert stored == rows
    assert stored[0][2] == ""  # an empty string is not a NULL
    assert stored[1][2] is None
    assert stored[0][3] == 0.1 + 0.2  # the exact double, not a rounded one


def test_special_floats_and_timezones(db):
    aware = datetime(2026, 12, 15, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    bulk_insert(db, "t", ("id", "ratio", "stamp"), [(1, math.inf, aware), (2, -math.inf, None)])
    bulk_insert(db, "t", ("id", "ratio"), [(3, math.nan)])
    rows = {row[0]: row for row in db.execute("SELECT id, ratio, stamp FROM t").fetchall()}
    assert rows[1][1] == math.inf and rows[2][1] == -math.inf and math.isnan(rows[3][1])
    assert rows[1][2] == aware.astimezone(UTC).replace(tzinfo=None)  # stored as naive UTC


def test_bulk_equals_the_old_unnest_insert(db):
    rows = [
        (i, f"v{i % 7}", None if i % 5 == 0 else f"n{i}", i / 7, i % 2 == 0,
         datetime(2026, 12, 1) + timedelta(seconds=i * 3, microseconds=i),
         date(2026, 12, 1 + i % 28), i % 100, i * 10**6)
        for i in range(1500)
    ]
    db.execute(DDL.replace("TABLE t", "TABLE reference"))
    old_insert(db, "reference", COLUMNS, rows)
    bulk_insert(db, "t", COLUMNS, rows)
    assert db.execute("SELECT * FROM t EXCEPT SELECT * FROM reference").fetchall() == []
    assert db.execute("SELECT * FROM reference EXCEPT SELECT * FROM t").fetchall() == []
    assert db.execute("SELECT count(*) FROM t").fetchone()[0] == 1500


def test_replace_overwrites_on_the_primary_key():
    db = duckdb.connect(":memory:")
    db.execute("CREATE TABLE k (id BIGINT PRIMARY KEY, v VARCHAR)")
    bulk_insert(db, "k", ("id", "v"), [(1, "a"), (2, "b")])
    bulk_insert(db, "k", ("id", "v"), [(2, "B"), (3, "c")], replace=True)
    assert db.execute("SELECT * FROM k ORDER BY id").fetchall() == [(1, "a"), (2, "B"), (3, "c")]
    with pytest.raises(duckdb.Error):
        bulk_insert(db, "k", ("id", "v"), [(1, "again")])
    db.close()


def test_empty_rows_and_unknown_columns(db):
    bulk_insert(db, "t", COLUMNS, [])
    assert db.execute("SELECT count(*) FROM t").fetchone()[0] == 0
    with pytest.raises(ValueError, match="no column"):
        bulk_insert(db, "t", ("id", "nope"), [(1, 2)])
    # The CSV loader could not store the text of its NULL marker; the polars loader can.
    bulk_insert(db, "t", ("id", "label"), [(1, "\\N")])
    assert db.execute("SELECT label FROM t WHERE id = 1").fetchone()[0] == "\\N"
    db.execute("CREATE TABLE odd (x HUGEINT)")
    with pytest.raises(ValueError, match="does not map"):
        bulk_insert(db, "odd", ("x",), [(1,)])


def test_temp_table_for_updates(db):
    bulk_temp_table(db, "m", {"id": "BIGINT", "label": "VARCHAR"}, [(1, "x"), (2, None)])
    bulk_temp_table(db, "m", {"id": "BIGINT", "label": "VARCHAR"}, [(3, "y")])  # replaced
    assert db.execute("SELECT * FROM m").fetchall() == [(3, "y")]


def run_pipeline(insert):
    """Silver and Gold for a small synthetic fleet, with the given insert implementation."""
    original = drift_pipeline._insert
    drift_pipeline._insert = insert
    try:
        connection = duckdb.connect(":memory:")
        migrate(connection)
        writer = BatchWriter(connection)
        start = datetime(2026, 12, 10, 18, 0)
        rows = []
        for mmsi in range(230000001, 230000041):
            lat, lon = 60.0 + (mmsi % 7) * 0.01, 24.0 + (mmsi % 5) * 0.01
            for k in range(0, 3 * 3600, 60):  # three hours, one ping a minute
                moving = (mmsi % 2 == 0 and k > 5400) or (mmsi % 3 == 0 and k < 1800)
                step = k / 60 * (3e-4 if moving else 1e-6)
                rows.append((mmsi, start + timedelta(seconds=k), lat + step, lon + step * 0.5,
                             8.0 if moving else 0.1, None, None, None, "digitraffic"))
        connection.executemany(
            "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, cog_deg, "
            "heading_deg, nav_status, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows,
        )
        DriftPipeline(writer, DriftConfig(heartbeat_s=0)).run(
            start, start + timedelta(hours=3), window=timedelta(hours=1)
        )
        tables = {
            name: connection.execute(f"SELECT * FROM {name} ORDER BY ALL").fetchall()
            for name in ("silver_ais_positions", "gold_stationary_stays", "silver_checkpoints")
        }
        connection.close()
        return tables
    finally:
        drift_pipeline._insert = original


def test_the_pipeline_output_is_identical_with_the_old_and_the_new_insert():
    new = run_pipeline(drift_pipeline._insert)
    old = run_pipeline(old_insert)
    assert new["silver_ais_positions"], "the scenario must produce Silver rows"
    assert new["gold_stationary_stays"], "the scenario must produce Gold stays"
    assert new == old
