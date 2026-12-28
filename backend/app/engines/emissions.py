"""Tank-to-wheel CO2 of a ship from its AIS activity.

Method version 5 uses repaired sea distances with the version 2 rates; version 3 joined a gap
to the nearest graph node even behind the ship, version 4 joins it where the fix sees the route,
version 5 checks every edge of the route against land outside allowed passage areas.
Rates and phases follow from the Fourth IMO GHG Study 2020 (IMO, MEPC 75/7/15):

- **Phase** from speed over ground, after Table 16 (p. 66): at most 1 kn is at berth when AIS
  says moored, otherwise anchored; over 1 and up to 3 kn is anchored; over 3 and up to 5 kn is
  manoeuvring; above 5 kn is at sea. Table 16 also uses the distance to the port and the
  coast, which a leg does not have; moored or not decides berth or anchor instead.
- **Main engine**: the class's design power, scaled by length, times (speed / service speed)^3,
  between 2 % and 100 %, and off at 1 kn or less. Design power, service speed and main-engine
  SFOC are representative values per class, not engine data (unchanged from version 1).
- **Auxiliary engines and boilers**: power by ship type, size bin and phase from Table 17
  (pp. 68-69). The size bin is chosen from the AIS length (the study bins by deadweight, TEU,
  cubic metres or gross tonnage, which AIS does not carry); an unknown length takes the bin of
  the class's reference length.
- **Fuel per kWh** (Table 19, pp. 70-71, ships built 2001 or later): auxiliary engines 195 g/kWh
  on residual fuel and 185 on distillate; boilers 340 and 320.
- **CO2 per tonne of fuel**: 3.151 for VLSFO (the light fuel oil factor of the IMO 2018 EEDI
  guidelines, MEPC.308(73)), 3.206 for marine gas oil (Table 21, p. 74). Every ship is assumed
  to burn VLSFO; at berth in EU/EEA, UK and Norwegian ports, where fuel at berth must hold at
  most 0.1 % sulphur, marine gas oil.
- **EU MRV calibration**: above 3 kn, a ship with a 2025 THETIS-MRV report uses its reported
  CO2 per nautical mile scaled by (speed / service speed)^2.

Version 1 (until the analysis release) used CO2 factor 3.114 for every fuel, the main-engine
SFOC for auxiliaries and boilers, representative auxiliary loads without an anchored phase, and
counted every slow segment as manoeuvring. ``estimate_ttw_v1`` keeps it, so stored legs can be
rescaled from version 1 to version 2 on the same positions.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Literal

from app.schemas import VesselEmissionsMRV, VesselStatic

METHOD_VERSION = 5
Mode = Literal["UNDERWAY", "MANEUVERING", "ANCHORED", "BERTHED"]
Fuel = Literal["VLSFO", "MGO"]
# Table 17 column order: at berth, anchored, manoeuvring, at sea.
PHASE_INDEX = {"BERTHED": 0, "ANCHORED": 1, "MANEUVERING": 2, "UNDERWAY": 3}
CO2_PER_FUEL = {"VLSFO": 3.151, "MGO": 3.206}
SFC_AUXILIARY = {"VLSFO": 195.0, "MGO": 185.0}
SFC_BOILER = {"VLSFO": 340.0, "MGO": 320.0}
# EU Sulphur Directive (EU) 2016/802 art. 7 (0.1 % at berth), applied in the EEA; the UK kept it.
LOW_SULPHUR_BERTH_COUNTRIES = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK "
    "NO IS LI GB".split()
)
MRV_MIN_KNOTS = 3.0


@dataclass(frozen=True)
class SizeBin:
    upto_length_m: float  # bin applies below this AIS length
    label: str  # the Table 17 size bin
    boiler_kw: tuple[int, int, int, int]  # at berth, anchored, manoeuvring, at sea
    auxiliary_kw: tuple[int, int, int, int]


@dataclass(frozen=True)
class Factors:
    main_kw: float
    length_m: float
    service_knots: float
    sfoc_g_kwh: float
    table17_type: str
    bins: tuple[SizeBin, ...]

    def size_bin(self, length_m: float | None) -> tuple[SizeBin, bool]:
        """The size bin for an AIS length, and whether the length was known."""
        known = bool(length_m and length_m > 0)
        length = length_m if known else self.length_m
        return next((b for b in self.bins if length < b.upto_length_m), self.bins[-1]), known


INF = float("inf")


def _bins(*rows: tuple) -> tuple[SizeBin, ...]:
    return tuple(SizeBin(*row) for row in rows)


# Main engine inputs as in version 1; size bins and kW from Table 17 (boiler, then auxiliary).
FACTORS = {
    "container_lt_2000_teu": Factors(12_000, 155, 18, 195, "Container", _bins(
        (100, "0-999 TEU", (250, 250, 240, 0), (370, 450, 790, 410)),
        (INF, "1,000-1,999 TEU", (340, 340, 310, 0), (820, 910, 1750, 900)),
    )),
    "container_2000_8000_teu": Factors(32_000, 240, 22, 190, "Container", _bins(
        (220, "2,000-2,999 TEU", (460, 450, 430, 0), (610, 910, 1900, 920)),
        (280, "3,000-4,999 TEU", (480, 480, 430, 0), (1100, 1350, 2500, 1400)),
        (INF, "5,000-7,999 TEU", (590, 580, 550, 0), (1100, 1400, 2800, 1450)),
    )),
    "container_gt_8000_teu": Factors(55_000, 335, 23, 190, "Container", _bins(
        (330, "8,000-11,999 TEU", (620, 620, 540, 0), (1150, 1600, 2900, 1800)),
        (366, "12,000-14,499 TEU", (630, 630, 630, 0), (1300, 1800, 3250, 2050)),
        (399, "14,500-19,999 TEU", (630, 630, 630, 0), (1400, 1950, 3600, 2300)),
        (INF, "20,000+ TEU", (700, 700, 700, 0), (1400, 1950, 3600, 2300)),
    )),
    "bulk_carrier": Factors(9_000, 200, 14, 195, "Bulk carrier", _bins(
        (120, "0-9,999 dwt", (70, 70, 60, 0), (110, 180, 500, 190)),
        (170, "10,000-34,999 dwt", (70, 70, 60, 0), (110, 180, 500, 190)),
        (200, "35,000-59,999 dwt", (130, 130, 120, 0), (150, 250, 680, 260)),
        (240, "60,000-99,999 dwt", (260, 260, 240, 0), (240, 400, 1100, 410)),
        (300, "100,000-199,999 dwt", (260, 260, 240, 0), (240, 400, 1100, 410)),
        (INF, "200,000+ dwt", (260, 260, 240, 0), (240, 400, 1100, 410)),
    )),
    "oil_tanker": Factors(12_000, 245, 15, 195, "Oil tanker", _bins(
        (100, "0-4,999 dwt", (500, 100, 100, 0), (250, 250, 375, 250)),
        (130, "5,000-9,999 dwt", (750, 150, 150, 0), (375, 375, 560, 375)),
        (150, "10,000-19,999 dwt", (1250, 250, 250, 0), (690, 500, 580, 490)),
        (200, "20,000-59,999 dwt", (2700, 270, 270, 270), (720, 520, 600, 510)),
        (230, "60,000-79,999 dwt", (3250, 360, 360, 280), (620, 490, 770, 560)),
        (260, "80,000-119,999 dwt", (4000, 400, 400, 280), (800, 640, 910, 690)),
        (300, "120,000-199,999 dwt", (6500, 500, 500, 300), (2500, 770, 1300, 860)),
        (INF, "200,000+ dwt", (7000, 600, 600, 300), (2500, 770, 1300, 860)),
    )),
    "chemical_tanker": Factors(7_500, 165, 15, 195, "Chemical tanker", _bins(
        (90, "0-4,999 dwt", (670, 160, 130, 0), (110, 170, 190, 200)),
        (120, "5,000-9,999 dwt", (670, 160, 130, 0), (330, 490, 560, 580)),
        (150, "10,000-19,999 dwt", (1000, 240, 200, 0), (330, 490, 560, 580)),
        (175, "20,000-39,999 dwt", (1350, 320, 270, 0), (790, 550, 900, 660)),
        (INF, "40,000+ dwt", (1350, 320, 270, 0), (790, 550, 900, 660)),
    )),
    "lng_carrier": Factors(25_000, 275, 19, 195, "Liquefied gas tanker", _bins(
        (200, "0-49,999 cbm", (1000, 200, 200, 100), (240, 240, 360, 240)),
        (260, "50,000-99,999 cbm", (1000, 200, 200, 100), (1700, 1700, 2600, 1700)),
        (310, "100,000-199,999 cbm", (1500, 300, 300, 150), (2500, 2000, 2300, 2650)),
        (INF, "200,000+ cbm", (3000, 600, 600, 300), (6750, 7200, 7200, 6750)),
    )),
    "roro": Factors(16_000, 180, 19, 200, "Ro-Ro", _bins(
        (120, "0-4,999 dwt", (260, 250, 170, 0), (750, 430, 1300, 430)),
        (150, "5,000-9,999 dwt", (260, 250, 170, 0), (1100, 680, 2100, 680)),
        (180, "10,000-14,999 dwt", (390, 380, 260, 0), (1200, 950, 2700, 950)),
        (INF, "15,000+ dwt", (390, 380, 260, 0), (1200, 950, 2700, 950)),
    )),
    "general_cargo": Factors(5_000, 125, 14, 200, "General cargo", _bins(
        (90, "0-4,999 dwt", (0, 0, 0, 0), (90, 50, 180, 60)),
        (120, "5,000-9,999 dwt", (110, 110, 100, 0), (240, 130, 490, 180)),
        (150, "10,000-19,999 dwt", (150, 150, 130, 0), (720, 370, 1450, 520)),
        (INF, "20,000+ dwt", (150, 150, 130, 0), (720, 370, 1450, 520)),
    )),
    "passenger_ferry": Factors(18_000, 170, 20, 200, "Ferry-RoPax", _bins(
        (60, "0-1,999 GT", (260, 250, 170, 0), (105, 105, 105, 105)),
        (100, "2,000-4,999 GT", (260, 250, 170, 0), (330, 330, 330, 330)),
        (130, "5,000-9,999 GT", (260, 250, 170, 0), (670, 670, 670, 670)),
        (170, "10,000-19,999 GT", (390, 380, 260, 0), (1100, 1100, 1100, 1100)),
        (INF, "20,000+ GT", (390, 380, 260, 0), (1950, 1950, 1950, 1950)),
    )),
    "Fishing": Factors(900, 35, 10, 210, "Miscellaneous - fishing", _bins(
        (INF, "all", (0, 0, 0, 0), (200, 200, 200, 200)),
    )),
    "Tug": Factors(2400, 35, 12, 210, "Service - tug", _bins(
        (INF, "all", (0, 0, 0, 0), (100, 80, 210, 80)),
    )),
    "Pleasure": Factors(350, 20, 12, 210, "Yacht", _bins(
        (INF, "all", (0, 0, 0, 0), (130, 130, 130, 130)),
    )),
    "HighSpeed": Factors(6000, 50, 30, 200, "Ferry-pax only", _bins(
        (40, "0-1,999 GT", (0, 0, 0, 0), (190, 190, 190, 190)),
        (INF, "2,000+ GT", (0, 0, 0, 0), (520, 520, 520, 520)),
    )),
    "other": Factors(2_000, 70, 13, 205, "Miscellaneous - other", _bins(
        (INF, "all", (110, 110, 90, 0), (150, 150, 430, 410)),
    )),
}
CATEGORY_CLASS = {"Cargo": "general_cargo", "Tanker": "oil_tanker", "Passenger": "passenger_ferry"}
TANKER_CLASSES = frozenset({"oil_tanker", "chemical_tanker", "lng_carrier"})


def class_key(vessel: VesselStatic) -> str:
    if vessel.glec_vessel_class and vessel.glec_vessel_class != "other":
        return vessel.glec_vessel_class
    category = vessel.vessel_category
    key = CATEGORY_CLASS.get(category, category)
    return key if key in FACTORS else "other"


def factors_for(vessel: VesselStatic) -> Factors:
    return FACTORS[class_key(vessel)]


def has_mrv_intensity(record: VesselEmissionsMRV) -> bool:
    value = record.ttw_kg_co2_per_nm
    return value is not None and isfinite(value) and value > 0


def phase_for(speed_knots: float, nav_status: int | None) -> Mode:
    """Table 16 phase from speed alone; AIS 'moored' (5) tells berth from anchor at 1 kn or less."""
    if speed_knots <= 1:
        return "BERTHED" if nav_status == 5 else "ANCHORED"
    if speed_knots <= 3:
        return "ANCHORED"
    if speed_knots <= 5:
        return "MANEUVERING"
    return "UNDERWAY"


def berth_fuel(country_code: str | None) -> Fuel:
    return "MGO" if country_code in LOW_SULPHUR_BERTH_COUNTRIES else "VLSFO"


@dataclass(frozen=True)
class Estimate:
    kg_per_hour: float
    kg_per_nm: float | None
    basis: Literal["AIS_PHYSICS", "MRV_CALIBRATED"]
    main_kg_per_hour: float = 0.0
    auxiliary_kg_per_hour: float = 0.0
    boiler_kg_per_hour: float = 0.0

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
    fuel: Fuel = "VLSFO",
) -> Estimate:
    factors = factors_for(vessel)
    speed_ratio = speed_knots / factors.service_knots
    if speed_knots > MRV_MIN_KNOTS and mode in ("UNDERWAY", "MANEUVERING") and mrv \
            and has_mrv_intensity(mrv):
        # Limit extrapolation on bad AIS speeds and jumps with missing SOG.
        intensity = mrv.ttw_kg_co2_per_nm * min(speed_ratio, 1.5)**2
        return Estimate(intensity * speed_knots, intensity, "MRV_CALIBRATED")

    size, _ = factors.size_bin(vessel.length_m)
    scale = vessel.length_m / factors.length_m if vessel.length_m and vessel.length_m > 0 else 1
    load = max(0.02, min(speed_ratio**3, 1)) if speed_knots > 1 else 0
    index = PHASE_INDEX[mode]
    cf = CO2_PER_FUEL[fuel]
    main = factors.main_kw * scale * load * factors.sfoc_g_kwh / 1000 * cf
    auxiliary = size.auxiliary_kw[index] * SFC_AUXILIARY[fuel] / 1000 * cf
    boiler = size.boiler_kw[index] * SFC_BOILER[fuel] / 1000 * cf
    kg_per_hour = main + auxiliary + boiler
    intensity = kg_per_hour / speed_knots if speed_knots >= 1 else None
    return Estimate(kg_per_hour, intensity, "AIS_PHYSICS", main, auxiliary, boiler)


# --- uncertainty ---------------------------------------------------------------------------------
# Low and high multipliers on a central estimate. Judgement, informed by the spread between the
# IMO study, the EMEP/EEA guidebook and the US EPA port inventory guidance; see the methods text.
AUXILIARY_BAND = (0.5, 1.5)
BOILER_BAND = (0.5, 1.5)
TANKER_BERTH_BOILER_BAND = (0.2, 1.3)  # heating only .. full discharge with steam cargo pumps
FUEL_BAND = (0.95, 1.05)  # SFC and carbon factor
TIME_BAND = {"stays": (0.9, 1.1), "dwell_only": (0.7, 1.3)}
LEG_BAND = {"EU_THETIS_MRV": (0.8, 1.2), "AIS_PHYSICS": (0.6, 1.4)}


def stationary_band(
    vessel_class: str, mode: Mode, auxiliary_kg: float, boiler_kg: float, time_basis: str,
) -> tuple[float, float, float]:
    """Low, central and high kg for auxiliary and boiler fuel over a stationary period."""
    boiler_band = (
        TANKER_BERTH_BOILER_BAND if mode == "BERTHED" and vessel_class in TANKER_CLASSES
        else BOILER_BAND
    )
    time_low, time_high = TIME_BAND[time_basis]
    low = (auxiliary_kg * AUXILIARY_BAND[0] + boiler_kg * boiler_band[0]) * time_low * FUEL_BAND[0]
    high = (
        (auxiliary_kg * AUXILIARY_BAND[1] + boiler_kg * boiler_band[1]) * time_high * FUEL_BAND[1]
    )
    return low, auxiliary_kg + boiler_kg, high


# --- version 1, kept to rescale legs stored under it ---------------------------------------------
CF_V1 = 3.114
V1_MODE_INDEX = {"UNDERWAY": 0, "MANEUVERING": 1, "BERTHED": 2}


@dataclass(frozen=True)
class FactorsV1:
    main_kw: float
    length_m: float
    service_knots: float
    sfoc_g_kwh: float
    auxiliary_kw: tuple[int, int, int]
    boiler_kw: tuple[int, int, int]


FACTORS_V1 = {
    "container_lt_2000_teu": FactorsV1(12_000, 155, 18, 195, (900, 1750, 820), (0, 310, 340)),
    "container_2000_8000_teu": FactorsV1(32_000, 240, 22, 190, (1400, 2500, 1100), (0, 430, 480)),
    "container_gt_8000_teu": FactorsV1(55_000, 335, 23, 190, (1800, 2900, 1150), (0, 540, 620)),
    "bulk_carrier": FactorsV1(9_000, 200, 14, 195, (410, 1100, 240), (0, 240, 260)),
    "oil_tanker": FactorsV1(12_000, 245, 15, 195, (690, 910, 800), (280, 400, 4000)),
    "chemical_tanker": FactorsV1(7_500, 165, 15, 195, (660, 900, 790), (0, 270, 1350)),
    "lng_carrier": FactorsV1(25_000, 275, 19, 195, (2650, 2300, 2500), (150, 300, 1500)),
    "roro": FactorsV1(16_000, 180, 19, 200, (950, 2700, 1200), (0, 260, 390)),
    "general_cargo": FactorsV1(5_000, 125, 14, 200, (180, 490, 240), (0, 100, 110)),
    "passenger_ferry": FactorsV1(18_000, 170, 20, 200, (1100, 1100, 1100), (0, 260, 390)),
    "Fishing": FactorsV1(900, 35, 10, 210, (200, 200, 200), (0, 0, 0)),
    "Tug": FactorsV1(2400, 35, 12, 210, (80, 210, 100), (0, 0, 0)),
    "Pleasure": FactorsV1(350, 20, 12, 210, (15, 20, 10), (0, 0, 0)),
    "HighSpeed": FactorsV1(6000, 50, 30, 200, (150, 180, 100), (0, 0, 0)),
    "other": FactorsV1(2_000, 70, 13, 205, (100, 150, 75), (0, 0, 0)),
}


def estimate_ttw_v1(
    vessel: VesselStatic, speed_knots: float, mode: str, mrv: VesselEmissionsMRV | None = None,
) -> Estimate:
    """Version 1 exactly as stored legs were computed (mode UNDERWAY, MANEUVERING or BERTHED)."""
    factors = FACTORS_V1[class_key(vessel)]
    speed_ratio = speed_knots / factors.service_knots
    if mode == "UNDERWAY" and speed_knots > 1 and mrv and has_mrv_intensity(mrv):
        intensity = mrv.ttw_kg_co2_per_nm * speed_ratio**2
        return Estimate(intensity * speed_knots, intensity, "MRV_CALIBRATED")
    scale = vessel.length_m / factors.length_m if vessel.length_m and vessel.length_m > 0 else 1
    load = max(0.02, min(speed_ratio**3, 1)) if speed_knots > 1 and mode != "BERTHED" else 0
    index = V1_MODE_INDEX[mode]
    power = factors.main_kw * scale * load + factors.auxiliary_kw[index] + factors.boiler_kw[index]
    kg_per_hour = power * factors.sfoc_g_kwh / 1000 * CF_V1
    intensity = kg_per_hour / speed_knots if speed_knots >= 1 else None
    return Estimate(kg_per_hour, intensity, "AIS_PHYSICS")
