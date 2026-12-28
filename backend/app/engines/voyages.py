import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from itertools import pairwise
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from statistics import mean

import duckdb

from app.db.bronze import daily_files
from app.db.connection import read_rows
from app.engines.emissions import METHOD_VERSION, estimate_ttw, estimate_ttw_v1, phase_for
from app.engines.recognition import infer_glec_vessel_class
from app.engines.sea_gap import port_index, repair
from app.ingestion.source_licenses import AIS_SOURCE_REGISTRY, COMMERCIAL_SAFE_SOURCES
from app.schemas import AISPosition, PortCall, VesselEmissionsMRV, VesselStatic, Voyage, as_utc

logger = logging.getLogger(__name__)
KM_PER_NM = 1.852
STITCH_WINDOW = timedelta(days=90)
# Real positions on each side of a gap that an estimate may not overlap.
TRACK_FIXES = 10
GAP = timedelta(hours=1)
VOYAGE_PARQUET_COLUMNS = tuple(
    name for name in Voyage.model_fields if name not in {"ais_position_count", "created_at"}
) + ("estimated_route_km",)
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


ARCHIVED_AIS = """(
    SELECT * FROM read_parquet(?, hive_partitioning = true, union_by_name = true)
    UNION ALL BY NAME SELECT NULL::VARCHAR AS source WHERE FALSE
)"""


def _track_rows(
    db: duckdb.DuckDBPyConnection,
    mmsi: int,
    start: datetime,
    end: datetime,
    lake: str | None,
    columns: tuple[str, ...],
) -> tuple[list[tuple], list[tuple], bool]:
    fields = ", ".join(columns)
    query = f"SELECT {fields} FROM {{table}} WHERE mmsi = ? AND ts BETWEEN ? AND ?"
    start, end = as_utc(start), as_utc(end)
    bounds = [mmsi, start.replace(tzinfo=None), end.replace(tzinfo=None)]
    hot = db.execute(query.format(table="ais_positions"), bounds).fetchall()
    archive = []
    if lake:
        days = (end.date() - start.date()).days
        try:
            # A compacted day is its daily file; other days are every hourly file present,
            # recorded or not, as before compaction existed.
            daily = daily_files(db, lake, start.date(), end.date())
            patterns = [
                f"{lake}/ais/dt={day}/hour=*.parquet"
                for i in range(days + 1)
                if (day := start.date() + timedelta(days=i)) not in daily
            ]
            files = list(daily.values())
            if patterns and lake.startswith("r2://"):
                files += [
                    row[0]
                    for row in db.execute(
                        "SELECT file FROM glob(?)",
                        [patterns],
                    ).fetchall()
                ]
            elif patterns:
                files += [
                    str(file)
                    for pattern in patterns
                    for file in Path(pattern).parent.glob("hour=*.parquet")
                ]
            if files:
                archive = db.execute(
                    query.format(table=ARCHIVED_AIS),
                    [files, *bounds],
                ).fetchall()
        except (duckdb.IOException, duckdb.HTTPException):
            logger.warning(
                "AIS archive unavailable for MMSI %s, using hot positions", mmsi, exc_info=True
            )
            return hot, archive, False
    return hot, archive, True


def _track_points(db, mmsi: int, start: datetime, end: datetime, lake: str | None):
    points, commercial_safe, _ = track_read(db, mmsi, start, end, lake)
    return points, commercial_safe


def track_read(db, mmsi: int, start: datetime, end: datetime, lake: str | None):
    """Positions of a ship between two times, whether all its sources are commercially safe,
    and whether the read was complete (no archive failure)."""
    columns = tuple(AISPosition.model_fields)
    hot, archive, complete = _track_rows(db, mmsi, start, end, lake, columns)
    source_index = columns.index("source")
    commercial_safe = complete and all(
        row[source_index] in COMMERCIAL_SAFE_SOURCES for row in hot + archive
    )
    # Count one fix per timestamp. Hot fixes win over their archived copies.
    points = {}
    for row in (
        sorted(hot, key=lambda row: row[source_index] or "")
        + sorted(archive, key=lambda row: row[source_index] or "")
    ):
        values = dict(zip(columns, row, strict=True))
        values["source"] = values["source"] or ""
        point = AISPosition.model_validate(values)
        points.setdefault(point.ts, point)
    return [points[ts] for ts in sorted(points)], commercial_safe, complete


def ais_sources(db, legs: list[dict], lake: str) -> set[str]:
    sources = set()
    with db.cursor() as reader:
        for leg in legs:
            hot, archive, _ = _track_rows(
                reader, leg["mmsi"], leg["departure_ts"], leg["arrival_ts"], lake, ("source",),
            )
            for (source,) in hot + archive:
                if source in AIS_SOURCE_REGISTRY and (
                    not leg["commercial_safe"] or source in COMMERCIAL_SAFE_SOURCES
                ):
                    sources.add("AIS_" + source.upper())
                elif not leg["commercial_safe"]:
                    sources.add("AIS")
    return sources or {"AIS"}


Fix = tuple  # (ts, latitude, longitude, sog_knots, nav_status)
EARTH_RADIUS_M = 6_371_008.8


@dataclass
class LegEmissions:
    """CO2 of a leg, split by phase (kg and hours per UNDERWAY, MANEUVERING, ANCHORED, BERTHED)."""

    nm: float = 0.0
    co2_kg: float = 0.0
    calibrated: bool = False
    phase_kg: dict[str, float] = field(default_factory=dict)
    phase_h: dict[str, float] = field(default_factory=dict)
    rejected: list[dict] = field(default_factory=list)
    repairs: list[dict] = field(default_factory=list)
    method_version: int = METHOD_VERSION


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lat2 = radians(lat1), radians(lat2)
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1, sqrt(h))) / (1000 * KM_PER_NM)


def segment_kg(vessel, mrv, version, sog, nav, nm, hours, with_rate=False):
    """Phase and CO2 of one segment between two fixes, as ``leg_emissions`` counts it."""
    if hours <= 0:
        return ("UNDERWAY", 0.0, None) if with_rate else ("UNDERWAY", 0.0)
    speed = sog if sog is not None else nm / hours
    if version == 1:
        mode = "MANEUVERING" if speed <= 1 or nav in (1, 5) else "UNDERWAY"
        rate = estimate_ttw_v1(vessel, speed, mode, mrv)
    else:
        mode = phase_for(speed, nav)
        rate = estimate_ttw(vessel, speed, mode, mrv)
    kg = rate.kg_per_nm * nm if rate.kg_per_nm is not None and nm else rate.kg_per_hour * hours
    return (mode, kg, rate) if with_rate else (mode, kg)


def leg_emissions(
    fixes: list[Fix],
    vessel: VesselStatic,
    mrv: VesselEmissionsMRV | None,
    version: int = METHOD_VERSION,
    *,
    count_stationary: bool = True,
    ports=None,
    repairer=repair,
) -> LegEmissions:
    """Integrate CO2 over consecutive fixes (sorted by time, one per timestamp).

    Each segment takes the speed of its first fix (or its own mean speed when SOG is missing)
    and that fix's phase. Version 2 counts a segment without distance by its hours: a ship at
    anchor whose fixes repeat the same point still burns fuel. Version 1 skipped such segments;
    ``count_stationary`` counts them in version 1 too, for fixes whose stationary periods were
    compressed to a few points (Silver), so that both versions see the same activity.
    """
    result = LegEmissions(method_version=version)
    # The fastest speed the ship reported on this leg (AIS 102.3 means not available), with a
    # margin and a 15 kn floor, bounds the speed a repaired passage may imply.
    top = max((fix[3] for fix in fixes if fix[3] is not None and 0 < fix[3] < 50), default=0)
    max_kn = min(60, max(15, 1.25 * top))
    lonlat = [[lon, lat] for _, lat, lon, _, _ in fixes]
    for i, ((ts1, lat1, lon1, sog1, nav1), (ts2, lat2, lon2, _, _)) in enumerate(pairwise(fixes)):
        segment_nm = _haversine_nm(lat1, lon1, lat2, lon2)
        hours = (ts2 - ts1).total_seconds() / 3600
        if version >= 3 and segment_nm >= 2 / KM_PER_NM:
            # The real track next to the gap, which an estimate may not run over: positions less
            # than an hour apart, up to TRACK_FIXES each side. Another gap's straight line is no
            # real track.
            first, last = i, i + 1
            while first > max(0, i - TRACK_FIXES) and fixes[first][0] - fixes[first - 1][0] < GAP:
                first -= 1
            while (last < min(len(fixes) - 1, i + 1 + TRACK_FIXES)
                   and fixes[last + 1][0] - fixes[last][0] < GAP):  # fmt: skip
                last += 1
            track = (lonlat[first : i + 1], lonlat[i + 1 : last + 1])
            gap = repairer(ts1, ts2, [lon1, lat1], [lon2, lat2], segment_nm * KM_PER_NM,
                           _haversine_nm, max_kn, ports, track, ship=vessel)
            if gap and gap["method"] == "not_repaired":
                result.rejected.append(gap)
            elif gap:
                filled_nm = gap["filled_km"] / KM_PER_NM
                # The CO2 the estimate adds, kept with it so it can be taken back exactly.
                gap["extra_kg"] = (
                    segment_kg(vessel, mrv, version, sog1, nav1, filled_nm, hours)[1]
                    - segment_kg(vessel, mrv, version, sog1, nav1, segment_nm, hours)[1]
                )
                result.repairs.append(gap)
                segment_nm = filled_nm
        result.nm += segment_nm
        if hours <= 0 or (not segment_nm and not count_stationary):
            continue
        mode, kg, rate = segment_kg(vessel, mrv, version, sog1, nav1, segment_nm, hours, True)
        result.co2_kg += kg
        result.phase_kg[mode] = result.phase_kg.get(mode, 0.0) + kg
        result.phase_h[mode] = result.phase_h.get(mode, 0.0) + hours
        result.calibrated |= rate.basis == "MRV_CALIBRATED"
    return result


def assemble_voyage(
    db: duckdb.DuckDBPyConnection,
    arrival: PortCall,
    lake: str | None = None,
) -> Voyage | None:
    assembled = assemble_leg(db, arrival, lake)
    return assembled[0] if assembled else None


def assemble_leg(
    db: duckdb.DuckDBPyConnection,
    arrival: PortCall,
    lake: str | None = None,
) -> "tuple[Voyage, LegEmissions] | None":
    """The leg that ends with this arrival, and its CO2 by phase."""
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
    call = dict(zip([column[0] for column in db.description[:-2]], row[:-2], strict=True))
    if call["detection_source"] not in {"LOCAL_GEOFENCE", "DIGITRAFFIC"}:
        return None
    origin = PortCall.model_validate(call)
    assert origin.departure_ts is not None
    if arrival.imo and origin.imo and arrival.imo != origin.imo:
        return None
    hours = (arrival.arrival_ts - origin.departure_ts).total_seconds() / 3600
    points, commercial_safe = _track_points(
        db, arrival.mmsi, origin.departure_ts, arrival.arrival_ts, lake
    )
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

    emissions = leg_emissions(
        [(p.ts, p.latitude, p.longitude, p.sog_knots, p.nav_status) for p in points], vessel, mrv,
        ports=cache(lambda: port_index(db)),
    )
    nm, co2_kg, calibrated = emissions.nm, emissions.co2_kg, emissions.calibrated
    if not nm:
        return None
    speeds = [point.sog_knots for point in points if point.sog_knots is not None]
    hours_seen = {int((point.ts - origin.departure_ts).total_seconds() / 3600) for point in points}
    voyage = Voyage(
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
        commercial_safe=commercial_safe,
    )
    return voyage, emissions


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
