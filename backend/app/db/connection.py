from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from app.config import Settings


def duckdb_config(settings: Settings | None = None) -> dict:
    """Threads and memory limit from settings, or their defaults for tools that have none."""
    fields = Settings.model_fields
    return {
        "threads": settings.duckdb_threads if settings else fields["duckdb_threads"].default,
        "memory_limit": (
            settings.duckdb_memory_limit if settings else fields["duckdb_memory_limit"].default
        ),
        "TimeZone": "UTC",
    }


def connect(settings: Settings) -> duckdb.DuckDBPyConnection:
    settings.database.parent.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(str(settings.database), config=duckdb_config(settings))
    try:
        _attach_lake(db, settings)
        return db
    except BaseException:
        db.close()
        raise


def connect_compaction(settings: Settings) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB for lake compaction, apart from the hot buffer's memory and threads.

    It holds no database file, so it never competes with the single writer; it only copies
    Parquet between lake objects. Spills go next to the hot buffer.
    """
    spill = settings.database.parent / "compaction.tmp"
    db = duckdb.connect(config={
        "threads": settings.lake_compaction_threads,
        "memory_limit": settings.lake_compaction_memory_limit,
        "temp_directory": str(spill),
        "preserve_insertion_order": False,
        "TimeZone": "UTC",
    })  # fmt: skip
    try:
        _attach_lake(db, settings)
        return db
    except BaseException:
        db.close()
        raise


def _attach_lake(db: duckdb.DuckDBPyConnection, settings: Settings) -> None:
    for extension in ("spatial", "httpfs"):
        db.execute(f"INSTALL {extension}")
        db.execute(f"LOAD {extension}")
    if settings.r2_enabled:
        try:
            parameters = [
                settings.r2_access_key_id.get_secret_value(),
                settings.r2_secret_access_key.get_secret_value(),
                settings.r2_account_id,
            ]
            options = "TYPE r2, KEY_ID ?, SECRET ?, ACCOUNT_ID ?"
            if settings.r2_endpoint_url:
                endpoint = urlsplit(str(settings.r2_endpoint_url))
                options += ", ENDPOINT ?, USE_SSL ?"
                parameters.extend([endpoint.netloc, endpoint.scheme == "https"])
            db.execute(f"CREATE OR REPLACE TEMPORARY SECRET r2_lake ({options})", parameters)
        except duckdb.Error:
            raise RuntimeError("DuckDB could not register the R2 secret") from None


def migrate(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(Path(__file__).with_name("migrations.sql").read_text())
    db.execute("ALTER TABLE voyages ADD COLUMN IF NOT EXISTS commercial_safe BOOLEAN DEFAULT FALSE")


def read_rows(db: duckdb.DuckDBPyConnection, sql: str, parameters: list | None = None) -> list:
    with db.cursor() as reader:
        reader.execute(sql, parameters)
        columns = [column[0] for column in reader.description]
        return [dict(zip(columns, row, strict=True)) for row in reader.fetchall()]
