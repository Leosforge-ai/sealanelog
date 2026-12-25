"""Which lake files hold Bronze AIS positions, as recorded in ``lake_watermarks``.

A completed UTC day lives either in its hourly files (``ais/dt=D/hour=HH.parquet``, one
watermark ``ais_positions/dt=D/hour=HH`` each) or, once compacted, in one daily file
(``ais/dt=D/day.parquet``, watermark ``ais_daily/dt=D``). Compaction swaps the watermarks in one
transaction, so a reader that takes its file list from the watermarks of its own snapshot sees
each day exactly once: hourly before the swap, daily after. Retired hourly files stay in the lake
for a grace period (watermark ``ais_retired/...``) so reads that started before the swap finish.
"""

import re
from datetime import date, datetime, timedelta

import duckdb

HOUR_DATASET = "ais_positions/dt="
DAY_DATASET = "ais_daily/dt="
RETIRED_DATASET = "ais_retired/dt="
HOUR_KEY = re.compile(r"ais/dt=(\d{4}-\d{2}-\d{2})/hour=(\d{2})\.parquet$")
DAY_KEY = re.compile(r"ais/dt=(\d{4}-\d{2}-\d{2})/day\.parquet$")
DAY = timedelta(days=1)


def day_dataset(day: date) -> str:
    return f"{DAY_DATASET}{day}"


def day_uri(base: str, day: date) -> str:
    return f"{base}/ais/dt={day}/day.parquet"


def hour_of(dataset: str) -> datetime:
    """The UTC hour of an ``ais_positions/dt=D/hour=HH`` (or retired) dataset name."""
    return datetime.strptime(dataset.split("/", 1)[1], "dt=%Y-%m-%d/hour=%H")


def lake_files(
    db: duckdb.DuckDBPyConnection, base: str, start: datetime | None = None,
    end: datetime | None = None,
) -> list[str]:
    """Bronze files whose span overlaps [start, end] (inclusive; None is unbounded), in time
    order: the daily file of each compacted day and the hourly files of the other days."""
    rows = db.execute(
        """
        SELECT last_flush_uri FROM lake_watermarks
        WHERE starts_with(last_flush_uri, ?) AND (
            (starts_with(dataset, ?) AND last_flushed_ts > coalesce(?, '-infinity'::TIMESTAMP)
             AND last_flushed_ts - INTERVAL 1 HOUR <= coalesce(?, 'infinity'::TIMESTAMP))
            OR (starts_with(dataset, ?) AND last_flushed_ts > coalesce(?, '-infinity'::TIMESTAMP)
             AND last_flushed_ts - INTERVAL 1 DAY <= coalesce(?, 'infinity'::TIMESTAMP)))
        ORDER BY last_flushed_ts, last_flush_uri
        """,
        [f"{base}/ais/", HOUR_DATASET, start, end, DAY_DATASET, start, end],
    ).fetchall()
    return [uri for (uri,) in rows]


def daily_files(db: duckdb.DuckDBPyConnection, base: str, first: date, last: date) -> dict:
    """{day: daily file} for the compacted days from ``first`` to ``last``."""
    return {
        date.fromisoformat(dataset.removeprefix(DAY_DATASET)): uri
        for dataset, uri in db.execute(
            """
            SELECT dataset, last_flush_uri FROM lake_watermarks
            WHERE starts_with(dataset, ?) AND starts_with(last_flush_uri, ?)
              AND last_flushed_ts > ? AND last_flushed_ts <= ?
            """,
            [DAY_DATASET, f"{base}/ais/", first, last + DAY],
        ).fetchall()
    }


def lake_hours(db: duckdb.DuckDBPyConnection) -> dict[datetime, str]:
    """Every UTC hour the lake holds, mapped to its file. Each hour of a compacted day maps to
    the daily file, so callers that check coverage hour by hour need no change."""
    hours = {}
    for dataset, uri in db.execute(
        "SELECT dataset, last_flush_uri FROM lake_watermarks"
        " WHERE starts_with(dataset, ?) OR starts_with(dataset, ?)",
        [HOUR_DATASET, DAY_DATASET],
    ).fetchall():
        if dataset.startswith(DAY_DATASET):
            first = datetime.fromisoformat(dataset.removeprefix(DAY_DATASET))
            hours.update({first + timedelta(hours=h): uri for h in range(24)})
        else:
            hours[hour_of(dataset)] = uri
    return hours
