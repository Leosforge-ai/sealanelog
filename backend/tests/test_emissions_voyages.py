from datetime import UTC, datetime, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api import ws_live
from app.api.routes_voyages import _stitch
from app.config import Settings
from app.db.connection import read_rows
from app.db.lake_flusher import MRV_QUERY, LakeFlusher
from app.db.writer import BatchWriter
from app.engines.emissions import (
    FACTORS,
    berth_fuel,
    estimate_ttw,
    estimate_ttw_v1,
    factors_for,
    phase_for,
    stationary_band,
)
from app.engines.voyages import leg_emissions
from app.geo import distance_m
from app.ingestion.enrichment import apply_sanctions
from app.ingestion.thetis_mrv import read_mrv
from app.main import create_app
from app.schemas import AISPosition, Port, PortCall, VesselEmissionsMRV, VesselStatic

IMO = 9811000
MMSI = 230031000
START = datetime(2026, 8, 1, tzinfo=UTC)
TOP_KEYS = {
    "contract_version",
    "match_status",
    "vessel",
    "voyage_tce",
    "emissions_ttw",
    "provenance",
}
PROFILE_KEYS = {
    "imo",
    "mmsi",
    "name",
    "flag_iso2",
    "glec_vessel_class",
    "length_m",
    "beam_m",
    "fuel_type_assumed",
}
VOYAGE_KEYS = {
    "voyage_ids",
    "origin_unlocode",
    "dest_unlocode",
    "intermediate_hubs",
    "departure_ts",
    "arrival_ts",
    "actual_sailed_km",
    "estimated_route_km",
    "actual_sailed_nm",
    "avg_sog_knots",
    "ais_coverage_pct",
}
EMISSIONS_KEYS = {
    "boundary",
    "data_tier",
    "intensity_source",
    "mrv_reporting_year",
    "ttw_kg_co2_per_nm",
    "ttw_g_co2_per_transport_work",
    "transport_work_unit",
    "estimated_voyage_ttw_tonnes_co2",
}
VOYAGE_FILE_COLUMNS = """
voyage_id:VARCHAR mmsi:BIGINT imo:BIGINT origin_port_id:VARCHAR origin_unlocode:VARCHAR
dest_port_id:VARCHAR dest_unlocode:VARCHAR departure_ts:TIMESTAMP arrival_ts:TIMESTAMP
actual_sailed_km:DOUBLE actual_sailed_nm:DOUBLE avg_sog_knots:DOUBLE ais_coverage_pct:DOUBLE
estimated_voyage_ttw_t_co2:DOUBLE ttw_kg_co2_per_nm:DOUBLE intensity_source:VARCHAR
mrv_reporting_year:INTEGER boundary:VARCHAR commercial_safe:BOOLEAN estimated_route_km:DOUBLE
""".split()
MRV_FILE_COLUMNS = """
imo:BIGINT reporting_year:INTEGER mrv_ship_type:VARCHAR total_co2_tonnes:DOUBLE
total_co2eq_tonnes:DOUBLE ttw_kg_co2_per_nm:DOUBLE ttw_g_co2_per_transport_work:DOUBLE
transport_work_unit:VARCHAR
""".split()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        duckdb_path=tmp_path / "test.duckdb",
        lake_path=tmp_path / "lake",
        lake_retention_days=36_500,  # fixtures use fixed 2026-08 dates
        r2_account_id="",
        enable_digitraffic=False,
    )


def test_physics_cubic_load_modes_length_scaling_and_units():
    # General cargo, 250 m: main engine 5,000 kW x 250/125 m; Table 17 bin 20,000+ dwt.
    ship = VesselStatic(mmsi=MMSI, vessel_category="Cargo", length_m=250)
    cf, aux, boil = 3.151, 0.195, 0.340  # VLSFO; Table 19 g/kWh as kg/kWh
    slow = estimate_ttw(ship, 7, "UNDERWAY")
    assert slow.kg_per_hour == pytest.approx(10_000 * 0.125 * 0.2 * cf + 520 * aux * cf)
    assert slow.kg_per_nm == pytest.approx(slow.kg_per_hour / 7)
    assert slow.main_kg_per_hour == pytest.approx(10_000 * 0.125 * 0.2 * cf)
    assert estimate_ttw(ship, 28, "UNDERWAY").kg_per_hour == pytest.approx(
        10_000 * 0.2 * cf + 520 * aux * cf,
    )
    assert estimate_ttw(ship, 1.5, "ANCHORED").kg_per_hour == pytest.approx(
        10_000 * 0.02 * 0.2 * cf + 370 * aux * cf + 150 * boil * cf,
    )
    assert estimate_ttw(ship, 4, "MANEUVERING").kg_per_hour == pytest.approx(
        10_000 * (4 / 14) ** 3 * 0.2 * cf + 1450 * aux * cf + 130 * boil * cf,
    )
    berthed = estimate_ttw(ship, 0, "BERTHED")
    assert berthed.kg_per_hour == pytest.approx((720 * aux + 150 * boil) * cf)
    assert berthed.kg_per_nm is None
    assert berthed.main_kg_per_hour == 0
    on_gas_oil = estimate_ttw(ship, 0, "BERTHED", fuel="MGO")
    assert on_gas_oil.kg_per_hour == pytest.approx((720 * 0.185 + 150 * 0.320) * 3.206)
    # Unknown length: the class reference length (125 m) picks the 10,000-19,999 dwt bin.
    unknown = VesselStatic(mmsi=MMSI, vessel_category="Cargo")
    assert estimate_ttw(unknown, 0, "BERTHED").kg_per_hour == pytest.approx(
        (720 * aux + 150 * boil) * cf
    )
    small = VesselStatic(mmsi=MMSI, vessel_category="Cargo", length_m=80)
    assert estimate_ttw(small, 0, "BERTHED").kg_per_hour == pytest.approx(90 * aux * cf)


def test_size_bins_follow_ais_length():
    tanker = FACTORS["oil_tanker"]
    assert tanker.size_bin(330)[0].label == "200,000+ dwt"
    assert tanker.size_bin(183)[0].label == "20,000-59,999 dwt"
    assert tanker.size_bin(None) == (tanker.size_bin(245)[0], False)
    assert FACTORS["container_gt_8000_teu"].size_bin(400)[0].label == "20,000+ TEU"
    assert factors_for(VesselStatic(mmsi=MMSI, vessel_category="Military")) is FACTORS["other"]


@pytest.mark.parametrize(("speed", "nav", "phase"), [
    (0, 5, "BERTHED"), (0.8, 5, "BERTHED"), (0.5, 1, "ANCHORED"), (0.2, None, "ANCHORED"),
    (2.5, 5, "ANCHORED"), (3, 0, "ANCHORED"), (4, 0, "MANEUVERING"), (5, 1, "MANEUVERING"),
    (5.1, 0, "UNDERWAY"),
])
def test_phase_from_speed_after_table_16(speed, nav, phase):
    assert phase_for(speed, nav) == phase


def test_berth_fuel_and_stationary_bands():
    assert berth_fuel("NL") == berth_fuel("NO") == berth_fuel("GB") == "MGO"
    assert berth_fuel("SG") == berth_fuel(None) == "VLSFO"
    low, central, high = stationary_band("bulk_carrier", "BERTHED", 100, 50, "stays")
    assert central == 150
    assert low == pytest.approx((50 + 25) * 0.9 * 0.95)
    assert high == pytest.approx((150 + 75) * 1.1 * 1.05)
    low, _, high = stationary_band("oil_tanker", "BERTHED", 100, 1000, "dwell_only")
    assert low == pytest.approx((50 + 200) * 0.7 * 0.95)
    assert high == pytest.approx((150 + 1300) * 1.3 * 1.05)
    tanker_at_anchor = stationary_band("oil_tanker", "ANCHORED", 100, 1000, "stays")
    assert tanker_at_anchor[0] == pytest.approx((50 + 500) * 0.9 * 0.95)


def test_mrv_squared_speed_override_above_three_knots():
    ship = VesselStatic(mmsi=MMSI, glec_vessel_class="general_cargo")
    mrv = VesselEmissionsMRV(imo=IMO, reporting_year=2025, ttw_kg_co2_per_nm=200)
    calibrated = estimate_ttw(ship, 7, "UNDERWAY", mrv)
    assert calibrated.basis == "MRV_CALIBRATED"
    assert calibrated.kg_per_nm == 50
    assert estimate_ttw(ship, 102, "UNDERWAY", mrv).kg_per_nm == 450
    assert calibrated.kg_per_hour == 350
    assert estimate_ttw(ship, 4, "MANEUVERING", mrv).basis == "MRV_CALIBRATED"
    assert estimate_ttw(ship, 2.5, "ANCHORED", mrv).basis == "AIS_PHYSICS"
    assert estimate_ttw(ship, 0, "BERTHED", mrv).basis == "AIS_PHYSICS"
    mrv.ttw_kg_co2_per_nm = 0
    assert estimate_ttw(ship, 7, "UNDERWAY", mrv).basis == "AIS_PHYSICS"


def test_version_1_kept_for_rescaling():
    ship = VesselStatic(mmsi=MMSI, vessel_category="Cargo", length_m=250)
    assert estimate_ttw_v1(ship, 7, "UNDERWAY").kg_per_hour == pytest.approx(
        (10_000 * 0.125 + 180) * 0.2 * 3.114
    )
    assert estimate_ttw_v1(ship, 0, "BERTHED").kg_per_hour == pytest.approx(
        (240 + 110) * 0.2 * 3.114
    )


def test_leg_emissions_split_by_phase_and_stationary_segments():
    ship = VesselStatic(mmsi=MMSI, vessel_category="Cargo", length_m=250)
    t0 = datetime(2026, 12, 15)
    fixes = [
        (t0, 60.0, 25.0, 0.0, 1),                         # anchored, same point for 2 h
        (t0 + timedelta(hours=2), 60.0, 25.0, 12.0, 0),   # then 12 kn for 1 h
        (t0 + timedelta(hours=3), 60.2, 25.0, 0.5, 5),    # moored for 1 h
        (t0 + timedelta(hours=4), 60.2, 25.0, 0.5, 5),
    ]
    v2 = leg_emissions(fixes, ship, None)
    anchored = estimate_ttw(ship, 0, "ANCHORED").kg_per_hour * 2
    sea_nm = 12.0  # 0.2 degrees of latitude is about 12 nm
    sea = estimate_ttw(ship, 12, "UNDERWAY").kg_per_nm * v2.nm
    berthed = estimate_ttw(ship, 0.5, "BERTHED").kg_per_hour
    assert v2.nm == pytest.approx(sea_nm, rel=0.01)
    assert v2.phase_kg == pytest.approx({"ANCHORED": anchored, "UNDERWAY": sea, "BERTHED": berthed})
    assert v2.phase_h == pytest.approx({"ANCHORED": 2, "UNDERWAY": 1, "BERTHED": 1})
    assert v2.co2_kg == pytest.approx(anchored + sea + berthed)
    # Version 1 skipped segments without distance; counted on request (compressed stays).
    v1 = leg_emissions(fixes, ship, None, 1, count_stationary=False)
    assert v1.phase_kg.keys() == {"UNDERWAY"}
    v1_all = leg_emissions(fixes, ship, None, 1, count_stationary=True)
    assert v1_all.phase_kg["MANEUVERING"] == pytest.approx(
        estimate_ttw_v1(ship, 0, "MANEUVERING").kg_per_hour * 3
    )


def assert_parquet(db, file, columns, rows):
    assert file.exists()
    with db.cursor() as reader:
        assert reader.execute(
            "SELECT COUNT(*) FROM read_parquet(?)", [str(file)]
        ).fetchone() == (rows,)
        schema = reader.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(file)]).fetchall()
        assert [f"{name}:{kind}" for name, kind, *_ in schema] == columns
        assert reader.execute(
            "SELECT DISTINCT compression FROM parquet_metadata(?)",
            [str(file)],
        ).fetchall() == [("ZSTD",)]


@pytest.mark.parametrize("year", [2023, 2024, 2025])
def test_xlsx_fuzzy_headers_real_excel_upsert_and_backfill(settings, tmp_path, year):
    workbook = Workbook()
    partial = workbook.active
    partial.title = f"{year} Partial ERs"
    full = workbook.create_sheet(f"{year} Full ERs")
    prefix = "Annual average " if year == 2023 else ""
    headers = [
        "IMO Number",
        "Ship type",
        "Reporting Period",
        "Technical efficiency",
        "IMO Number",
        "Total fuel consumption [m tonnes]",
        "Total CO₂ emissions [m tonnes]",
        "Total CH₄ emissions [m tonnes]",
        "Total N₂O emissions [m tonnes]",
        "Total CO₂eq emissions [m tonnes]",
        "CO₂eq emissions to be reported under Directive 2003/87/EC [m tonnes]",
        f"{prefix}CO₂ emissions per distance [kg CO₂ / n mile]",
        "CO₂ emissions per transport work (mass) on laden voyages [g CO₂ / m tonnes · n miles]",
        f"{prefix}CO₂ emissions per transport work (mass) [g CO₂ / m tonnes · n miles]",
        "Time spent at sea [hours]",
        "CO₂ emissions which occurred within ports under a MS jurisdiction at berth [m tonnes]",
        "CO₂eq emissions which occurred within ports under a MS jurisdiction at berth [m tonnes]",
    ]
    for sheet in (partial, full):
        sheet.append(["EU MRV Publication of information"])
        sheet.append(headers)
    full.append(
        [
            IMO,
            "Container ship",
            year,
            "N/A",
            9999999,
            300,
            900,
            "N/A",
            "Division by zero!",
            914,
            400,
            200,
            999,
            8.9,
            400,
            42,
            55,
        ]
    )
    partial.append(
        [
            IMO,
            "Oil tanker",
            year,
            "N/A",
            9999999,
            300,
            900,
            None,
            None,
            914,
            400,
            200,
            None,
            None,
            400,
        ]
    )
    path = tmp_path / "EU-publication.xlsx"
    workbook.save(path)

    berth = {}
    [record] = read_mrv(path, year, berth=berth)
    assert berth == {IMO: 42}
    with pytest.raises(ValueError, match="reporting year"):
        read_mrv(path, year + 1)
    assert record.imo == IMO
    assert record.mrv_ship_type == "Container ship"
    assert record.total_fuel_tonnes == 300
    assert record.total_co2_tonnes == 900
    assert record.total_co2eq_tonnes == 914
    assert record.ets_scope_co2eq_tonnes == 400
    assert (
        record.technical_efficiency_raw
        is record.total_ch4_tonnes
        is record.total_n2o_tonnes
        is None
    )
    assert record.ttw_g_co2_per_transport_work == 8.9
    assert record.transport_work_unit == "g_co2_per_m_tonnes_nm"
    assert record.source_file == path.name

    with TestClient(create_app(settings)) as client:
        store = client.app.state.store
        client.portal.call(
            store.vessel,
            VesselStatic(mmsi=MMSI, imo=IMO, length_m=325, ais_ship_type=70),
            None,
            None,
        )

    writer = BatchWriter.open(settings)
    try:
        writer.write_mrv([record], berth=berth)
        assert writer.db.execute("SELECT * FROM mrv_berth").fetchall() == [(IMO, year, 42)]
        writer.write_mrv([record.model_copy(update={"ttw_kg_co2_per_nm": 220})])
        writer.write_mrv(
            [
                record.model_copy(
                    update={
                        "reporting_year": year - 1,
                        "mrv_ship_type": "Oil tanker",
                    }
                )
            ]
        )
        LakeFlusher(writer, settings).export(
            "thetis_mrv", "reference/thetis_mrv.parquet", MRV_QUERY
        )
        assert read_rows(
            writer.db,
            """
            SELECT reporting_year, ttw_kg_co2_per_nm FROM vessel_emissions_mrv
            ORDER BY reporting_year
        """,
        ) == [
            {"reporting_year": year - 1, "ttw_kg_co2_per_nm": 200},
            {"reporting_year": year, "ttw_kg_co2_per_nm": 220},
        ]
        assert read_rows(writer.db, "SELECT glec_vessel_class FROM vessels") == [
            {"glec_vessel_class": "container_gt_8000_teu"},
        ]
        assert_parquet(
            writer.db,
            settings.lake_path / "reference/thetis_mrv.parquet",
            MRV_FILE_COLUMNS,
            2,
        )
    finally:
        writer.db.close()


def point(hours, lon, *, lat=0, speed=14):
    return AISPosition(
        mmsi=MMSI,
        ts=START + timedelta(hours=hours),
        longitude=lon,
        latitude=lat,
        sog_knots=speed,
        source="digitraffic",
        nav_status=5 if not speed else 0,
    )


@pytest.mark.parametrize(
    "archive_source", ["openwaters_commercial", "openwaters_personal", None, "no_column"]
)
def test_berth_persists_archive_and_hot_legs_and_serves_exact_contract(
    settings, archive_source, monkeypatch
):
    # The fixture track is historic; the live map would otherwise leave it off as unheard.
    monkeypatch.setattr(ws_live, "HIDE_MOVING_AFTER", timedelta.max)
    monkeypatch.setattr(ws_live, "HIDE_STATIONARY_AFTER", timedelta.max)
    safe = archive_source == "openwaters_commercial"
    writer = BatchWriter.open(settings)
    try:
        writer.write_ports(
            [
                Port(
                    port_id=f"UN:{code}",
                    unlocode=code,
                    name=code,
                    country_code="FI",
                    latitude=0,
                    longitude=longitude,
                    geofence_radius_m=2000,
                    source="UNLOCODE",
                )
                for longitude, code in enumerate(("FIAAA", "FIBBB", "FICCC"))
            ]
        )
        writer.write_mrv(
            [
                VesselEmissionsMRV(
                    imo=IMO,
                    reporting_year=2025,
                    mrv_ship_type="General cargo ship",
                    ttw_kg_co2_per_nm=200,
                    ttw_g_co2_per_transport_work=8.9,
                    transport_work_unit="g_co2_per_m_tonnes_nm",
                ),
                VesselEmissionsMRV(imo=1234567, reporting_year=2024, ttw_kg_co2_per_nm=130),
            ]
        )
        LakeFlusher(writer, settings).export(
            "thetis_mrv", "reference/thetis_mrv.parquet", MRV_QUERY
        )
        track = [
            point(1, 0.03),
            point(1.5, 0.35, lat=0.16),
            point(3, 0.75),
            point(4, 1, speed=0),
            point(5, 1.04),
            point(6, 1.48),
            point(7, 2, speed=0),
        ]
        # Model a Phase 4 hourly file and an overlapping hot fix.
        archive = settings.lake_path / "ais/dt=2026-08-01/hour=01.parquet"
        archive.parent.mkdir(parents=True)
        with duckdb.connect() as fixture_db:
            fixture_db.execute(
                """CREATE TEMP TABLE archive_fixture AS (
                    SELECT ?::BIGINT AS mmsi, ?::TIMESTAMP AS ts, ?::DOUBLE AS latitude,
                           ?::DOUBLE AS longitude, 14::DOUBLE AS sog_knots,
                           NULL::DOUBLE AS cog_deg, NULL::DOUBLE AS heading_deg, 0 AS nav_status,
                           NULL::VARCHAR AS destination, NULL::VARCHAR AS eta_raw,
                           ?::VARCHAR AS source
                    UNION ALL SELECT ?, ?, 0, 0.03, 14, NULL, NULL, 0, NULL, NULL, ?
                )""",
                [
                    MMSI,
                    track[1].ts.replace(tzinfo=None),
                    track[1].latitude,
                    track[1].longitude,
                    "digitraffic",
                    MMSI,
                    track[0].ts.replace(tzinfo=None),
                    archive_source,
                ],
            )
            fields = "* EXCLUDE (source)" if archive_source == "no_column" else "*"
            fixture_db.execute(
                f"COPY (SELECT {fields} FROM archive_fixture) TO ? "
                "(FORMAT PARQUET, COMPRESSION ZSTD)",
                [str(archive)],
            )
    finally:
        writer.db.close()

    with TestClient(create_app(settings)) as client:
        store = client.app.state.store
        client.portal.call(
            store.vessel,
            VesselStatic(mmsi=MMSI, imo=IMO, name="Test Vessel", ais_ship_type=70),
            None,
            None,
        )
        first_berth = (point(0, 0, speed=0), point(0.3, 0, speed=0))
        second_berth = point(4.3, 1, speed=0)
        third_berth = point(7.3, 2, speed=0)
        for fix in (*first_berth, track[0], *track[2:4], second_berth, *track[4:6]):
            client.portal.call(store.position, fix)
        detail = client.get(f"/api/vessels/{MMSI}").json()
        assert detail["glec_vessel_class"] == "general_cargo"
        assert detail["emissions"]["verified_mrv"][0]["reporting_year"] == 2025
        assert detail["emissions"]["live_estimate"] == {
            "emissions_basis": "MRV_CALIBRATED",
            "live_ttw_kg_co2_hr": 2800,
            "live_ttw_kg_co2_nm": 200,
        }
        [summary] = client.get("/api/vessels").json()
        assert summary["live_ttw_kg_co2_nm"] == 200
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"action": "subscribe", "bbox": [-5, -5, 5, 5]})
            [live] = ws.receive_json()["upserts"]
            assert live["emissions_basis"] == "MRV_CALIBRATED"
            assert live["live_ttw_kg_co2_hr"] == 2800
        for fix in (track[6], third_berth, third_berth):
            client.portal.call(store.position, fix)

    with TestClient(create_app(settings)) as client:
        db = client.app.state.store.writer.db
        file = settings.lake_path / "events/voyages.parquet"
        assert_parquet(db, file, VOYAGE_FILE_COLUMNS, 2)
        assert [
            row["ais_position_count"]
            for row in read_rows(
                db,
                "SELECT ais_position_count FROM voyages ORDER BY arrival_ts",
            )
        ] == [4, 3]
        [leg] = client.get(
            "/api/voyages",
            params={
                "imo": IMO,
                "mmsi": MMSI,
                "origin": "FIBBB",
                "dest": "FICCC",
                "from": "2026-08-01T06:00:00Z",
                "to": "2026-08-01",
                "limit": 1,
            },
        ).json()
        assert leg["boundary"] == "TTW"
        assert leg["arrival_ts"] == "2026-08-01T07:00:00Z"
        assert client.get("/api/voyages", params={"to": "2026-08-01T00:00:00Z"}).json() == []

        route = "/api/voyages/context"
        assert read_rows(
            db, "SELECT commercial_safe FROM read_parquet(?) ORDER BY departure_ts", [str(file)]
        ) == [{"commercial_safe": safe}, {"commercial_safe": True}]
        assert [leg["commercial_safe"] for leg in client.get("/api/voyages").json()] == [True, safe]
        listed_safe = client.get("/api/voyages?commercial_safe_only=true").json()
        assert len(listed_safe) == (2 if safe else 1)
        query = {"imo": IMO, "origin": "FIAAA", "dest": "FICCC", "date": "2026-08-31"}
        default = client.get(route, params=query).json()
        if safe:
            assert default["match_status"] == "EXACT"
        else:
            assert default["match_status"] == "VESSEL_ONLY"
            assert default["voyage_tce"] is None
            assert default["vessel"]["name"] is None
            assert default["provenance"]["commercial_safe"] is False
            assert default["provenance"]["sources"] == ["EU_THETIS_MRV_2025"]
        result = client.get(
            route,
            params={
                "imo": IMO,
                "origin": "FIAAA",
                "dest": "FICCC",
                "date": "2026-08-31",
                "commercial_safe_only": False,
            },
        )
        assert result.status_code == 200
        payload = result.json()
        assert set(payload) == TOP_KEYS
        assert payload["contract_version"] == "1.2"
        assert payload["match_status"] == "EXACT"
        assert set(payload["vessel"]) == PROFILE_KEYS
        assert payload["vessel"]["flag_iso2"] == "FI"
        voyage = payload["voyage_tce"]
        assert set(voyage) == VOYAGE_KEYS
        assert voyage["voyage_ids"] == [
            v["voyage_id"] for v in reversed(client.get("/api/voyages").json())
        ]
        assert voyage["intermediate_hubs"] == ["FIBBB"]
        assert voyage["departure_ts"] == "2026-08-01T01:00:00Z"
        assert voyage["arrival_ts"] == "2026-08-01T07:00:00Z"
        expected_km = (
            sum(distance_m(track[a], track[b]) for a, b in [(0, 1), (1, 2), (2, 3), (4, 5), (5, 6)])
            / 1000
        )
        assert voyage["estimated_route_km"] == 0
        assert voyage["actual_sailed_km"] == pytest.approx(expected_km)
        assert voyage["actual_sailed_nm"] == pytest.approx(expected_km / 1.852)
        assert voyage["ais_coverage_pct"] == pytest.approx((0.75 * 3 + 2) / 5)
        emissions = payload["emissions_ttw"]
        assert set(emissions) == EMISSIONS_KEYS
        assert emissions == {
            "boundary": "TTW",
            "data_tier": "MODELLED",
            "intensity_source": "EU_THETIS_MRV",
            "mrv_reporting_year": 2025,
            "ttw_kg_co2_per_nm": pytest.approx(200),
            "ttw_g_co2_per_transport_work": 8.9,
            "transport_work_unit": "g_co2_per_m_tonnes_nm",
            "estimated_voyage_ttw_tonnes_co2": pytest.approx(expected_km / 1.852 * 0.2),
        }
        provenance = payload["provenance"]
        assert set(provenance) == {"sources", "commercial_safe", "parquet_uri", "generated_at"}
        assert provenance["commercial_safe"] is safe
        expected_source = (
            "AIS_" + archive_source.upper() if archive_source not in (None, "no_column") else "AIS"
        )
        assert provenance["sources"] == sorted(
            ["AIS_DIGITRAFFIC", expected_source, "EU_THETIS_MRV_2025", "UN_LOCODE"]
        )
        assert provenance["parquet_uri"] == str(file)
        datetime.strptime(provenance["generated_at"], "%Y-%m-%dT%H:%M:%SZ")

        vessel_only = client.get(route, params={"mmsi": MMSI, "date": "2026-09-01"}).json()
        assert set(vessel_only) == TOP_KEYS
        assert vessel_only["match_status"] == "VESSEL_ONLY"
        assert vessel_only["voyage_tce"] is None
        assert set(vessel_only["vessel"]) == PROFILE_KEYS
        assert set(vessel_only["emissions_ttw"]) == EMISSIONS_KEYS
        assert vessel_only["emissions_ttw"]["data_tier"] == "VESSEL_REFERENCE"
        assert vessel_only["emissions_ttw"]["estimated_voyage_ttw_tonnes_co2"] is None
        assert vessel_only["emissions_ttw"]["ttw_kg_co2_per_nm"] == 200
        assert vessel_only["provenance"]["parquet_uri"].endswith("reference/thetis_mrv.parquet")

        mrv_only = client.get(route, params={"imo": 1234567}).json()
        assert mrv_only["match_status"] == "VESSEL_ONLY"
        assert mrv_only["vessel"]["mmsi"] is None
        assert mrv_only["provenance"]["commercial_safe"] is False
        assert mrv_only["emissions_ttw"]["ttw_kg_co2_per_nm"] == 130
        assert client.get(
            route, params={"imo": 1234567, "mmsi": MMSI},
        ).json()["match_status"] == "NOT_FOUND"

        not_found = client.get(route, params={"imo": 1999999}).json()
        assert set(not_found) == TOP_KEYS
        assert not_found["match_status"] == "NOT_FOUND"
        assert not_found["vessel"] is not_found["voyage_tce"] is not_found["emissions_ttw"] is None
        assert not_found["provenance"]["sources"] == []
        assert not_found["provenance"]["commercial_safe"] is False
        assert client.get(route).status_code == 422

        if safe:
            late = track[0].model_copy(update={"source": "openwaters_personal"})
            writer = client.app.state.store.writer
            client.portal.call(writer.position, late)
            client.portal.call(writer._flush)
            assert client.get(route, params=query).json()["match_status"] == "VESSEL_ONLY"
            opted_out = client.get(route, params=query | {"commercial_safe_only": False}).json()
            assert opted_out["provenance"]["commercial_safe"] is False
            assert opted_out["provenance"]["parquet_uri"] is None
            client.app.state.lake.flush()
            assert read_rows(
                db, "SELECT commercial_safe FROM read_parquet(?) ORDER BY departure_ts",
                [str(file)],
            ) == [{"commercial_safe": False}, {"commercial_safe": True}]


def test_stitch_horizon_and_contiguous_port_identity():
    first = {
        "mmsi": MMSI,
        "imo": IMO,
        "origin_unlocode": "FIAAA",
        "dest_unlocode": None,
        "origin_port_id": "UN:FIAAA",
        "dest_port_id": "WPI:123",
        "departure_ts": START,
        "arrival_ts": START + timedelta(days=1),
    }
    last = {
        "mmsi": MMSI,
        "imo": IMO,
        "origin_unlocode": None,
        "dest_unlocode": "FICCC",
        "origin_port_id": "WPI:123",
        "dest_port_id": "UN:FICCC",
        "departure_ts": START + timedelta(days=89),
        "arrival_ts": START + timedelta(days=90),
    }
    assert _stitch([last, first], "FIAAA", "FICCC", None) == [first, last]
    first["commercial_safe"] = last["commercial_safe"] = True
    loop = {
        **first,
        "origin_port_id": first["dest_port_id"],
        "origin_unlocode": None,
        "departure_ts": START + timedelta(days=2),
        "arrival_ts": START + timedelta(days=3),
        "commercial_safe": False,
    }
    assert _stitch([last, loop, first], "FIAAA", "FICCC", None) == [first, loop, last]
    assert not _stitch([last, loop, first], "FIAAA", "FICCC", None, commercial_safe_only=True)

    assert _stitch([last, {**first, "imo": 1234567}], "FIAAA", "FICCC", None) == []
    assert _stitch([last, {**first, "dest_port_id": "WPI:456"}], "FIAAA", "FICCC", None) == []
    assert (
        _stitch(
            [{**last, "arrival_ts": last["arrival_ts"] + timedelta(seconds=1)}, first],
            "FIAAA",
            "FICCC",
            None,
        )
        == []
    )


@pytest.mark.parametrize("source", ["openwaters_personal", "openwaters", "unregistered", ""])
def test_hot_duplicate_source_fails_closed_without_mrv(settings, source):
    with TestClient(create_app(settings)) as client:
        store = client.app.state.store
        writer = store.writer
        writer.write_ports([
            Port(
                port_id=code, unlocode=code, name=code, country_code="FI", latitude=0,
                longitude=lon, source="UNLOCODE",
            )
            for lon, code in enumerate(("FIAAA", "FIBBB"))
        ])
        client.portal.call(
            store.vessel,
            VesselStatic(mmsi=MMSI, imo=IMO, name="Restricted metadata", ais_ship_type=70),
            None,
            None,
        )
        for id_, code, arrival, departure in (
            ("origin", "FIAAA", START, START + timedelta(hours=1)),
            ("dest", "FIBBB", START + timedelta(hours=3), None),
        ):
            client.portal.call(
                writer.call,
                PortCall(
                    call_id=id_, mmsi=MMSI, imo=IMO, port_id=code, arrival_ts=arrival,
                    departure_ts=departure, detection_source="LOCAL_GEOFENCE",
                ),
            )

        first = point(1, 0)
        for fix in (first, point(2, 0.5), first.model_copy(update={"source": source})):
            client.portal.call(writer.position, fix)
        client.portal.call(writer._flush)
        default = client.get("/api/voyages/context", params={"mmsi": MMSI}).json()
        assert default["match_status"] == "NOT_FOUND"
        assert default["vessel"] is default["voyage_tce"] is default["emissions_ttw"] is None
        assert default["provenance"]["commercial_safe"] is False
        assert default["provenance"]["sources"] == []
        opted_out = client.get(
            "/api/voyages/context", params={"mmsi": MMSI, "commercial_safe_only": False}
        ).json()
        assert opted_out["match_status"] == "EXACT"
        assert opted_out["provenance"]["commercial_safe"] is False
        expected = "AIS_OPENWATERS_PERSONAL" if source == "openwaters_personal" else "AIS"
        assert expected in opted_out["provenance"]["sources"]

        client.portal.call(
            store.vessel,
            VesselStatic(mmsi=MMSI, imo=IMO, data_sources="openwaters_personal", ais_ship_type=70),
            None,
            None,
        )
        client.portal.call(apply_sanctions, store, {("imo", IMO): {"test_dataset"}})
        assert client.get(f"/api/vessels/{MMSI}").json()["sanctioned"] is True
        reference_only = client.get(
            "/api/voyages/context",
            params={"mmsi": MMSI, "commercial_safe_only": False, "dest": "FICCC"},
        ).json()
        assert reference_only["match_status"] == "VESSEL_ONLY"
        assert reference_only["provenance"]["commercial_safe"] is False
        assert set(reference_only["provenance"]["sources"]) == {
            "VESSEL_REGISTRY", "AIS_OPENWATERS_PERSONAL", "AIS_PHYSICS",
        }

        client.portal.call(writer.write_mrv, [
            VesselEmissionsMRV(imo=IMO, reporting_year=2025, ttw_kg_co2_per_nm=200)
        ])
        fallback = client.get("/api/voyages/context", params={"mmsi": MMSI}).json()
        assert fallback["match_status"] == "VESSEL_ONLY"
        assert fallback["vessel"]["name"] is None
        assert fallback["provenance"]["sources"] == ["EU_THETIS_MRV_2025"]
        assert fallback["provenance"]["commercial_safe"] is False


def test_the_route_repair_stores_load_before_the_writer_runs(tmp_path, monkeypatch):
    # The first finished leg loaded the land mask, coastline and graph inside the writer (9.7 s
    # with every write waiting). They are loaded at startup, before the writer starts.
    from app.db.writer import BatchWriter
    from app.engines import sea_gap

    order = []
    monkeypatch.setattr(sea_gap, "preload", lambda: order.append("preload"))
    run = BatchWriter.run

    async def writer_run(self, stop):
        order.append("writer")
        return await run(self, stop)

    monkeypatch.setattr(BatchWriter, "run", writer_run)
    config = Settings(duckdb_path=tmp_path / "test.duckdb", lake_path=tmp_path / "lake",
                      r2_account_id="", enable_digitraffic=False, route_repair_preload=True)
    with TestClient(create_app(config)):
        pass
    assert order[:2] == ["preload", "writer"]
