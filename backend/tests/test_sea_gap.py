from datetime import datetime, timedelta

import duckdb
import pytest

from app.db.connection import migrate
from app.db.writer import apply_repairs
from app.engines.sea_gap import common_route, crosses
from app.engines.voyages import _haversine_nm, leg_emissions
from app.schemas import VesselEmissionsMRV, VesselStatic

START = datetime(2026, 12, 19, 1, 11, 48)
SHIP = VesselStatic(mmsi=477764400)
MRV = VesselEmissionsMRV(imo=9579054, reporting_year=2024, ttw_kg_co2_per_nm=100)


def test_skagen_gap_changes_distance_emissions_and_stored_stamp():
    fixes = [
        (START, 54.041613, 8.014983, 12, 0),
        (START + timedelta(hours=73), 58.355787, 20.704868, 12, 0),
    ]
    old = leg_emissions(fixes, SHIP, MRV, 2)
    result = leg_emissions(fixes, SHIP, MRV)
    assert old.nm * 1.852 == pytest.approx(917.8, abs=1)
    assert result.nm * 1.852 == pytest.approx(1514, abs=2)
    assert result.co2_kg > old.co2_kg
    assert result.co2_kg / old.co2_kg == pytest.approx(result.nm / old.nm)
    assert max(lat for lon, lat in result.repairs[0]["path"]) >= 57.8
    with duckdb.connect(":memory:") as db:
        migrate(db)
        db.execute(
            """INSERT INTO voyages (voyage_id,mmsi,origin_port_id,dest_port_id,
                    departure_ts,arrival_ts,actual_sailed_km,actual_sailed_nm,intensity_source,
                    commercial_safe) VALUES ('a>b',?,'a','b',?,?,?,?,'EU_THETIS_MRV',true)""",
            [SHIP.mmsi, START, fixes[1][0], old.nm * 1.852, old.nm],
        )
        leg = dict(voyage_id="a>b", estimated_voyage_ttw_t_co2=old.co2_kg / 1000)
        apply_repairs(db, [(leg, result, result.nm, result.co2_kg / 1000)])
        row = db.execute("""SELECT repaired,gap_fill,filled_share,commercial_safe,method_version,
                        actual_sailed_km,filled_km,estimated_voyage_ttw_t_co2
                        FROM voyages JOIN voyage_repairs USING(voyage_id)
                        JOIN voyage_emissions USING(voyage_id)""").fetchone()
        assert row[:5] == (True, "sea_route_shortest", 1, True, 3)
        assert row[5] == pytest.approx(row[6])
        assert row[7] == pytest.approx(result.co2_kg / 1000)


def test_time_distance_and_land_detection():
    def segment(hours, lon):
        return leg_emissions(
            [(START, 55, 4, 10, 0), (START + timedelta(hours=hours), 55, lon, 10, 0)], SHIP, MRV
        )

    assert not segment(1, 4.1).repairs
    assert not segment(12, 4.001).repairs
    assert segment(4, 4.1).repairs
    assert segment(1, 5).repairs
    assert crosses([8, 55], [11, 55], 190)


def test_repeated_dense_passage_required():
    track = [(START + timedelta(minutes=10 * i), 55, 4 + i / 20) for i in range(21)]
    args = ([4, 55], [5, 55], START + timedelta(days=1), _haversine_nm)
    assert not common_route([track] * 2, *args)
    assert common_route([track] * 3, *args)[10] == [4.45, 55]
