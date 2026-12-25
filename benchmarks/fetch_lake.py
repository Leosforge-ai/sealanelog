"""Copy the Bronze AIS partitions and the reference tables from R2 to a local scratch folder.

Read-only on the bucket: it only lists and downloads. The R2 secret comes from Settings, as in
the app, and is never printed. The DuckDB file is a throwaway in the scratch folder, so the
production hot buffer is never opened.

    cd backend && PYTHONPATH=. uv run python ../benchmarks/fetch_lake.py /path/to/scratch
"""

import sys
from pathlib import Path

from app.config import Settings
from app.db.connection import connect

FILES = ("ais/*/*.parquet", "reference/ports.parquet", "reference/vessels.parquet",
         "events/port_calls.parquet", "events/voyages.parquet")


def main(target: Path) -> None:
    settings = Settings(duckdb_path=target / "fetch.duckdb")
    if not settings.r2_enabled:
        raise SystemExit("R2 is not configured")
    db = connect(settings)
    base = f"r2://{settings.r2_bucket}/"
    for pattern in FILES:
        for (uri,) in db.execute("SELECT file FROM glob(?)", [base + pattern]).fetchall():
            path = target / "r2" / uri.removeprefix(base)
            if path.exists():
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            content = db.execute("SELECT content FROM read_blob(?)", [uri]).fetchone()[0]
            path.write_bytes(content)
            print(path.relative_to(target), len(content))
    db.close()
    (target / "fetch.duckdb").unlink()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
