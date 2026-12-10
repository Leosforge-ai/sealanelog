import asyncio
import logging
from datetime import datetime
from pathlib import Path

import duckdb

from app.config import Settings
from app.db.connection import connect, migrate
from app.engines.recognition import infer_glec_vessel_class
from app.engines.voyages import MRV_PARQUET_COLUMNS, VOYAGE_PARQUET_COLUMNS, assemble_voyage
from app.schemas import (
    AISPosition,
    Port,
    PortCall,
    VesselAnomaly,
    VesselEmissionsMRV,
    VesselLatestState,
    VesselStatic,
    Voyage,
    as_utc,
)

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
    "data_sources",
    "first_seen_at",
    "last_updated_at",
)
LATEST_COLUMNS = tuple(column for column in POSITION_COLUMNS if column != "eta_raw") + (
    "current_port_id",
    "port_state",
    "live_ttw_kg_co2_hr",
    "live_ttw_kg_co2_nm",
    "emissions_basis",
)
PORT_COLUMNS = tuple(name for name in Port.model_fields if name != "updated_at")
CALL_COLUMNS = tuple(PortCall.model_fields)
ANOMALY_COLUMNS = tuple(VesselAnomaly.model_fields)
BATCH_COLUMNS = {
    "positions": POSITION_COLUMNS,
    "latest": LATEST_COLUMNS,
    "vessels": STATIC_COLUMNS,
    "calls": CALL_COLUMNS,
    "arrivals": CALL_COLUMNS,
    "anomalies": ANOMALY_COLUMNS,
}
MRV_COLUMNS = tuple(name for name in VesselEmissionsMRV.model_fields if name != "ingested_at")
VOYAGE_COLUMNS = tuple(name for name in Voyage.model_fields if name != "created_at")
CARBON_EXPORTS = {
    "voyages": ("voyages", "events/voyages.parquet", VOYAGE_PARQUET_COLUMNS, "created_at"),
    "thetis_mrv": (
        "vessel_emissions_mrv", "reference/thetis_mrv.parquet", MRV_PARQUET_COLUMNS, "ingested_at",
    ),
}


def _records(models, columns: tuple[str, ...]) -> list[dict]:
    return [
        {
            key: as_utc(value).replace(tzinfo=None) if isinstance(value, datetime) else value
            for key, value in model.model_dump(include=set(columns)).items()
        }
        for model in models
    ]


def _insert_sql(table: str, columns: tuple[str, ...]) -> str:
    fields = ", ".join(columns)
    values = ", ".join(f"row_data.{column}" for column in columns)
    return f"INSERT INTO {table} ({fields}) SELECT {values} FROM (SELECT unnest(?) AS row_data)"


def _write(
    db: duckdb.DuckDBPyConnection, batch: dict[str, list], lake: str | None, retention_hours: int,
) -> None:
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
                if column not in {"mmsi", "data_sources", "first_seen_at"}
            )
            db.execute(
                _insert_sql("vessels", STATIC_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}, "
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
        voyages = []
        for arrival in batch["arrivals"]:
            voyage = assemble_voyage(db, PortCall.model_validate(arrival), lake, retention_hours)
            if voyage:
                voyages.append(voyage)
        if voyages:
            db.execute(
                _insert_sql("voyages", VOYAGE_COLUMNS) + " ON CONFLICT DO NOTHING",
                [_records(voyages, VOYAGE_COLUMNS)],
            )
        db.commit()
    except Exception:
        db.rollback()
        raise


class BatchWriter:
    def __init__(self, db: duckdb.DuckDBPyConnection, settings: Settings | None = None):
        self.db = db
        self.settings = settings
        self._pending: dict[str, dict] = {name: {} for name in BATCH_COLUMNS}

    @classmethod
    def open(cls, settings: Settings) -> "BatchWriter":
        db = connect(settings)
        try:
            migrate(db)
        except BaseException:
            db.close()
            raise
        return cls(db, settings)

    def write_mrv(self, records: list[VesselEmissionsMRV]) -> None:
        if not records:
            return
        self.db.begin()
        try:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in MRV_COLUMNS
                if column not in {"imo", "reporting_year"}
            )
            self.db.execute(
                _insert_sql("vessel_emissions_mrv", MRV_COLUMNS)
                + " ON CONFLICT (imo, reporting_year) DO UPDATE SET "
                + f"{updates}, ingested_at = now()",
                [_records(records, MRV_COLUMNS)],
            )
            vessels = self.db.execute(
                """
                SELECT v.mmsi, v.ais_ship_type, v.length_m, v.beam_m, mrv.mrv_ship_type
                FROM vessels v
                JOIN (
                    SELECT imo, mrv_ship_type FROM vessel_emissions_mrv
                    WHERE mrv_ship_type IS NOT NULL AND imo IN (SELECT unnest(?))
                    QUALIFY row_number() OVER (PARTITION BY imo ORDER BY reporting_year DESC) = 1
                ) mrv ON mrv.imo = v.imo
                """,
                [list({record.imo for record in records})],
            ).fetchall()
            updates = [
                (infer_glec_vessel_class(ship_type, length, beam, mrv_ship_type=mrv_type), mmsi)
                for mmsi, ship_type, length, beam, mrv_type in vessels
            ]
            if updates:
                self.db.execute(
                    """
                    UPDATE vessels SET glec_vessel_class = row_data.vessel_class
                    FROM (SELECT unnest(?) AS row_data)
                    WHERE vessels.mmsi = row_data.mmsi
                    """,
                    [[{"vessel_class": vessel_class, "mmsi": mmsi}
                      for vessel_class, mmsi in updates]],
                )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def export_carbon_parquet(self, dataset: str) -> None:
        if self.settings is None:
            return
        table, path, columns, timestamp = CARBON_EXPORTS[dataset]
        uri = f"{self.settings.lake_base_uri}/{path}"
        count, newest = self.db.execute(
            f"SELECT count(*), max({timestamp}) FROM {table}",
        ).fetchone()
        watermark = self.db.execute(
            """SELECT 1 FROM lake_watermarks WHERE dataset = ? AND last_flush_uri = ?
               AND row_count = ? AND last_flushed_ts >= ?""",
            [dataset, uri, count, newest],
        ).fetchone()
        if not count or watermark:
            return

        target = uri
        local = not self.settings.r2_enabled
        if local:
            Path(uri).parent.mkdir(parents=True, exist_ok=True)
            target += ".tmp"
        self.db.execute(
            f"COPY (SELECT {', '.join(columns)} FROM {table}) TO ? "
            "(FORMAT PARQUET, COMPRESSION ZSTD)",
            [target],
        )
        if local:
            Path(target).replace(uri)
        self.db.execute(
            """
            INSERT INTO lake_watermarks (dataset, last_flushed_ts, last_flush_uri, row_count)
            VALUES (?, now(), ?, ?) ON CONFLICT (dataset) DO UPDATE SET
                last_flushed_ts = EXCLUDED.last_flushed_ts,
                last_flush_uri = EXCLUDED.last_flush_uri,
                row_count = EXCLUDED.row_count, updated_at = now()
            """,
            [dataset, uri, count],
        )

    def write_ports(self, ports: list[Port]) -> None:
        if ports:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in PORT_COLUMNS if column != "port_id"
            )
            self.db.execute(
                _insert_sql("ports", PORT_COLUMNS)
                + f" ON CONFLICT (port_id) DO UPDATE SET {updates}, updated_at = now()",
                [_records(ports, PORT_COLUMNS)],
            )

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
        if call.detection_source == "LOCAL_GEOFENCE" and call.departure_ts is None:
            self._pending["arrivals"][call.call_id] = call

    def anomaly(self, anomaly: VesselAnomaly) -> None:
        self._pending["anomalies"].setdefault(anomaly.event_id, anomaly)

    async def _flush(self) -> None:
        if not any(self._pending.values()):
            return
        pending = self._pending
        self._pending = {name: {} for name in pending}
        try:
            await asyncio.to_thread(
                _write,
                self.db,
                {
                    name: _records(rows.values(), BATCH_COLUMNS[name])
                    for name, rows in pending.items()
                },
                self.settings.lake_base_uri if self.settings else None,
                self.settings.hot_buffer_retention_hours if self.settings else 48,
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
        next_export = 0.0
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if any(self._pending.values()):
                    try:
                        await self._flush()
                    except duckdb.Error:
                        logger.exception("DuckDB batch failed with pending writes retained")
                    else:
                        if first_batch:
                            logger.info("DuckDB committed first 5-second hot buffer batch")
                            first_batch = False
                if loop.time() >= next_export:
                    await self._export_carbon()
                    next_export = loop.time() + 15 * 60
        await self._flush()
        await self._export_carbon()

    async def _export_carbon(self) -> None:
        for dataset in CARBON_EXPORTS:
            try:
                await asyncio.to_thread(self.export_carbon_parquet, dataset)
            except (duckdb.Error, OSError):
                logger.exception("Could not export %s Parquet", dataset)
