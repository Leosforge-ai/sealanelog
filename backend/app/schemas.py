from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcTimestamp = Annotated[datetime, AfterValidator(as_utc)]
MMSI = Annotated[int, Field(ge=100_000_000, le=999_999_999)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
UNLocode = Annotated[str, Field(pattern=r"^[A-Z]{2}[A-Z2-9]{3}$")]
GLECVesselClass = Literal[
    "container_lt_2000_teu",
    "container_2000_8000_teu",
    "container_gt_8000_teu",
    "bulk_carrier",
    "oil_tanker",
    "chemical_tanker",
    "lng_carrier",
    "roro",
    "general_cargo",
    "passenger_ferry",
    "other",
]
IntensitySource = Literal["EU_THETIS_MRV", "AIS_PHYSICS"]
DataTier = Literal["MODELLED", "VESSEL_REFERENCE", "NOT_FOUND"]


class MaritimeModel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class VesselPosition(MaritimeModel):
    mmsi: MMSI
    ts: UtcTimestamp
    latitude: Latitude
    longitude: Longitude
    sog_knots: float | None = Field(default=None, ge=0)
    cog_deg: float | None = Field(default=None, ge=0, lt=360)
    heading_deg: float | None = Field(default=None, ge=0, le=359)
    nav_status: int | None = Field(default=None, ge=0, le=15)
    destination: str | None = None
    source: str


class AISPosition(VesselPosition):
    eta_raw: str | None = None


class VesselLatestState(VesselPosition):
    current_port_id: str | None = None
    port_state: Literal["UNDERWAY", "APPROACHING", "BERTHED"] = "UNDERWAY"
    live_ttw_kg_co2_hr: float | None = None
    live_ttw_kg_co2_nm: float | None = None
    emissions_basis: Literal["MRV_CALIBRATED", "AIS_PHYSICS"] | None = None


class VesselStatic(MaritimeModel):
    mmsi: MMSI
    imo: int | None = Field(default=None, ge=1_000_000, le=9_999_999)
    name: str | None = None
    callsign: str | None = None
    flag_iso2: str | None = None
    ais_ship_type: int | None = Field(default=None, ge=0, le=99)
    vessel_category: str | None = None
    glec_vessel_class: GLECVesselClass | None = None
    length_m: float | None = None
    beam_m: float | None = None
    draught_m: float | None = None
    gross_tonnage: int | None = None
    owner_name: str | None = None
    sanctioned: bool = False
    sanction_datasets: str | None = None
    data_sources: str | None = None
    first_seen_at: UtcTimestamp | None = None
    last_updated_at: UtcTimestamp | None = None


class Port(MaritimeModel):
    port_id: str
    unlocode: UNLocode | None = None
    wpi_number: int | None = None
    name: str
    country_code: str
    latitude: Latitude
    longitude: Longitude
    harbor_size: str | None = None
    harbor_type: str | None = None
    max_vessel_draft_m: float | None = None
    geofence_radius_m: float = 5000
    source: str
    updated_at: UtcTimestamp | None = None


class PortCall(MaritimeModel):
    call_id: str
    mmsi: MMSI
    imo: int | None = None
    port_id: str
    arrival_ts: UtcTimestamp
    departure_ts: UtcTimestamp | None = None
    dwell_hours: float | None = None
    detection_source: Literal["LOCAL_GEOFENCE", "DIGITRAFFIC", "HK_MARDEP", "TW_MPB"]
    confidence: float = Field(default=1, ge=0, le=1)


class VesselAnomaly(MaritimeModel):
    event_id: str
    mmsi: MMSI
    event_type: Literal[
        "AIS_DARK_GAP", "IMPOSSIBLE_SPEED", "SPOOF_JUMP", "SANCTIONED_MATCH", "IDENTITY_MISMATCH"
    ]
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    detected_ts: UtcTimestamp
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    details_json: str | None = None


class VesselEmissionsMRV(MaritimeModel):
    imo: int
    reporting_year: int
    mrv_ship_type: str | None = None
    technical_efficiency_raw: str | None = None
    total_fuel_tonnes: float | None = None
    total_co2_tonnes: float | None = None
    total_ch4_tonnes: float | None = None
    total_n2o_tonnes: float | None = None
    total_co2eq_tonnes: float | None = None
    ets_scope_co2eq_tonnes: float | None = None
    ttw_kg_co2_per_nm: float | None = None
    ttw_g_co2_per_transport_work: float | None = None
    transport_work_unit: Literal["g_co2_per_m_tonnes_nm", "g_co2_per_teu_nm", "other"] | None = None
    time_spent_at_sea_hours: float | None = None
    source_file: str | None = None
    ingested_at: UtcTimestamp | None = None


class Voyage(MaritimeModel):
    voyage_id: str
    mmsi: MMSI
    imo: int | None = None
    origin_port_id: str
    origin_unlocode: UNLocode | None = None
    dest_port_id: str
    dest_unlocode: UNLocode | None = None
    departure_ts: UtcTimestamp
    arrival_ts: UtcTimestamp
    actual_sailed_km: float = Field(ge=0)
    actual_sailed_nm: float = Field(ge=0)
    avg_sog_knots: float | None = None
    ais_position_count: int | None = None
    ais_coverage_pct: float | None = Field(default=None, ge=0, le=1)
    estimated_voyage_ttw_t_co2: float | None = None
    ttw_kg_co2_per_nm: float | None = None
    intensity_source: IntensitySource
    mrv_reporting_year: int | None = None
    boundary: Literal["TTW"] = "TTW"
    commercial_safe: bool = False
    created_at: UtcTimestamp | None = None


class LakeWatermark(MaritimeModel):
    dataset: str
    last_flushed_ts: UtcTimestamp
    last_flush_uri: str
    row_count: int = 0
    updated_at: UtcTimestamp | None = None
