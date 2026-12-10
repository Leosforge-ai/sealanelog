from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from app.config import Settings


def connect(settings: Settings) -> duckdb.DuckDBPyConnection:
    settings.database.parent.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(str(settings.database), config={"threads": 2, "TimeZone": "UTC"})
    try:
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
        return db
    except BaseException:
        db.close()
        raise


def migrate(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(Path(__file__).with_name("migrations.sql").read_text())
    db.execute("ALTER TABLE voyages ADD COLUMN IF NOT EXISTS commercial_safe BOOLEAN DEFAULT FALSE")


def read_rows(db: duckdb.DuckDBPyConnection, sql: str, parameters: list | None = None) -> list:
    with db.cursor() as reader:
        reader.execute(sql, parameters)
        columns = [column[0] for column in reader.description]
        return [dict(zip(columns, row, strict=True)) for row in reader.fetchall()]
