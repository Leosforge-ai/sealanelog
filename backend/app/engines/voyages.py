import logging
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import mean

import duckdb

from app.db.connection import read_rows
from app.engines.emissions import estimate_ttw
from app.engines.recognition import infer_glec_vessel_class
from app.geo import distance_m
from app.schemas import AISPosition, PortCall, VesselEmissionsMRV, VesselStatic, Voyage, as_utc

logger = logging.getLogger(__name__)
KM_PER_NM = 1.852
STITCH_WINDOW = timedelta(days=90)
VOYAGE_PARQUET_COLUMNS = tuple(
    name for name in Voyage.model_fields if name not in {"ais_position_count", "created_at"}
)
MRV_PARQUET_COLUMNS = (
    "imo",
    "reporting_year",
    "mrv_ship_type",
    "total_co2_tonnes",
    "total_co2eq_tonnes",
    "ttw_kg_co2_per_nm",
    "ttw_g_co2_per_transport_work",
    "transport_work_unit",
)


def _track_rows(
    db: duckdb.DuckDBPyConnection,
    mmsi: int,
    start: datetime,
    end: datetime,
    lake: str | None,
    columns: tuple[str, ...],
) -> tuple[list[tuple], list[tuple]]:
    fields = ", ".join(columns)
    query = f"SELECT {fields} FROM {{table}} WHERE mmsi = ? AND ts BETWEEN ? AND ?"
    start, end = as_utc(start), as_utc(end)
    bounds = [mmsi, start.replace(tzinfo=None), end.replace(tzinfo=None)]
    hot = db.execute(query.format(table="ais_positions"), bounds).fetchall()
    archive = []
    if lake:
        days = (end.date() - start.date()).days
        patterns = [
            f"{lake}/ais/dt={start.date() + timedelta(days=i)}/hour=*.parquet"
            for i in range(days + 1)
        ]
        try:
            if lake.startswith("r2://"):
                files = [
                    row[0]
                    for row in db.execute(
                        "SELECT file FROM glob(?)",
                        [patterns],
                    ).fetchall()
                ]
            else:
                files = [
                    str(file)
                    for pattern in patterns
                    for file in Path(pattern).parent.glob("hour=*.parquet")
                ]
            if files:
                archive = db.execute(
                    query.format(
                        table="read_parquet(?, hive_partitioning = true, union_by_name = true)",
                    ),
                    [files, *bounds],
                ).fetchall()
        except (duckdb.IOException, duckdb.HTTPException):
            logger.warning(
                "AIS archive unavailable for MMSI %s, using hot positions", mmsi, exc_info=True
            )
    return hot, archive


def _track_points(db, mmsi: int, start: datetime, end: datetime, lake: str | None):
    columns = tuple(AISPosition.model_fields)
    hot, archive = _track_rows(db, mmsi, start, end, lake, columns)
    source_index = columns.index("source")
    # Count one fix per timestamp. Hot fixes win over their archived copies.
    points = {}
    for row in (
        sorted(hot, key=lambda row: row[source_index])
        + sorted(archive, key=lambda row: row[source_index])
    ):
        point = AISPosition.model_validate(dict(zip(columns, row, strict=True)))
        points.setdefault(point.ts, point)
    return [points[ts] for ts in sorted(points)]


def ais_sources(db, legs: list[dict], lake: str, retention_hours: int) -> set[str]:
    cutoff = datetime.now(UTC) - timedelta(hours=retention_hours)
    sources = set()
    with db.cursor() as reader:
        for leg in legs:
            start = leg["departure_ts"]
            hot, archive = _track_rows(
                reader, leg["mmsi"], start, leg["arrival_ts"],
                lake if as_utc(start) < cutoff else None, ("source",),
            )
            sources.update("AIS_" + source.upper() for (source,) in hot + archive)
    return sources or {"AIS"}


def assemble_voyage(
    db: duckdb.DuckDBPyConnection,
    arrival: PortCall,
    lake: str | None = None,
    retention_hours: int = 48,
) -> Voyage | None:
    # Use this transaction's connection so first and second berths can share one flush.
    db.execute(
        """
        SELECT call.*, origin.unlocode, dest.unlocode
        FROM port_calls call
        JOIN ports origin ON origin.port_id = call.port_id
        JOIN ports dest ON dest.port_id = ?
        WHERE call.mmsi = ? AND call.departure_ts < ?
        ORDER BY call.departure_ts DESC, call.call_id LIMIT 1
        """,
        [arrival.port_id, arrival.mmsi, arrival.arrival_ts.replace(tzinfo=None)],
    )
    row = db.fetchone()
    if row is None:
        return None
    origin = PortCall.model_validate(
        dict(
            zip(
                [column[0] for column in db.description[:-2]],
                row[:-2],
                strict=True,
            )
        )
    )
    assert origin.departure_ts is not None
    if arrival.imo and origin.imo and arrival.imo != origin.imo:
        return None
    hours = (arrival.arrival_ts - origin.departure_ts).total_seconds() / 3600
    # Fresh legs are entirely in the hot buffer while old/replayed legs may use the lake.
    now = datetime.now(arrival.arrival_ts.tzinfo)
    archive = lake if origin.departure_ts < now - timedelta(hours=retention_hours) else None
    points = _track_points(db, arrival.mmsi, origin.departure_ts, arrival.arrival_ts, archive)
    if len(points) < 2:
        return None

    db.execute("SELECT * FROM vessels WHERE mmsi = ?", [arrival.mmsi])
    static = db.fetchone()
    vessel = (
        VesselStatic.model_validate(
            dict(
                zip(
                    [column[0] for column in db.description],
                    static,
                    strict=True,
                )
            )
        )
        if static
        else VesselStatic(mmsi=arrival.mmsi)
    )
    imo = arrival.imo or origin.imo or vessel.imo
    if imo and vessel.imo and imo != vessel.imo:
        vessel = VesselStatic(mmsi=arrival.mmsi, imo=imo)
    mrv = None
    if imo:
        db.execute(
            """
            SELECT * FROM vessel_emissions_mrv
            WHERE imo = ? AND ttw_kg_co2_per_nm > 0 AND isfinite(ttw_kg_co2_per_nm)
            ORDER BY reporting_year DESC LIMIT 1
            """,
            [imo],
        )
        mrv_row = db.fetchone()
        if mrv_row:
            mrv = VesselEmissionsMRV.model_validate(
                dict(
                    zip(
                        [column[0] for column in db.description],
                        mrv_row,
                        strict=True,
                    )
                )
            )
            if mrv.mrv_ship_type and not vessel.glec_vessel_class:
                vessel = vessel.model_copy(
                    update={"glec_vessel_class": infer_glec_vessel_class(
                        vessel.ais_ship_type, vessel.length_m, vessel.beam_m,
                        mrv_ship_type=mrv.mrv_ship_type,
                    )}
                )

    nm = 0.0
    co2_kg = 0.0
    calibrated = False
    for first, last in pairwise(points):
        segment_nm = distance_m(first, last) / (1000 * KM_PER_NM)
        nm += segment_nm
        if not segment_nm:
            continue
        elapsed_hours = (last.ts - first.ts).total_seconds() / 3600
        speed = first.sog_knots if first.sog_knots is not None else segment_nm / elapsed_hours
        mode = "MANEUVERING" if speed <= 1 or first.nav_status in (1, 5) else "UNDERWAY"
        rate = estimate_ttw(vessel, speed, mode, mrv)
        co2_kg += (
            rate.kg_per_nm * segment_nm
            if rate.kg_per_nm is not None
            else rate.kg_per_hour * elapsed_hours
        )
        calibrated |= rate.basis == "MRV_CALIBRATED"

    if not nm:
        return None
    speeds = [point.sog_knots for point in points if point.sog_knots is not None]
    hours_seen = {int((point.ts - origin.departure_ts).total_seconds() / 3600) for point in points}
    return Voyage(
        voyage_id=f"{origin.call_id}>{arrival.call_id}",
        mmsi=arrival.mmsi,
        imo=imo,
        origin_port_id=origin.port_id,
        origin_unlocode=row[-2],
        dest_port_id=arrival.port_id,
        dest_unlocode=row[-1],
        departure_ts=origin.departure_ts,
        arrival_ts=arrival.arrival_ts,
        actual_sailed_km=nm * KM_PER_NM,
        actual_sailed_nm=nm,
        avg_sog_knots=mean(speeds) if speeds else nm / hours,
        ais_position_count=len(points),
        ais_coverage_pct=len(hours_seen) / (int(hours) + 1),
        estimated_voyage_ttw_t_co2=co2_kg / 1000,
        ttw_kg_co2_per_nm=co2_kg / nm,
        intensity_source="EU_THETIS_MRV" if calibrated else "AIS_PHYSICS",
        mrv_reporting_year=mrv.reporting_year if calibrated else None,
    )


def utc_string(value: datetime) -> str:
    return as_utc(value).isoformat(timespec="seconds").replace("+00:00", "Z")


def published_uri(db, dataset: str, newest: datetime | None) -> str | None:
    if newest is None:
        return None
    rows = read_rows(
        db,
        "SELECT last_flush_uri FROM lake_watermarks WHERE dataset = ? AND last_flushed_ts >= ?",
        [dataset, newest],
    )
    return rows[0]["last_flush_uri"] if rows else None
