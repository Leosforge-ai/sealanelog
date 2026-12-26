from datetime import UTC, date, datetime, time
from itertools import groupby
from typing import Annotated, get_args

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import TypeAdapter, ValidationError

from app.db.connection import read_rows
from app.engines.emissions import estimate_ttw, factors_for
from app.engines.recognition import infer_glec_vessel_class
from app.engines.voyages import (
    STITCH_WINDOW,
    VOYAGE_PARQUET_COLUMNS,
    ais_sources,
    published_uri,
    utc_string,
)
from app.ingestion.source_licenses import AIS_SOURCE_REGISTRY
from app.schemas import MMSI, GLECVesselClass, UNLocode, VesselStatic, as_utc

router = APIRouter(prefix="/api/voyages")
IMO = Annotated[int, Query(ge=1_000_000, le=9_999_999)]
timestamp_adapter = TypeAdapter(datetime)


def _voyages(
    db, imo, mmsi, origin=None, dest=None, since=None, until=None, limit=None,
    *, commercial_safe_only=False,
):
    columns = ", ".join(
        {
            "estimated_route_km": "coalesce(r.filled_km, 0) AS estimated_route_km",
            "imo": "coalesce(v.imo, registry.imo) AS imo",
            "commercial_safe": "v.commercial_safe IS TRUE AS commercial_safe",
        }.get(column, f"v.{column}")
        for column in VOYAGE_PARQUET_COLUMNS
    )
    filters = [
        ("coalesce(v.imo, registry.imo) = ?", imo),
        ("v.mmsi = ?", mmsi),
        ("v.origin_unlocode = ?", origin),
        ("v.dest_unlocode = ?", dest),
        ("v.arrival_ts >= ?", since),
        ("v.arrival_ts <= ?", until),
    ]
    where = " AND ".join(
        ["v.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)"]
        + [clause for clause, value in filters if value is not None]
    )
    if commercial_safe_only:
        where = " AND ".join(filter(None, (where, "v.commercial_safe IS TRUE")))
    params = [value for _, value in filters if value is not None]
    return read_rows(
        db,
        f"""SELECT {columns}, v.created_at FROM voyages v
            LEFT JOIN voyage_repairs r USING (voyage_id)
            LEFT JOIN vessels registry USING (mmsi)
            WHERE {where}
            ORDER BY v.arrival_ts DESC, v.departure_ts DESC, v.voyage_id
            {"" if limit is None else "LIMIT ?"}""",
        params if limit is None else [*params, limit],
    )


@router.get("")
def list_voyages(
    request: Request,
    imo: IMO | None = None,
    mmsi: MMSI | None = None,
    origin: UNLocode | None = None,
    dest: UNLocode | None = None,
    since: Annotated[str | None, Query(alias="from")] = None,
    until: Annotated[str | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    commercial_safe_only: bool = False,
) -> list[dict]:
    def timestamp(value: str | None, date_time: time):
        if value is None:
            return None
        try:
            if len(value) == 10:
                return datetime.combine(date.fromisoformat(value), date_time)
            return as_utc(timestamp_adapter.validate_python(value)).replace(tzinfo=None)
        except (ValueError, ValidationError):
            raise HTTPException(422, "'from' and 'to' must be ISO dates or timestamps") from None

    start, end = timestamp(since, time.min), timestamp(until, time.max)
    if start and end and start > end:
        raise HTTPException(422, "'from' must be on or before 'to'")
    return [
        {
            key: utc_string(value) if isinstance(value, datetime) else value
            for key, value in row.items()
            if key != "created_at"
        }
        for row in _voyages(
            request.app.state.store.writer.db,
            imo,
            mmsi,
            origin,
            dest,
            start,
            end,
            limit,
            commercial_safe_only=commercial_safe_only,
        )
    ]


def _stitch(
    rows: list[dict], origin: str | None, dest: str | None, target: date | None,
    *, commercial_safe_only: bool = False,
):
    ordered = sorted(rows, key=lambda row: row["mmsi"])
    candidates = []
    # A filtered leg breaks continuity even when the ports on either side match.
    eligible_runs = (
        list(run)
        for _, vessel_legs in groupby(ordered, key=lambda row: row["mmsi"])
        for eligible, run in groupby(
            vessel_legs, key=lambda leg: not commercial_safe_only or leg["commercial_safe"]
        )
        if eligible
    )
    for legs in eligible_runs:
        for i, end in enumerate(legs):
            difference = abs((end["arrival_ts"].date() - target).days) if target else 0
            if difference > 30 or (dest and end["dest_unlocode"] != dest):
                continue
            chain = [end]
            first = end
            if origin and dest:
                imo = end["imo"]
                for prior in legs[i + 1 :]:
                    if first["origin_unlocode"] == origin:
                        break
                    if end["arrival_ts"] - prior["departure_ts"] > STITCH_WINDOW:
                        continue
                    if prior["arrival_ts"] > first["departure_ts"]:
                        continue
                    if prior["dest_port_id"] != first["origin_port_id"] or (
                        imo and prior["imo"] and imo != prior["imo"]
                    ):
                        break
                    imo = imo or prior["imo"]
                    chain.append(prior)
                    first = prior
                if len(chain) > 1 and end["arrival_ts"] - first["departure_ts"] > STITCH_WINDOW:
                    continue
            if origin and first["origin_unlocode"] != origin:
                continue
            candidates.append((difference, end["arrival_ts"], list(reversed(chain))))
    if candidates:
        closest = min(candidate[0] for candidate in candidates)
        return max((item for item in candidates if item[0] == closest), key=lambda item: item[1])[2]
    return []


def _vessel(store, imo, mmsi):
    if mmsi is not None:
        live = store.vessels.get(mmsi)
    else:
        live = max(
            (vessel for vessel in tuple(store.vessels.values()) if vessel.imo == imo),
            key=lambda vessel: vessel.last_updated_at or datetime.min.replace(tzinfo=UTC),
            default=None,
        )
    if live and (imo is None or live.imo == imo):
        return live
    rows = read_rows(
        store.writer.db,
        """SELECT * FROM vessels WHERE (? IS NULL OR imo = ?) AND (? IS NULL OR mmsi = ?)
           ORDER BY last_updated_at DESC NULLS LAST, mmsi LIMIT 1""",
        [imo, imo, mmsi, mmsi],
    )
    return VesselStatic.model_validate(rows[0]) if rows else None


def _mrv(db, imo, year=None):
    if imo is None:
        return None
    rows = read_rows(
        db,
        """SELECT * FROM vessel_emissions_mrv
           WHERE imo = ? AND (? IS NULL OR reporting_year = ?)
           ORDER BY (ttw_kg_co2_per_nm > 0 AND isfinite(ttw_kg_co2_per_nm))
               DESC NULLS LAST, reporting_year DESC LIMIT 1""",
        [imo, year, year],
    )
    return rows[0] if rows else None


def _weighted(legs, field, weights):
    available = [
        (leg[field], weight)
        for leg, weight in zip(legs, weights, strict=True)
        if leg[field] is not None and weight > 0
    ]
    return (
        sum(value * weight for value, weight in available) / sum(w for _, w in available)
        if available
        else None
    )


def _exact(db, legs, settings):
    first, last = legs[0], legs[-1]
    distances = [leg["actual_sailed_nm"] for leg in legs]
    times = [(leg["arrival_ts"] - leg["departure_ts"]).total_seconds() for leg in legs]
    voyage = {
        "voyage_ids": [leg["voyage_id"] for leg in legs],
        "origin_unlocode": first["origin_unlocode"],
        "dest_unlocode": last["dest_unlocode"],
        "intermediate_hubs": [leg["dest_unlocode"] for leg in legs[:-1] if leg["dest_unlocode"]],
        "departure_ts": utc_string(first["departure_ts"]),
        "arrival_ts": utc_string(last["arrival_ts"]),
        "actual_sailed_km": sum(leg["actual_sailed_km"] for leg in legs),
        "actual_sailed_nm": sum(distances),
        "estimated_route_km": sum(leg["estimated_route_km"] for leg in legs),
        "avg_sog_knots": _weighted(legs, "avg_sog_knots", times),
        "ais_coverage_pct": _weighted(legs, "ais_coverage_pct", times),
    }
    totals = [leg["estimated_voyage_ttw_t_co2"] for leg in legs]
    total = sum(totals) if all(value is not None for value in totals) else None
    intensity = (
        total * 1000 / sum(distances)
        if total is not None and sum(distances)
        else _weighted(legs, "ttw_kg_co2_per_nm", distances)
    )
    # A mixed chain's singular reporting year cannot describe multiple verified vintages.
    years = {leg["mrv_reporting_year"] for leg in legs if leg["mrv_reporting_year"] is not None}
    calibrated = len(years) == 1 and all(leg["intensity_source"] == "EU_THETIS_MRV" for leg in legs)
    year = next(iter(years)) if calibrated else None
    source = "EU_THETIS_MRV" if calibrated else "AIS_PHYSICS"
    sources = ais_sources(db, legs, settings.lake_base_uri)
    sources.update(f"EU_THETIS_MRV_{reporting_year}" for reporting_year in years)
    if any(leg["origin_unlocode"] or leg["dest_unlocode"] for leg in legs):
        sources.add("UN_LOCODE")
    if any(leg["intensity_source"] == "AIS_PHYSICS" for leg in legs):
        sources.add("AIS_PHYSICS")
    timestamps = [leg["created_at"] for leg in legs if leg["created_at"] is not None]
    uri = published_uri(db, "voyages", max(timestamps, default=None))
    return voyage, source, year, intensity, total, sources, uri


@router.get("/context")
def voyage_context(
    request: Request,
    imo: IMO | None = None,
    mmsi: MMSI | None = None,
    origin: UNLocode | None = None,
    dest: UNLocode | None = None,
    date: date | None = None,
    commercial_safe_only: bool = True,
) -> dict:
    if imo is None and mmsi is None:
        raise HTTPException(422, "Provide imo or mmsi")
    store = request.app.state.store
    db = store.writer.db
    legs = _stitch(
        _voyages(db, imo, mmsi), origin, dest, date, commercial_safe_only=commercial_safe_only
    )
    matched_mmsi = legs[-1]["mmsi"] if legs else mmsi
    matched_imo = next((leg["imo"] for leg in reversed(legs) if leg["imo"]), imo)
    vessel = _vessel(store, matched_imo, matched_mmsi)
    if vessel and matched_imo is None:
        matched_imo = vessel.imo
    reference = _mrv(db, matched_imo) if vessel or legs or mmsi is None else None
    if commercial_safe_only and not legs:
        # The registry can resolve an IMO for MRV lookup but has mixed-source vessel details.
        vessel = None
    sources, uri, voyage, emissions, profile = set(), None, None, None, None
    status = "NOT_FOUND"
    if legs or vessel or reference:
        vessel_class = vessel.glec_vessel_class if vessel else None
        if vessel_class not in get_args(GLECVesselClass):
            vessel_class = infer_glec_vessel_class(
                vessel.ais_ship_type if vessel else None,
                vessel.length_m if vessel else None,
                vessel.beam_m if vessel else None,
                mrv_ship_type=reference["mrv_ship_type"] if reference else None,
            )
        profile = {
            "imo": matched_imo,
            "mmsi": vessel.mmsi if vessel else matched_mmsi,
            "name": vessel.name if vessel else None,
            "flag_iso2": vessel.flag_iso2 if vessel else None,
            "glec_vessel_class": vessel_class,
            "length_m": vessel.length_m if vessel else None,
            "beam_m": vessel.beam_m if vessel else None,
            "fuel_type_assumed": "VLSFO",
        }
        total = None
        if legs:
            status = "EXACT"
            tier = "MODELLED"
            voyage, source, year, intensity, total, sources, uri = _exact(
                db, legs, request.app.state.settings,
            )
            reference = _mrv(db, matched_imo, year) if year is not None else None
        else:
            status = "VESSEL_ONLY"
            tier = "VESSEL_REFERENCE"
            if vessel:
                sources.add("VESSEL_REGISTRY")
                sources.update(
                    "AIS_" + tag.upper()
                    for tag in (vessel.data_sources or "").split(",")
                    if tag in AIS_SOURCE_REGISTRY
                )
            if reference:
                sources.add(f"EU_THETIS_MRV_{reference['reporting_year']}")
                uri = published_uri(db, "thetis_mrv", reference["ingested_at"])
            intensity = reference["ttw_kg_co2_per_nm"] if reference else None
            if intensity is not None and intensity > 0:
                source, year = "EU_THETIS_MRV", reference["reporting_year"]
            else:
                source, year = "AIS_PHYSICS", None
                sources.add(source)
                if vessel:
                    speed = factors_for(vessel).service_knots
                    intensity = estimate_ttw(vessel, speed, "UNDERWAY").kg_per_nm
                else:
                    intensity = None
        emissions = {
            "boundary": "TTW",
            "data_tier": tier,
            "intensity_source": source,
            "mrv_reporting_year": year,
            "ttw_kg_co2_per_nm": intensity,
            "ttw_g_co2_per_transport_work": (
                reference["ttw_g_co2_per_transport_work"] if reference else None
            ),
            "transport_work_unit": reference["transport_work_unit"] if reference else None,
            "estimated_voyage_ttw_tonnes_co2": total,
        }
    return {
        "contract_version": "1.1",
        "match_status": status,
        "vessel": profile,
        "voyage_tce": voyage,
        "emissions_ttw": emissions,
        "provenance": {
            "sources": sorted(sources),
            "commercial_safe": bool(legs) and all(leg["commercial_safe"] for leg in legs),
            "parquet_uri": uri,
            "generated_at": utc_string(datetime.now(UTC)),
        },
    }
