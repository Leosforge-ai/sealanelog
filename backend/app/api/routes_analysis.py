"""Read-only API of the analysis pages, from the aggregates of ``app/db/analytics.py``.

Every response names its window, variant, the time the aggregates were built, the method
version, the sources with their required credits, and what is modelled or inferred. Responses
are the same for every visitor and change only when the aggregates are rebuilt (every 6 h), so
they carry an ETag and may be cached at the edge for an hour.
"""

import hashlib
import json
from asyncio import to_thread
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.db.analytics import HEAT_CELL_DEG, MIN_SHIPS, MODELLED_IN_PORT, WAITING_BEFORE
from app.db.connection import read_rows
from app.engines import emissions

router = APIRouter(prefix="/api/analysis")
CACHE_CONTROL = "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400"
Variant = Literal["cleared", "all"]

# Credits as required by each source (docs/DATA_SOURCES.md, frontend/src/pages/About.tsx).
SOURCES = {
    "digitraffic": ("Fintraffic / Digitraffic", "CC BY 4.0", True,
                    "Source: Fintraffic / digitraffic.fi."),
    "barentswatch": ("BarentsWatch / Norwegian Coastal Administration", "NLOD", True,
                     "Data delivered by BarentsWatch, data owner the Norwegian Coastal "
                     "Administration."),
    "barentswatch_historic": ("Kystverket / BarentsWatch Historic AIS", "NLOD 2.0", True,
                              "Contains data from the Norwegian Coastal Administration "
                              "(Kystverket), delivered by BarentsWatch. The data was processed "
                              "to derive port calls."),
    "dma_ais": ("Danish Maritime Authority AIS data", "Danish public data conditions", True,
                "Contains data from the Danish Maritime Authority that is used in accordance "
                "with the conditions for the use of Danish public data."),
    "hk_mardep": ("Hong Kong Marine Department vessel arrivals and departures",
                  "DATA.GOV.HK Terms and Conditions of Use", True,
                  "Source: Marine Department, The Government of the Hong Kong Special "
                  "Administrative Region, via DATA.GOV.HK. The Government of the HKSAR owns the "
                  "intellectual property rights in the data."),
    "openwaters_personal": ("Open Waters", "Open Waters API terms (personal, non-commercial)",
                            False,
                            "Used under the Open Waters API terms and limits. Contains "
                            "information from the Open Waters AIS volunteer database, available "
                            "under the Open Database License (ODbL) 1.0."),
    "nga_wpi": ("NGA World Port Index", "U.S. government publication", True,
                "Publication 150 of the U.S. National Geospatial-Intelligence Agency."),
    "unlocode": ("UNECE UN/LOCODE", "UNECE terms", True, "Published by UNECE."),
    "thetis_mrv": ("EMSA THETIS-MRV", "Public report of EMSA", True,
                   "Public annual report of the European Maritime Safety Agency (EMSA)."),
    "imo_ghg4": ("Fourth IMO GHG Study 2020", "IMO publication (method and factors)", True,
                 "Auxiliary engine and boiler loads, fuel consumption and CO2 factors from the "
                 "Fourth IMO GHG Study 2020 (IMO, MEPC 75/7/15)."),
}  # fmt: skip
CLEARED_SOURCES = [key for key, value in SOURCES.items() if value[2]]
ODBL_NOTICE = (
    "Figures in the all-sources view contain information from the Open Waters AIS volunteer "
    "database, available under the Open Database License (ODbL) 1.0. The aggregates derived "
    "from it are offered under ODbL 1.0 in machine-readable form through this API."
)


def _db(request: Request):
    return request.app.state.store.writer.db


def _settings(request: Request):
    return request.app.state.settings


def _variant(request: Request, variant: Variant | None) -> Variant:
    settings = _settings(request)
    if variant is None and not settings.analysis_all_sources:
        return "cleared"
    chosen = variant or settings.analysis_default_variant
    if chosen == "all" and not settings.analysis_all_sources:
        raise HTTPException(status_code=404, detail="The all-sources view is not offered")
    return chosen


def _sources(variant: str, extra: tuple[str, ...] = ()) -> list[dict]:
    keys = [*CLEARED_SOURCES] if variant == "cleared" else list(SOURCES)
    keys = [key for key in keys if key in SOURCES] + [key for key in extra if key not in keys]
    return [
        {"key": key, "name": SOURCES[key][0], "licence": SOURCES[key][1],
         "cleared_for_commercial_use": SOURCES[key][2], "credit": SOURCES[key][3]}
        for key in keys
    ]  # fmt: skip


def _run(db) -> dict | None:
    rows = read_rows(
        db, "SELECT built_at, data_through, method_version,"
            " coalesce(json_extract(summary, '$.legs_on_previous_method')::INTEGER, 0)"
            " AS legs_on_previous_method FROM analysis_runs"
            " JOIN analysis_publication USING (built_at) WHERE valid"
    ) if read_rows(db, "SELECT 1 FROM duckdb_tables() WHERE table_name = 'analysis_publication'") \
        else []  # fmt: skip
    return rows[0] if rows else None


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds") + "Z"
    return str(value)


def _window(db, window_id: str) -> dict:
    rows = read_rows(db, "SELECT * FROM analysis_windows WHERE window_id = ?", [window_id])
    if not rows:
        raise HTTPException(status_code=404, detail="Unknown window")
    return rows[0]


def _clean(value):
    if isinstance(value, float):
        return round(value, 4) if value == value else None  # NaN -> null
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


async def _respond(request: Request, response: Response, build) -> dict:
    """Build the body in a thread, answer 304 for a matching ETag, and set cache headers."""
    db = _db(request)

    def work():
        run = _run(db)
        if run is None:
            raise HTTPException(status_code=503, detail="Analysis aggregates not built yet")
        return run, build(db, run)

    run, body = await to_thread(work)
    body = _clean({
        **body,
        "built_at": _iso(run["built_at"]), "data_through": _iso(run["data_through"]),
        "method_version": run["method_version"], "min_ships_per_cell": MIN_SHIPS,
        # Legs the method run left on the version before, disclosed with every figure.
        "legs_on_previous_method": run["legs_on_previous_method"],
    })  # fmt: skip
    tag = hashlib.sha256(
        f"{run['built_at']}|{request.url.path}|{request.url.query}".encode()
    ).hexdigest()[:32]
    etag = f'"{tag}"'
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["ETag"] = etag
    if etag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": CACHE_CONTROL})
    return body


def _header(db, window_id: str, variant: str, *extra_sources: str) -> dict:
    window = _window(db, window_id)
    return {
        "window": {"id": window["window_id"], "kind": window["kind"],
                   "start": window["start_ts"], "end": window["end_ts"]},
        "variant": variant,
        "sources": _sources(variant, extra_sources),
        "licence_notice": ODBL_NOTICE if variant == "all" else None,
        "not_for_commercial_reuse": variant == "all",
    }  # fmt: skip


WindowQuery = Annotated[str, Query(pattern=r"^(7d|30d|all|\d{4}-\d{2})$")]
VariantQuery = Annotated[Variant | None, Query()]
ClassQuery = Annotated[str | None, Query(alias="class", pattern="^[a-z0-9_]{1,60}$")]


def _scope(window: str, vessel_class: str | None) -> str:
    return f"{window}:{vessel_class}" if vessel_class else window


@router.get("/meta")
async def meta(request: Request, response: Response) -> dict:
    settings = _settings(request)

    def build(db, run):
        return {
            "windows": [
                {"id": w["window_id"], "kind": w["kind"], "start": w["start_ts"],
                 "end": w["end_ts"]}
                for w in read_rows(db, "SELECT * FROM analysis_windows ORDER BY CASE window_id"
                                       " WHEN '7d' THEN 1 WHEN '30d' THEN 2 WHEN 'all' THEN 3"
                                       " ELSE 4 END, window_id DESC")
            ],
            "variants": ["cleared", "all"] if settings.analysis_all_sources else ["cleared"],
            "default_variant": settings.analysis_default_variant
            if settings.analysis_all_sources else "cleared",
            "heat_cell_deg": list(HEAT_CELL_DEG),
            "heat_windows": [r["window_id"] for r in read_rows(
                db, "SELECT DISTINCT window_id FROM agg_an_heat_windows ORDER BY window_id"
            )],
            "retention": {"raw_positions_days": settings.lake_retention_days,
                          "cleaned_positions_days": settings.silver_retention_days},
            "licence_notice": ODBL_NOTICE if settings.analysis_all_sources else None,
        }  # fmt: skip

    return await _respond(request, response, build)


@router.get("/summary")
async def summary(
    request: Request, response: Response, window: WindowQuery = "30d",
    vessel_class: ClassQuery = None, variant: VariantQuery = None,
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        rows = read_rows(db, "SELECT * EXCLUDE (window_id, variant) FROM agg_an_summary"
                             " WHERE window_id = ? AND variant = ? AND ships >= ?",
                         [_scope(window, vessel_class), variant, MIN_SHIPS])  # fmt: skip
        suppressed = {r["table_name"]: r["cells"]
                      for r in read_rows(db, "SELECT * FROM agg_an_suppressed")}  # fmt: skip
        return {**_header(db, window, variant, "thetis_mrv", "imo_ghg4"),
                "summary": rows[0] if rows else None, "suppressed_cells": suppressed}

    return await _respond(request, response, build)


PORT_NAME = """(SELECT name FROM ports WHERE port_id = {col})"""


@router.get("/lanes/{origin}/{dest}")
@router.get("/lanes")
async def lanes(
    request: Request, response: Response, window: WindowQuery = "30d",
    vessel_class: ClassQuery = None, variant: VariantQuery = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    origin: str | None = None, dest: str | None = None,
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        rows = read_rows(
            db,
            """SELECT l.*, a.name AS a_name, a.country_code AS a_country,
                      a.latitude AS a_latitude, a.longitude AS a_longitude,
                      b.name AS b_name, b.country_code AS b_country,
                      b.latitude AS b_latitude, b.longitude AS b_longitude
               FROM agg_an_lanes l
               JOIN ports a ON a.port_id = l.lane_a JOIN ports b ON b.port_id = l.lane_b
               WHERE l.window_id = ? AND l.variant = ?
                 AND (? IS NULL OR (l.lane_a = least(?, ?) AND l.lane_b = greatest(?, ?)))
               ORDER BY l.legs DESC, l.lane_a, l.lane_b LIMIT ?""",
            [_scope(window, vessel_class), variant, origin, origin, dest, origin, dest, limit],
        )
        for row in rows:
            row.pop("window_id"), row.pop("variant")
        if origin is not None and not rows:
            raise HTTPException(404, "Lane unavailable")
        if origin is not None:
            rows[0]["days"] = read_rows(
                db, "SELECT day, legs, ships FROM agg_an_lane_day WHERE window_id = ?"
                    " AND variant = ? AND lane_a = ? AND lane_b = ? ORDER BY day",
                [_scope(window, vessel_class), variant, rows[0]["lane_a"], rows[0]["lane_b"]],
            )
        return {**_header(db, window, variant, "nga_wpi", "unlocode", "thetis_mrv", "imo_ghg4"),
                "lanes": rows, "co2_modelled": True}

    return await _respond(request, response, build)


@router.get("/ports/{port_id}")
@router.get("/ports")
async def ports(
    request: Request, response: Response, window: WindowQuery = "30d",
    vessel_class: ClassQuery = None, variant: VariantQuery = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 40,
    port_id: str | None = None,
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        rows = read_rows(
            db,
            """SELECT p.*, r.name, r.country_code, r.latitude, r.longitude,
                      (SELECT link FROM port_parents pp WHERE pp.parent_port_id = p.main_port_id
                       LIMIT 1) AS terminal_link
               FROM agg_an_ports p JOIN ports r ON r.port_id = p.main_port_id
               WHERE p.window_id = ? AND p.variant = ?
                 AND (? IS NULL OR p.main_port_id = ?)
               ORDER BY p.calls DESC, p.main_port_id LIMIT ?""",
            [_scope(window, vessel_class), variant, port_id, port_id, limit],
        )
        if port_id is not None and not rows:
            raise HTTPException(404, "Port unavailable")
        if port_id is not None:
            rows[0]["days"] = read_rows(
                db, "SELECT day, calls, ships FROM agg_an_port_day WHERE window_id = ?"
                    " AND variant = ? AND main_port_id = ? ORDER BY day",
                [_scope(window, vessel_class), variant, port_id],
            )
        ids = [row["main_port_id"] for row in rows]
        classes = read_rows(
            db,
            """SELECT main_port_id, vessel_class, calls, ships FROM agg_an_port_classes
               WHERE window_id = ? AND variant = ? AND main_port_id IN (SELECT unnest(?))
               ORDER BY calls DESC""",
            [_scope(window, vessel_class), variant, ids],
        )
        terminals = read_rows(
            db,
            """SELECT t.main_port_id, t.port_id, r.name, t.calls, t.ships, pp.link
               FROM agg_an_terminals t JOIN ports r ON r.port_id = t.port_id
               LEFT JOIN port_parents pp ON pp.port_id = t.port_id
               WHERE t.window_id = ? AND t.variant = ? AND t.main_port_id IN (SELECT unnest(?))
               ORDER BY t.calls DESC""",
            [_scope(window, vessel_class), variant, ids],
        )
        for row in rows:
            row.pop("window_id"), row.pop("variant")
            row["classes"] = [
                {k: c[k] for k in ("vessel_class", "calls", "ships")}
                for c in classes if c["main_port_id"] == row["main_port_id"]
            ]
            row["terminal_list"] = [
                {k: t[k] for k in ("port_id", "name", "calls", "ships", "link")}
                for t in terminals if t["main_port_id"] == row["main_port_id"]
            ]
        return {**_header(db, window, variant, "nga_wpi", "unlocode", "imo_ghg4"),
                "ports": rows, "co2_modelled": True,
                "waiting_rule": {"max_hours_before_arrival": WAITING_BEFORE.total_seconds() / 3600,
                                 "max_distance_km": 30}}  # fmt: skip

    return await _respond(request, response, build)


@router.get("/fleet")
async def fleet(
    request: Request, response: Response, window: WindowQuery = "30d",
    vessel_class: ClassQuery = None, variant: VariantQuery = None,
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        rows = read_rows(
            db,
            """SELECT dimension, key, ships FROM agg_an_fleet
               WHERE window_id = ? AND variant = ? ORDER BY dimension, ships DESC, key""",
            [_scope(window, vessel_class), variant],
        )
        options = read_rows(
            db, "SELECT key FROM agg_an_fleet WHERE window_id = ? AND variant = ?"
                " AND dimension = 'class' AND key <> 'other' ORDER BY ships DESC, key",
            [window, variant],
        )
        grouped: dict[str, list] = {}
        for row in rows:
            grouped.setdefault(row["dimension"], []).append(
                {"key": row["key"], "ships": row["ships"]}
            )
        speed = read_rows(
            db,
            """WITH d AS (SELECT * FROM agg_an_speed_day s, analysis_windows w
                          WHERE w.window_id = ? AND s.day >= w.start_ts::DATE
                            AND s.day < w.end_ts::DATE)
               SELECT vessel_class, sog_bin, sum(hours) AS hours,
                      max(ships) AS max_daily_ships
               FROM d GROUP BY ALL ORDER BY vessel_class, sog_bin""",
            [window],
        )
        kept = {}
        for row in speed:
            if vessel_class and vessel_class != row["vessel_class"]:
                continue
            if row["max_daily_ships"] >= MIN_SHIPS:
                kept.setdefault(row["vessel_class"], []).append(row)
        speed_out = [
            {"vessel_class": key, "bins": [{"knots": r["sog_bin"], "hours": r["hours"]}
                                           for r in items]}
            for key, items in kept.items()
        ]  # fmt: skip
        return {**_header(db, window, variant),
                "available_classes": [item["key"] for item in options],
                "class": grouped.get("class", []), "length_band": grouped.get("length_band", []),
                "flag": grouped.get("flag", []), "speed_profile": speed_out,
                "speed_profile_sources": ["digitraffic", "barentswatch"],
                "flag_inferred_from_mmsi": True, "class_inferred": True}  # fmt: skip

    return await _respond(request, response, build)


@router.get("/emissions")
async def emissions_view(
    request: Request, response: Response, window: WindowQuery = "30d",
    vessel_class: ClassQuery = None, variant: VariantQuery = None,
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        scope = [_scope(window, vessel_class), variant]
        where = "WHERE window_id = ? AND variant = ?"
        by_class = read_rows(
            db, f"SELECT * EXCLUDE (window_id, variant) FROM agg_an_emissions_class {where}"
                " ORDER BY sea_t + berth_t DESC", scope)  # fmt: skip
        intensity = read_rows(
            db, f"SELECT * EXCLUDE (window_id, variant) FROM agg_an_intensity {where}"
                " ORDER BY kg_nm_p50 DESC", scope)  # fmt: skip
        transport = read_rows(
            db, f"SELECT * EXCLUDE (window_id, variant) FROM agg_an_mrv_transport_work {where}"
                " ORDER BY ships DESC", scope)  # fmt: skip
        ports = read_rows(
            db, f"""SELECT p.main_port_id, r.name, r.country_code, p.calls, p.berth_t,
                           p.berth_t_low, p.berth_t_high, p.port_other_t, p.port_other_t_low,
                           p.port_other_t_high, p.waiting_t, p.waiting_t_low, p.waiting_t_high,
                           p.stays_basis_share
                    FROM agg_an_ports p JOIN ports r ON r.port_id = p.main_port_id {where}
                    ORDER BY p.berth_t DESC NULLS LAST LIMIT 20""", scope)
        return {**_header(db, window, variant, "thetis_mrv", "imo_ghg4"),
                "by_class": by_class, "intensity": intensity, "mrv_transport_work": transport,
                "ports_in_port_co2": ports, "modelled": True,
                "bands": {"leg": emissions.LEG_BAND, "auxiliary": emissions.AUXILIARY_BAND,
                          "boiler": emissions.BOILER_BAND,
                          "tanker_boiler_at_berth": emissions.TANKER_BERTH_BOILER_BAND,
                          "fuel": emissions.FUEL_BAND, "time": emissions.TIME_BAND}}  # fmt: skip

    return await _respond(request, response, build)


@router.get("/daily")
async def daily(
    request: Request, response: Response, variant: VariantQuery = None,
    vessel_class: ClassQuery = None, window: WindowQuery = "all",
) -> dict:
    variant = _variant(request, variant)

    def build(db, run):
        period = _window(db, window)
        rows = read_rows(
            db, "SELECT day, calls, legs, ships, legs_t FROM agg_an_daily"
                " WHERE variant = ? AND vessel_class IS NOT DISTINCT FROM ?"
                " AND day >= ?::DATE AND day < ?::DATE ORDER BY day",
            [variant, vessel_class, period["start_ts"], period["end_ts"]],
        )
        return {"variant": variant, "sources": _sources(variant),
                "licence_notice": ODBL_NOTICE if variant == "all" else None, "days": rows}

    return await _respond(request, response, build)


@router.get("/coverage")
async def coverage(
    request: Request, response: Response, window: WindowQuery = "30d", variant: VariantQuery = None,
) -> dict:
    variant = _variant(request, variant)


    def build(db, run):
        window_row = _window(db, window)
        span = [window_row["start_ts"], window_row["end_ts"],
                [s["key"] for s in _sources(variant)]]
        by_source = read_rows(
            db,
            """SELECT source, count(DISTINCT day) AS days, sum(positions) AS positions
               FROM agg_an_coverage_day WHERE day >= ?::DATE AND day < ?::DATE AND source IN ?
               GROUP BY source HAVING max(ships) >= ? ORDER BY positions DESC""",
            [*span, MIN_SHIPS])
        cells = read_rows(
            db,
            """SELECT lat_i * 5 AS lat, lon_i * 5 AS lon,
                      sum(positions) AS positions, max(ships) AS max_daily_ships,
                      bool_or(source IN ('digitraffic', 'barentswatch')) AS full_track_feed
               FROM agg_an_coverage_day WHERE day >= ?::DATE AND day < ?::DATE AND source IN ?
               GROUP BY ALL HAVING max(ships) >= ? ORDER BY ALL""", [*span, MIN_SHIPS])
        first = _window(db, "all")
        return {"window": {"id": window_row["window_id"], "start": window_row["start_ts"],
                           "end": window_row["end_ts"]},
                "by_source": by_source, "cells_5deg": cells, "calls_from": first["start_ts"],
                "sources": _sources(variant), "variant": variant}  # fmt: skip

    return await _respond(request, response, build)


@router.get("/heatmap")
async def heatmap(
    request: Request, response: Response, window: Annotated[
        str, Query(pattern=r"^(7d|30d|\d{4}-\d{2})$")] = "7d",
    variant: VariantQuery = None, cell: Annotated[float, Query()] = 1.0,
) -> dict:
    variant = _variant(request, variant)
    if cell not in HEAT_CELL_DEG:
        raise HTTPException(status_code=422, detail=f"cell must be one of {list(HEAT_CELL_DEG)}")

    def build(db, run):
        info = read_rows(
            db, "SELECT * FROM agg_an_heat_windows WHERE window_id = ? AND variant = ?"
                " AND cell_deg = ?", [window, variant, cell])  # fmt: skip
        if not info:
            raise HTTPException(status_code=404, detail="No heat map for this window")
        with db.cursor() as reader:
            cells = reader.execute(
                """SELECT lat_i, lon_i, round(ship_hours, 2), positions, round(co2_kg, 1), ships
                   FROM agg_an_heat WHERE window_id = ? AND variant = ? AND cell_deg = ?
                   ORDER BY lat_i, lon_i""",
                [window, variant, cell],
            ).fetchall()
        return {
            "window": {"id": window, "start": info[0]["start_ts"], "end": info[0]["end_ts"]},
            "variant": variant, "cell_deg": cell,
            "columns": ["lat_i", "lon_i", "ship_hours", "positions", "co2_kg", "ships"],
            "cells": [list(row) for row in cells], "suppressed_cells": info[0]["suppressed"],
            "sources": _sources(variant, ("imo_ghg4",)),
            "licence_notice": ODBL_NOTICE if variant == "all" else None,
            "co2_modelled": True,
        }  # fmt: skip

    return await _respond(request, response, build)


@router.get("/methods")
async def methods(request: Request, response: Response) -> dict:
    def build(db, run):
        classes = []
        for key, factors in emissions.FACTORS.items():
            classes.append({
                "class": key, "table17_type": factors.table17_type,
                "main_engine_kw": factors.main_kw, "reference_length_m": factors.length_m,
                "service_knots": factors.service_knots, "main_sfoc_g_kwh": factors.sfoc_g_kwh,
                "modelled_in_port": key in MODELLED_IN_PORT,
                "size_bins": [{"below_length_m": None if b.upto_length_m == float("inf")
                               else b.upto_length_m, "table17_bin": b.label,
                               "boiler_kw": dict(zip(emissions.PHASE_INDEX, b.boiler_kw,
                                                     strict=True)),
                               "auxiliary_kw": dict(zip(emissions.PHASE_INDEX, b.auxiliary_kw,
                                                        strict=True))}
                              for b in factors.bins],
            })  # fmt: skip
        return {
            "method_version": emissions.METHOD_VERSION,
            "co2_per_tonne_fuel": emissions.CO2_PER_FUEL,
            "sfc_g_kwh": {"auxiliary": emissions.SFC_AUXILIARY, "boiler": emissions.SFC_BOILER},
            "low_sulphur_berth_countries": sorted(emissions.LOW_SULPHUR_BERTH_COUNTRIES),
            "mrv_min_knots": emissions.MRV_MIN_KNOTS,
            "phases": {"BERTHED": "at most 1 kn and AIS moored", "ANCHORED": "up to 3 kn",
                       "MANEUVERING": "over 3 and up to 5 kn", "UNDERWAY": "above 5 kn"},
            "bands": {"leg": emissions.LEG_BAND, "auxiliary": emissions.AUXILIARY_BAND,
                      "boiler": emissions.BOILER_BAND,
                      "tanker_boiler_at_berth": emissions.TANKER_BERTH_BOILER_BAND,
                      "fuel": emissions.FUEL_BAND, "time": emissions.TIME_BAND},
            "classes": classes,
            "references": [
                "Fourth IMO GHG Study 2020 (IMO, MEPC 75/7/15): Table 16 (p. 66), Table 17 "
                "(pp. 68-69), Table 19 (pp. 70-71), Table 21 (p. 74)",
                "IMO 2018 Guidelines on the EEDI, MEPC.308(73): CO2 factor of light fuel oil",
                "Directive (EU) 2016/802, article 7: 0.1 % sulphur fuel at berth",
            ],
            "sources": _sources("all" if _settings(request).analysis_all_sources else "cleared"),
        }  # fmt: skip

    return await _respond(request, response, build)


def payload_size(body: dict) -> int:
    """Bytes of a JSON body (for the performance test)."""
    return len(json.dumps(body, default=str))
