"""Bulk loading of Python rows into DuckDB without per-value conversion.

Passing a list of Python values as a parameter (``unnest(?)``) makes DuckDB convert every value
one by one, which costs about 0.4 ms per row of 16 columns (measured: 60,000 rows took 25 s).
Writing the rows to a CSV file and reading it back with ``read_csv`` is vectorised: the same rows
take about 0.2 s, and the column types are stated explicitly, so nothing is guessed.

Values are written exactly: NULL as ``\\N`` (never confused with an empty string), floats with
their round-trip representation, booleans as ``true``/``false`` and timestamps with microseconds.
A timezone-aware datetime is converted to naive UTC, like the rest of the code base stores it.
"""

import csv
import os
import tempfile
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime

import duckdb

NULL = "\\N"


def _cell(value) -> str:
    if value is None:
        return NULL
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value.isoformat(sep=" ", timespec="microseconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        if value == NULL:
            raise ValueError("A string equal to the NULL marker cannot be bulk loaded")
        return value
    return str(value)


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


def _read_csv(path: str, types: dict[str, str]) -> str:
    spec = ", ".join(f"'{name}': '{kind}'" for name, kind in types.items())
    return f"read_csv('{path}', header = false, columns = {{{spec}}}, nullstr = '\\N')"


def _write(rows: Iterable[Sequence]) -> str:
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed below, deleted by the caller
        "w", suffix=".csv", newline="", encoding="utf-8", delete=False
    )
    with handle:
        writer = csv.writer(handle)
        for row in rows:
            writer.writerow([_cell(value) for value in row])
    return handle.name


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
    types = column_types(db, table, columns)
    path = _write(rows)
    try:
        verb = "INSERT OR REPLACE" if replace else "INSERT"
        db.execute(
            f"{verb} INTO {table} ({', '.join(columns)}) SELECT * FROM {_read_csv(path, types)}"
        )
    finally:
        os.unlink(path)


def bulk_temp_table(
    db: duckdb.DuckDBPyConnection, name: str, types: dict[str, str], rows: Sequence[Sequence]
) -> None:
    """Create (or replace) a temporary table from rows, for use in UPDATE ... FROM."""
    db.execute(f"DROP TABLE IF EXISTS {name}")
    db.execute(
        f"CREATE TEMP TABLE {name} ({', '.join(f'{col} {kind}' for col, kind in types.items())})"
    )
    if not rows:
        return
    path = _write(rows)
    try:
        db.execute(f"INSERT INTO {name} SELECT * FROM {_read_csv(path, types)}")
    finally:
        os.unlink(path)
