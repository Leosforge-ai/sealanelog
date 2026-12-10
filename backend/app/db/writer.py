import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from threading import RLock

import duckdb

from app.config import Settings
from app.db.connection import connect, migrate
from app.schemas import AISPosition, Port, PortCall, VesselAnomaly, VesselLatestState, VesselStatic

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
    "flag_iso2",
    "ais_ship_type",
    "vessel_category",
    "glec_vessel_class",
    "length_m",
    "beam_m",
    "draught_m",
    "gross_tonnage",
    "owner_name",
    "sanctioned",
    "sanction_datasets",
    "data_sources",
    "first_seen_at",
    "last_updated_at",
)
LATEST_COLUMNS = tuple(column for column in POSITION_COLUMNS if column != "eta_raw") + (
    "current_port_id",
    "port_state",
)
PORT_COLUMNS = tuple(name for name in Port.model_fields if name != "updated_at")
CALL_COLUMNS = tuple(PortCall.model_fields)
ANOMALY_COLUMNS = tuple(VesselAnomaly.model_fields)
BATCH_COLUMNS = {
    "positions": POSITION_COLUMNS,
    "latest": LATEST_COLUMNS,
    "vessels": STATIC_COLUMNS,
    "calls": CALL_COLUMNS,
    "anomalies": ANOMALY_COLUMNS,
}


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


def _write(db: duckdb.DuckDBPyConnection, batch: dict[str, list]) -> None:
    db.begin()
    try:
        if positions := batch["positions"]:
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
        if latest := batch["latest"]:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in LATEST_COLUMNS if column != "mmsi"
            )
            db.execute(
                _insert_sql("vessel_latest_state", LATEST_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}"
                + " WHERE EXCLUDED.ts >= vessel_latest_state.ts",
                [latest],
            )
        if vessels := batch["vessels"]:
            updates = ", ".join(
                f"{column} = COALESCE(EXCLUDED.{column}, vessels.{column})"
                for column in STATIC_COLUMNS
                if column not in {"mmsi", "data_sources", "first_seen_at", "sanctioned"}
            )
            db.execute(
                _insert_sql("vessels", STATIC_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}, "
                "sanctioned = COALESCE(vessels.sanctioned, false) OR EXCLUDED.sanctioned, "
                "first_seen_at = LEAST(vessels.first_seen_at, EXCLUDED.first_seen_at), "
                "data_sources = COALESCE(EXCLUDED.data_sources, vessels.data_sources) "
                "WHERE vessels.last_updated_at IS NULL "
                "OR EXCLUDED.last_updated_at >= vessels.last_updated_at",
                [vessels],
            )
        if calls := batch["calls"]:
            db.execute(
                _insert_sql("port_calls", CALL_COLUMNS)
                + """ ON CONFLICT (call_id) DO UPDATE SET
                    imo = COALESCE(port_calls.imo, EXCLUDED.imo),
                    departure_ts = COALESCE(port_calls.departure_ts, EXCLUDED.departure_ts),
                    dwell_hours = COALESCE(port_calls.dwell_hours, EXCLUDED.dwell_hours)""",
                [calls],
            )
        if anomalies := batch["anomalies"]:
            db.execute(
                _insert_sql("vessel_anomalies", ANOMALY_COLUMNS) + " ON CONFLICT DO NOTHING",
                [anomalies],
            )
        db.commit()
    except Exception:
        db.rollback()
        raise


class BatchWriter:
    def __init__(self, db: duckdb.DuckDBPyConnection):
        self.db = db
        self._lock = RLock()
        self._pending: dict[str, dict] = {name: {} for name in BATCH_COLUMNS}

    @classmethod
    def open(cls, settings: Settings) -> "BatchWriter":
        db = connect(settings)
        try:
            migrate(db)
        except BaseException:
            db.close()
            raise
        return cls(db)

    def write_ports(self, ports: list[Port]) -> None:
        if ports:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in PORT_COLUMNS if column != "port_id"
            )
            self.serialized(
                lambda db: db.execute(
                    _insert_sql("ports", PORT_COLUMNS)
                    + f" ON CONFLICT (port_id) DO UPDATE SET {updates}, updated_at = now()",
                    [_records(ports, PORT_COLUMNS)],
                )
            )

    def serialized[T](self, operation: Callable[[duckdb.DuckDBPyConnection], T]) -> T:
        with self._lock:
            return operation(self.db)

    def position(self, position: AISPosition) -> None:
        key = (position.mmsi, position.ts, position.source)
        self._pending["positions"].setdefault(key, position)

    def snapshot(self, snapshot: VesselLatestState) -> None:
        latest = self._pending["latest"]
        previous = latest.get(snapshot.mmsi)
        if previous is None or snapshot.ts >= previous.ts:
            latest[snapshot.mmsi] = snapshot

    def vessel(self, vessel: VesselStatic) -> None:
        self._pending["vessels"][vessel.mmsi] = vessel

    def call(self, call: PortCall) -> None:
        self._pending["calls"][call.call_id] = call

    def anomaly(self, anomaly: VesselAnomaly) -> None:
        self._pending["anomalies"].setdefault(anomaly.event_id, anomaly)

    async def _flush(self) -> None:
        if not any(self._pending.values()):
            return
        pending = self._pending
        self._pending = {name: {} for name in pending}
        try:
            await asyncio.to_thread(
                self.serialized,
                lambda db: _write(
                    db,
                    {
                        name: _records(rows.values(), BATCH_COLUMNS[name])
                        for name, rows in pending.items()
                    },
                ),
            )
        except Exception:
            for name, rows in pending.items():
                self._pending[name] = (
                    self._pending[name] | rows
                    if name == "positions"
                    else rows | self._pending[name]
                )
            raise

    async def run(self, stop: asyncio.Event) -> None:
        first_batch = True
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if not any(self._pending.values()):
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
