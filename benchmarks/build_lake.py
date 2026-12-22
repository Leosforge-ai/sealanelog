"""Build a synthetic Bronze lake and hot buffer for the benchmarks from the fetched partitions.

Days and volume are stretched by copying real data. Output day i reuses template day
i mod len(TEMPLATES) with its timestamps shifted, and scale k adds k-1 copies of every position
with the MMSI shifted by multiples of 1e9 (real MMSIs stay below 1e9). Busy, sparse and typical
vessels keep their real tracks while each file grows k times, as more feeds of other vessels
would make it.

Hourly files are written like LakeFlusher._hour (ORDER BY mmsi, ts, source, ZSTD, default row
groups). Daily files are compactions of 24 hourly files, by DuckDB or Polars.

    uv run python ../benchmarks/build_lake.py hourly SRC LAKE --days 30 --scale 1
    uv run python ../benchmarks/build_lake.py daily LAKE --layout daily_rg122880 --days 30
    uv run python ../benchmarks/build_lake.py hot LAKE HOT.duckdb --hours 12
"""

import argparse
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
from common import END_DAY, POSITION_FIELDS, hourly_files

TEMPLATES = [date(2026, 12, 15) + timedelta(days=offset) for offset in range(5)]
MMSI_STRIDE = 1_000_000_000
COLUMNS = "latitude, longitude, sog_knots, cog_deg, heading_deg, nav_status, destination, " \
    "eta_raw, source"
ORDER = "mmsi, ts, source"


def connect(threads: int, memory_limit: str = "2GB", temp: Path | None = None):
    config = {"threads": threads, "memory_limit": memory_limit, "TimeZone": "UTC"}
    if temp:
        config["temp_directory"] = str(temp)
    return duckdb.connect(config=config)


def _literal(path: Path | str) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def build_hourly(source: Path, lake: Path, days: int, scale: int, threads: int = 4) -> None:
    db = connect(threads)
    for index in range(days):
        day = END_DAY - timedelta(days=days - 1 - index)
        template = TEMPLATES[(day - TEMPLATES[0]).days % len(TEMPLATES)]
        shift = (day - template).days
        for hour in range(24):
            target = lake / "hourly" / f"dt={day}" / f"hour={hour:02d}.parquet"
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            origin = _literal(source / "ais" / f"dt={template}" / f"hour={hour:02d}.parquet")
            copies = " UNION ALL ".join(
                f"SELECT mmsi + {copy * MMSI_STRIDE} AS mmsi, ts + INTERVAL ({shift}) DAY AS ts, "
                f"{COLUMNS} FROM read_parquet({origin})"
                for copy in range(scale)
            )
            db.execute(
                f"COPY (SELECT {POSITION_FIELDS} FROM ({copies}) ORDER BY {ORDER}) "
                f"TO {_literal(target)} (FORMAT PARQUET, COMPRESSION ZSTD)"
            )
    db.close()


def day_hours(lake: Path, day: date) -> list[str]:
    start = datetime.combine(day, datetime.min.time())
    return hourly_files(lake, start, start + timedelta(days=1))


def compact_duckdb(db, sources: list[str], target: Path, row_group_size: int,
                   sort: bool = True) -> int:
    order = f" ORDER BY {ORDER}" if sort else ""
    return db.execute(
        f"COPY (SELECT {POSITION_FIELDS} FROM read_parquet(?){order}) TO {_literal(target)} "
        f"(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {row_group_size})",
        [sources],
    ).fetchone()[0]


def compact_polars(sources: list[str], target: Path, row_group_size: int) -> None:
    import polars as pl

    (
        pl.scan_parquet(sources)
        .select(POSITION_FIELDS.split(", "))
        .sort(ORDER.split(", "))
        .sink_parquet(target, compression="zstd", row_group_size=row_group_size)
    )


def build_daily(lake: Path, layout: str, days: int, row_group_size: int, sort: bool,
                threads: int, drop_hourly_before: date | None) -> None:
    db = connect(threads, temp=lake / "tmp")
    for index in range(days):
        day = END_DAY - timedelta(days=days - 1 - index)
        target = lake / layout / f"dt={day}" / "data.parquet"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            compact_duckdb(db, day_hours(lake, day), target, row_group_size, sort)
        if drop_hourly_before and day < drop_hourly_before:
            shutil.rmtree(lake / "hourly" / f"dt={day}", ignore_errors=True)
    db.close()


def build_hot(lake: Path, database: Path, hours: int) -> None:
    """A hot buffer copy holding the last ``hours`` of the lake, in arrival (ts) order."""
    end = datetime.combine(END_DAY + timedelta(days=1), datetime.min.time())
    db = duckdb.connect(str(database), config={"threads": 4, "memory_limit": "2GB"})
    schema = Path(__file__).parents[1] / "backend" / "app" / "db" / "migrations.sql"
    db.execute(schema.read_text())
    db.execute(
        f"INSERT INTO ais_positions SELECT {POSITION_FIELDS} FROM read_parquet(?) ORDER BY ts",
        [hourly_files(lake, end - timedelta(hours=hours), end)],
    )
    db.execute("CHECKPOINT")
    db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["hourly", "daily", "hot"])
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--scale", type=int, default=1)
    parser.add_argument("--hours", type=int, default=12)
    parser.add_argument("--layout", default="daily_rg122880")
    parser.add_argument("--row-group-size", type=int, default=122_880)
    parser.add_argument("--unsorted", action="store_true")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--drop-hourly-before", type=date.fromisoformat)
    args = parser.parse_args()
    if args.step == "hourly":
        build_hourly(args.paths[0], args.paths[1], args.days, args.scale, args.threads)
    elif args.step == "daily":
        build_daily(args.paths[0], args.layout, args.days, args.row_group_size,
                    not args.unsorted, args.threads, args.drop_hourly_before)
    else:
        build_hot(args.paths[0], args.paths[1], args.hours)


if __name__ == "__main__":
    main()
