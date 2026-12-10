import asyncio
import logging
from datetime import datetime

import duckdb

from app.config import Settings
from app.db.connection import connect, migrate
from app.schemas import AISPosition, VesselStatic

logger = logging.getLogger(__name__)
POSITION_COLUMNS = (
    "mmsi",
    "ts",
    "latitude",
    "longitude",
    "sog_knots",
    "cog_deg",
    "heading_deg",
    "nav_status",
    "destination",
    "eta_raw",
    "source",
)
STATIC_COLUMNS = (
    "mmsi",
    "imo",
    "name",
    "callsign",
    "ais_ship_type",
    "length_m",
    "beam_m",
    "draught_m",
    "data_sources",
    "first_seen_at",
    "last_updated_at",
)


def _records(models, columns: tuple[str, ...]) -> list[dict]:
    return [
        {
            key: value.replace(tzinfo=None) if isinstance(value, datetime) else value
            for key, value in model.model_dump(include=set(columns)).items()
        }
        for model in models
    ]


def _insert_sql(table: str, columns: tuple[str, ...]) -> str:
    fields = ", ".join(columns)
    values = ", ".join(f"row_data.{column}" for column in columns)
    return f"INSERT INTO {table} ({fields}) SELECT {values} FROM (SELECT unnest(?) AS row_data)"


def _write(db: duckdb.DuckDBPyConnection, positions: list, vessels: list) -> None:
    db.begin()
    try:
        if positions:
            db.execute(
                _insert_sql("ais_positions", POSITION_COLUMNS)
                + """ WHERE NOT EXISTS (
                    SELECT 1 FROM ais_positions AS existing
                    WHERE existing.mmsi = row_data.mmsi
                      AND existing.ts = row_data.ts
                      AND existing.source = row_data.source
                )""",
                [positions],
            )
            latest = {}
            for row in positions:
                current = latest.get(row["mmsi"])
                if current is None or row["ts"] > current["ts"]:
                    latest[row["mmsi"]] = row
            latest_columns = tuple(column for column in POSITION_COLUMNS if column != "eta_raw")
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in latest_columns if column != "mmsi"
            )
            db.execute(
                _insert_sql("vessel_latest_state", latest_columns)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}"
                + " WHERE EXCLUDED.ts > vessel_latest_state.ts",
                [list(latest.values())],
            )
        if vessels:
            updates = ", ".join(
                f"{column} = COALESCE(EXCLUDED.{column}, vessels.{column})"
                for column in STATIC_COLUMNS
                if column not in {"mmsi", "data_sources", "first_seen_at"}
            )
            db.execute(
                _insert_sql("vessels", STATIC_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}, "
                "first_seen_at = LEAST(vessels.first_seen_at, EXCLUDED.first_seen_at), "
                "data_sources = CASE WHEN list_contains(string_split(vessels.data_sources, ','), "
                "'AIS') THEN vessels.data_sources ELSE concat_ws(',', vessels.data_sources, 'AIS') "
                "END WHERE vessels.last_updated_at IS NULL "
                "OR EXCLUDED.last_updated_at >= vessels.last_updated_at",
                [vessels],
            )
        db.commit()
    except Exception:
        db.rollback()
        raise


class BatchWriter:
    def __init__(self, db: duckdb.DuckDBPyConnection):
        self.db = db
        self._positions: dict[tuple[int, datetime, str], AISPosition] = {}
        self._vessels: dict[int, VesselStatic] = {}

    @classmethod
    def open(cls, settings: Settings) -> "BatchWriter":
        db = connect(settings)
        try:
            migrate(db)
        except BaseException:
            db.close()
            raise
        return cls(db)

    def position(self, position: AISPosition) -> None:
        key = (position.mmsi, position.ts, position.source)
        self._positions.setdefault(key, position)

    def vessel(self, vessel: VesselStatic) -> None:
        self._vessels[vessel.mmsi] = vessel

    async def _flush(self) -> None:
        if not (self._positions or self._vessels):
            return
        positions, vessels = self._positions, self._vessels
        self._positions, self._vessels = {}, {}
        try:
            await asyncio.to_thread(
                _write,
                self.db,
                _records(positions.values(), POSITION_COLUMNS),
                _records(vessels.values(), STATIC_COLUMNS),
            )
        except Exception:
            self._positions = self._positions | positions
            self._vessels = vessels | self._vessels
            raise

    async def run(self, stop: asyncio.Event) -> None:
        first_batch = True
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if not (self._positions or self._vessels):
                    continue
                try:
                    await self._flush()
                except duckdb.Error:
                    logger.exception("DuckDB batch failed with pending writes retained")
                else:
                    if first_batch:
                        logger.info("DuckDB committed first 5-second hot buffer batch")
                        first_batch = False
        await self._flush()
