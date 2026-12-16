"""Bulk loading of Python rows into DuckDB through a typed polars DataFrame.

Passing a Python list per column as a parameter (``unnest(?)``) was slow in DuckDB 1.5 (60,000
rows of 16 columns took 29 s). The rows are instead put into a polars DataFrame whose schema comes
from the target table's column types, and DuckDB reads it through the Arrow C stream interface, so
no pyarrow is needed. Measured on the same 60,000 rows with DuckDB 2.0.1: polars 0.10 s, CSV via
``read_csv`` 0.35 s, typed ``unnest`` 0.27 s.

Values stay exact: NULL is a real null (never confused with an empty string), floats keep every
bit, NaN and infinity survive, timestamps keep microseconds, and a timezone-aware datetime is
stored as naive UTC like the rest of the code base. A type the loader does not know raises.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import duckdb
import polars as pl

_DTYPES = {
    "BIGINT": pl.Int64,
    "INTEGER": pl.Int32,
    "DOUBLE": pl.Float64,
    "VARCHAR": pl.String,
    "BOOLEAN": pl.Boolean,
    "TIMESTAMP": pl.Datetime("us"),
    "DATE": pl.Date,
}


def column_types(
    db: duckdb.DuckDBPyConnection, table: str, columns: Sequence[str]
) -> dict[str, str]:
    known = dict(
        db.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?",
            [table],
        ).fetchall()
    )
    missing = [name for name in columns if name not in known]
    if missing:
        raise ValueError(f"Table {table} has no column {', '.join(missing)}")
    return {name: known[name] for name in columns}


def _value(value):
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _frame(types: dict[str, str], rows: Sequence[Sequence]) -> pl.DataFrame:
    series = []
    for index, (name, kind) in enumerate(types.items()):
        if kind not in _DTYPES:
            raise ValueError(f"Column {name} has type {kind}, which the bulk loader does not map")
        values = [_value(row[index]) for row in rows]
        series.append(pl.Series(name, values, dtype=_DTYPES[kind], strict=True))
    return pl.DataFrame(series)


def _load(db: duckdb.DuckDBPyConnection, verb: str, target: str, types: dict[str, str], rows):
    stream = _frame(types, rows).__arrow_c_stream__()  # read once, by the INSERT below
    db.register("_bulk_rows", stream)
    try:
        db.execute(f"{verb} INTO {target} ({', '.join(types)}) SELECT * FROM _bulk_rows")
    finally:
        db.unregister("_bulk_rows")


def bulk_insert(
    db: duckdb.DuckDBPyConnection,
    table: str,
    columns: Sequence[str],
    rows: Sequence[Sequence],
    *,
    replace: bool = False,
) -> None:
    """``INSERT [OR REPLACE] INTO table (columns) VALUES rows``, vectorised."""
    if not rows:
        return
    _load(db, "INSERT OR REPLACE" if replace else "INSERT", table,
          column_types(db, table, columns), rows)


def bulk_temp_table(
    db: duckdb.DuckDBPyConnection, name: str, types: dict[str, str], rows: Sequence[Sequence]
) -> None:
    """Create (or replace) a temporary table from rows, for use in UPDATE ... FROM."""
    db.execute(f"DROP TABLE IF EXISTS {name}")
    db.execute(
        f"CREATE TEMP TABLE {name} ({', '.join(f'{col} {kind}' for col, kind in types.items())})"
    )
    if rows:
        _load(db, "INSERT", name, types, rows)
