from dataclasses import dataclass
from math import isfinite
from typing import Literal

from app.schemas import VesselEmissionsMRV, VesselStatic

CF_VLSFO = 3.114
Mode = Literal["UNDERWAY", "MANEUVERING", "BERTHED"]
MODE_INDEX = {"UNDERWAY": 0, "MANEUVERING": 1, "BERTHED": 2}


@dataclass(frozen=True)
class Factors:
    main_kw: float
    length_m: float
    service_knots: float
    sfoc_g_kwh: float
    auxiliary_kw: tuple[int, int, int]
    boiler_kw: tuple[int, int, int]


# Representative IMO Fourth GHG Study Table 17 loads (sea, manoeuvring, berth)
# and EPA port inventory speed/load methodology.
# shortcut: design inputs and small craft loads are proxies until engine specs are available.
FACTORS = {
    "container_lt_2000_teu": Factors(12_000, 155, 18, 195, (900, 1750, 820), (0, 310, 340)),
    "container_2000_8000_teu": Factors(32_000, 240, 22, 190, (1400, 2500, 1100), (0, 430, 480)),
    "container_gt_8000_teu": Factors(55_000, 335, 23, 190, (1800, 2900, 1150), (0, 540, 620)),
    "bulk_carrier": Factors(9_000, 200, 14, 195, (410, 1100, 240), (0, 240, 260)),
    "oil_tanker": Factors(12_000, 245, 15, 195, (690, 910, 800), (280, 400, 4000)),
    "chemical_tanker": Factors(7_500, 165, 15, 195, (660, 900, 790), (0, 270, 1350)),
    "lng_carrier": Factors(25_000, 275, 19, 195, (2650, 2300, 2500), (150, 300, 1500)),
    "roro": Factors(16_000, 180, 19, 200, (950, 2700, 1200), (0, 260, 390)),
    "general_cargo": Factors(5_000, 125, 14, 200, (180, 490, 240), (0, 100, 110)),
    "passenger_ferry": Factors(18_000, 170, 20, 200, (1100, 1100, 1100), (0, 260, 390)),
    "Fishing": Factors(900, 35, 10, 210, (200, 200, 200), (0, 0, 0)),
    "Tug": Factors(2400, 35, 12, 210, (80, 210, 100), (0, 0, 0)),
    "Pleasure": Factors(350, 20, 12, 210, (15, 20, 10), (0, 0, 0)),
    "HighSpeed": Factors(6000, 50, 30, 200, (150, 180, 100), (0, 0, 0)),
    "other": Factors(2_000, 70, 13, 205, (100, 150, 75), (0, 0, 0)),
}
CATEGORY_CLASS = {"Cargo": "general_cargo", "Tanker": "oil_tanker", "Passenger": "passenger_ferry"}


def factors_for(vessel: VesselStatic) -> Factors:
    if vessel.glec_vessel_class and vessel.glec_vessel_class != "other":
        return FACTORS[vessel.glec_vessel_class]
    category = vessel.vessel_category
    return FACTORS.get(CATEGORY_CLASS.get(category, category), FACTORS["other"])


def has_mrv_intensity(record: VesselEmissionsMRV) -> bool:
    value = record.ttw_kg_co2_per_nm
    return value is not None and isfinite(value) and value > 0


@dataclass(frozen=True)
class Estimate:
    kg_per_hour: float
    kg_per_nm: float | None
    basis: Literal["AIS_PHYSICS", "MRV_CALIBRATED"]

    def snapshot_fields(self) -> dict:
        return {
            "live_ttw_kg_co2_hr": self.kg_per_hour,
            "live_ttw_kg_co2_nm": self.kg_per_nm,
            "emissions_basis": self.basis,
        }


def estimate_ttw(
    vessel: VesselStatic,
    speed_knots: float,
    mode: Mode,
    mrv: VesselEmissionsMRV | None = None,
) -> Estimate:
    factors = factors_for(vessel)
    speed_ratio = speed_knots / factors.service_knots
    if mode == "UNDERWAY" and speed_knots > 1 and mrv and has_mrv_intensity(mrv):
        intensity = mrv.ttw_kg_co2_per_nm * speed_ratio**2
        return Estimate(intensity * speed_knots, intensity, "MRV_CALIBRATED")

    scale = vessel.length_m / factors.length_m if vessel.length_m and vessel.length_m > 0 else 1
    load = max(0.02, min(speed_ratio**3, 1)) if speed_knots > 1 and mode != "BERTHED" else 0
    index = MODE_INDEX[mode]
    power = factors.main_kw * scale * load + factors.auxiliary_kw[index] + factors.boiler_kw[index]
    kg_per_hour = power * factors.sfoc_g_kwh / 1000 * CF_VLSFO
    intensity = kg_per_hour / speed_knots if speed_knots >= 1 else None
    return Estimate(kg_per_hour, intensity, "AIS_PHYSICS")
