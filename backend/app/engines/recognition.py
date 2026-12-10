import json
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
from typing import get_args

from app.engines.mid_table import MID_TO_ISO2
from app.schemas import GLECVesselClass, VesselAnomaly, VesselPosition, VesselStatic, as_utc

CATEGORIES = {
    **dict.fromkeys(range(70, 80), "Cargo"),
    **dict.fromkeys(range(80, 90), "Tanker"),
    **dict.fromkeys(range(60, 70), "Passenger"),
    30: "Fishing",
    **dict.fromkeys((31, 32, 52), "Tug"),
    **dict.fromkeys((36, 37), "Pleasure"),
    **dict.fromkeys(range(40, 50), "HighSpeed"),
    35: "Military",
}

# EU MRV reporting labels, with spelling variants normalized below.
# https://eur-lex.europa.eu/eli/reg_impl/2023/2449/oj/eng
MRV_CLASSES: dict[str, GLECVesselClass] = {
    "bulk carrier": "bulk_carrier",
    "oil tanker": "oil_tanker",
    "chemical tanker": "chemical_tanker",
    "lng carrier": "lng_carrier",
    "ro ro ship": "roro",
    "roro ship": "roro",
    "vehicle carrier": "roro",
    "container ro ro cargo ship": "roro",
    "general cargo ship": "general_cargo",
    "refrigerated cargo carrier": "general_cargo",
    "passenger ship": "passenger_ferry",
    "ro pax ship": "passenger_ferry",
    "ropax ship": "passenger_ferry",
    "gas carrier": "other",
    "combination carrier": "other",
    "other ship types": "other",
}


def flag_iso2(mmsi: int) -> str | None:
    if 100_000_000 <= mmsi <= 999_999_999:
        return MID_TO_ISO2.get(mmsi // 1_000_000)
    return None


def ais_category(ship_type: int | None) -> str:
    return CATEGORIES.get(ship_type, "Other")


def infer_glec_vessel_class(
    ship_type: int | None,
    length_m: float | None = None,
    beam_m: float | None = None,
    *,
    mrv_ship_type: str | None = None,
) -> GLECVesselClass:
    """Infer a contract class, preferring verified EU MRV ship type."""
    mrv = " ".join(
        (mrv_ship_type or "").casefold().replace("-", " ").replace("/", " ").split()
    )
    if mrv in get_args(GLECVesselClass):
        return mrv
    if mrv in MRV_CLASSES:
        return MRV_CLASSES[mrv]

    length = max(length_m or 0, 0)
    beam = max(beam_m or 0, 0)
    category = ais_category(ship_type)
    # shortcut: hull proportions approximate capacity until registry TEU data is available.
    if mrv in {"container ship", "containership"} or (
        category == "Cargo" and length >= 140 and beam > 0 and length / beam >= 7
    ):
        if length >= 300:
            return "container_gt_8000_teu"
        if length >= 180:
            return "container_2000_8000_teu"
        return "container_lt_2000_teu" if length > 0 else "other"
    if category == "Cargo":
        return "bulk_carrier" if length >= 180 and beam >= 25 else "general_cargo"
    if category == "Tanker":
        return "oil_tanker"
    if category == "Passenger":
        return "passenger_ferry"
    return "other"


def distance_km(previous: VesselPosition, current: VesselPosition) -> float:
    previous_latitude = radians(previous.latitude)
    current_latitude = radians(current.latitude)
    delta_latitude = current_latitude - previous_latitude
    delta_longitude = radians(current.longitude - previous.longitude)
    haversine = (
        sin(delta_latitude / 2) ** 2
        + cos(previous_latitude) * cos(current_latitude) * sin(delta_longitude / 2) ** 2
    )
    return 2 * 6371.0088 * asin(sqrt(min(1.0, haversine)))


def detect_position_anomalies(
    previous: VesselPosition | None,
    current: VesselPosition,
    *,
    ship_type: int | None = None,
    previous_nearest_port_km: float | None = None,
) -> list[VesselAnomaly]:
    if previous and (previous.mmsi != current.mmsi or previous.ts >= current.ts):
        return []

    events = []

    def emit(event_type, severity, **details):
        events.append(
            VesselAnomaly(
                event_id=f"{current.mmsi}:{event_type}:{current.ts.isoformat()}",
                mmsi=current.mmsi,
                event_type=event_type,
                severity=severity,
                detected_ts=current.ts,
                latitude=current.latitude,
                longitude=current.longitude,
                details_json=json.dumps(details),
            )
        )

    elapsed_seconds = distance = 0.0
    implied_knots = None
    if previous:
        elapsed_seconds = (current.ts - previous.ts).total_seconds()
        distance = distance_km(previous, current)
        implied_knots = distance / 1.852 * 3600 / elapsed_seconds

    speed_exempt = ship_type == 51 or ais_category(ship_type) == "HighSpeed"
    if (current.sog_knots or 0) > 60 or (
        implied_knots is not None and implied_knots > 50 and not speed_exempt
    ):
        emit(
            "IMPOSSIBLE_SPEED", "HIGH",
            sog_knots=current.sog_knots, implied_knots=implied_knots,
        )
    if previous:
        if distance > 50 and elapsed_seconds < 600:
            emit("SPOOF_JUMP", "HIGH", distance_km=distance, elapsed_seconds=elapsed_seconds)
        if (
            elapsed_seconds > 6 * 3600
            and (previous.sog_knots or 0) > 3
            and previous_nearest_port_km is not None
            and previous_nearest_port_km > 20
        ):
            emit(
                "AIS_DARK_GAP", "MEDIUM",
                gap_hours=elapsed_seconds / 3600,
                previous_nearest_port_km=previous_nearest_port_km,
            )
    return events


def _valid_imo(imo: int | None) -> bool:
    if imo is None or not 1_000_000 <= imo <= 9_999_999:
        return False
    digits = [int(digit) for digit in str(imo)]
    checksum = sum(digit * weight for digit, weight in zip(digits[:6], range(7, 1, -1))) % 10
    return checksum == digits[-1]


def detect_identity_mismatch(
    previous: VesselStatic,
    current: VesselStatic,
    *,
    detected_ts: datetime,
) -> VesselAnomaly | None:
    if (
        previous.mmsi != current.mmsi
        or previous.imo == current.imo
        or not (_valid_imo(previous.imo) and _valid_imo(current.imo))
    ):
        return None
    detected_ts = as_utc(detected_ts)
    return VesselAnomaly(
        event_id=f"{current.mmsi}:IDENTITY_MISMATCH:{detected_ts.isoformat()}",
        mmsi=current.mmsi,
        event_type="IDENTITY_MISMATCH",
        severity="HIGH",
        detected_ts=detected_ts,
        details_json=json.dumps({"previous_imo": previous.imo, "current_imo": current.imo}),
    )
