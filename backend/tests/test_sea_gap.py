import json
from datetime import datetime, timedelta

import duckdb
import pytest

from app.api.routes_voyages import _voyages
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema
from app.db.emission_method import apply_emission_method
from app.db.lake_flusher import EVENTS
from app.db.writer import apply_repairs, store_repair
from app.engines.port_calls import PortIndex, PortZone
from app.engines.sea_gap import crosses, near_land
from app.engines.voyages import _haversine_nm, leg_emissions
from app.schemas import Port, VesselEmissionsMRV, VesselStatic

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
    # Without the backtrack to the nearest graph nodes (1,514 km before), as searoute measures.
    assert result.nm * 1.852 == pytest.approx(1470, abs=2)
    path = result.repairs[0]["path"]
    for a, n1, n2 in ((path[0], path[1], path[2]), (path[-1], path[-2], path[-3])):
        hop = _haversine_nm(a[1], a[0], n1[1], n1[0]) + _haversine_nm(n1[1], n1[0], n2[1], n2[0])
        direct = _haversine_nm(a[1], a[0], n2[1], n2[0])
        assert hop - direct < 1 or crosses(a, n2, direct * 1.852)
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
        assert row[:5] == (True, "sea_route_shortest", 1, True, 4)
        assert row[5] == pytest.approx(row[6])
        exported = db.execute(EVENTS["voyages"]).fetchone()
        assert exported[-1] == pytest.approx(row[6])
        assert exported[-2] is True
        [listed] = _voyages(db, None, SHIP.mmsi, commercial_safe_only=True)
        assert listed["estimated_route_km"] == pytest.approx(row[6])
        assert row[7] == pytest.approx(result.co2_kg / 1000)


def test_time_distance_and_land_detection():
    def segment(hours, lon):
        return leg_emissions(
            [(START, 55, 4, 10, 0), (START + timedelta(hours=hours), 55, lon, 10, 0)], SHIP, MRV
        )

    assert not segment(1, 4.1).repairs
    assert not segment(12, 4.001).repairs
    assert not segment(4, 4.1).repairs
    assert not segment(2.5, 5).repairs
    assert not segment(0.999, 5).rejected
    # 64 km in one hour over open water is 35 kn: a position error, not a gap.
    assert not segment(1, 5).repairs and not segment(1, 5).rejected
    assert crosses([8, 55], [11, 55], 190)


def test_canal_transit_is_not_redrawn_around_skagen():
    # Elbe mouth to Rostock in 20 h at 12 kn fits the Kiel Canal (about 290 km); the sea graph
    # has no canal and would go around Skagen (about 1,010 km, 27 kn). The gap stays unrepaired.
    fixes = [
        (START, 54.0, 8.45, 12, 0),
        (START + timedelta(hours=20), 54.25, 12.1, 12, 0),
    ]
    result = leg_emissions(fixes, SHIP, MRV)
    assert not result.repairs
    assert result.nm == leg_emissions(fixes, SHIP, MRV, 2).nm
    assert result.rejected[0]["method"] == "not_repaired"
    with duckdb.connect(":memory:") as db:
        migrate(db)
        store_repair(db, "a>b", result, result.nm)
        assert db.execute("SELECT repaired,gap_fill,filled_km FROM voyage_repairs").fetchone() == (
            False, "not_repaired", 0.0
        )
    # A ship that reported 25 kn on the leg could have sailed around Skagen in that time.
    fast = [(START, 54.0, 8.45, 25, 0), (START + timedelta(hours=20), 54.25, 12.1, 25, 0)]
    assert leg_emissions(fast, SHIP, MRV).repairs[0]["method"] == "sea_route_shortest"


def test_stored_leg_is_repaired_once_by_the_method_run():
    fixes = [(START, 54.041613, 8.014983), (START + timedelta(hours=73), 58.355787, 20.704868)]
    direct = _haversine_nm(*fixes[0][1:], *fixes[1][1:])
    with duckdb.connect(":memory:") as db:
        migrate(db)
        ensure_schema(db)
        db.executemany(
            "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, sog_knots,"
            " nav_status, source, record_kind) VALUES (?, ?, ?, ?, 12, 0, 'test', 'underway')",
            [(SHIP.mmsi, *fix) for fix in fixes],
        )
        # The stored distance came from raw positions and is 10 nm longer than the Silver chord.
        db.execute(
            """INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,
                   arrival_ts, actual_sailed_km, actual_sailed_nm, estimated_voyage_ttw_t_co2,
                   ttw_kg_co2_per_nm, intensity_source, commercial_safe)
               VALUES ('a>b', ?, 'a', 'b', ?, ?, ?, ?, 100, 1, 'AIS_PHYSICS', true)""",
            [SHIP.mmsi, fixes[0][0], fixes[1][0], (direct + 10) * 1.852, direct + 10],
        )
        db.execute("INSERT INTO voyage_emissions (voyage_id, method_version, basis, computed_at)"
                   " VALUES ('a>b', 2, 'positions', ?)", [START])  # fmt: skip
        summary = apply_emission_method(lambda operation: operation(db), START + timedelta(days=9))
        assert summary["repaired"] == 1
        nm, t, gap_fill, filled_km, version, previous = db.execute(
            """SELECT actual_sailed_nm, estimated_voyage_ttw_t_co2, gap_fill, filled_km,
                      method_version, previous_t_co2
               FROM voyages JOIN voyage_repairs USING (voyage_id)
               JOIN voyage_emissions USING (voyage_id)"""
        ).fetchone()
        assert gap_fill == "sea_route_shortest"
        assert nm == pytest.approx(direct + 10 + (filled_km / 1.852 - direct))
        assert t > 100 and previous == 100 and version == 4
        assert apply_emission_method(lambda operation: operation(db)) is None


def test_land_rejection_and_mixed_stamp_exclude_unrepaired_distance():
    fixes = [
        (START, 54.041613, 8.014983, 12, 0),
        (START + timedelta(hours=73), 58.355787, 20.704868, 12, 0),
        (START + timedelta(hours=100), 58.4, 15.62, 12, 0),
    ]
    result = leg_emissions(fixes, SHIP, MRV)
    assert result.rejected[0]["reason"] == "endpoint_on_land"
    assert result.nm * 1.852 == pytest.approx(
        result.repairs[0]["filled_km"] + result.rejected[0]["direct_km"]
    )
    with duckdb.connect(":memory:") as db:
        migrate(db)
        store_repair(db, "a>b", result, result.nm)
        stamp = db.execute("SELECT repaired, gap_fill, filled_km FROM voyage_repairs").fetchone()
        assert stamp == (True, "mixed", result.repairs[0]["filled_km"])


def test_only_lines_over_land_are_rejected_gaps():
    def gap(a, b, hours, sog=12):
        return leg_emissions(
            [(START, *a, sog, 0), (START + timedelta(hours=hours), *b, sog, 0)], SHIP, MRV
        )

    # Hamburg (on GSHHG land) to Cuxhaven: the line runs over the shoreline, no route.
    assert gap((53.545, 9.97), (53.87, 8.70), 4).rejected[0]["reason"] == "endpoint_on_land"
    # Across Jutland faster than the ship could sail: rejected for speed.
    assert gap((55.5, 8.0), (55.5, 10.5), 1).rejected[0]["reason"] == "speed"
    # Open water, any speed: no gap to repair, no stamp.
    clear = gap((54.0, 3.0), (54.5, 4.0), 2, sog=5)
    assert not clear.repairs and not clear.rejected


@pytest.mark.parametrize("terminal", [False, True])
def test_known_hamburg_approach_is_included_only_in_port(terminal):
    port = Port(port_id="UN:DEHAM", name="Hamburg", latitude=53.545,
                longitude=10.2 if terminal else 9.97, country_code="DE", source="WPI")
    zones = [PortZone(port.port_id, 53.545, 9.97, 500)] if terminal else []
    fixes = [(START, 53.545, 9.97, 12, 0), (START + timedelta(hours=12), 54, 8, 12, 0)]
    unknown = leg_emissions(fixes, SHIP, MRV, ports=lambda: PortIndex([]))
    assert unknown.rejected[0]["reason"] == "endpoint_on_land"
    result = leg_emissions(fixes, SHIP, MRV, ports=lambda: PortIndex([port], zones))
    [gap] = result.repairs
    assert gap["snaps"] == {"start": "UN:DEHAM"}
    assert gap["path"][0] == [9.97, 53.545]
    assert gap["path"][1] != gap["path"][0]
    assert gap["filled_km"] == pytest.approx(149.368, abs=0.1)
    assert gap["filled_km"] > gap["direct_km"]


def test_nikos_travlos_uses_network_through_narrow_channels():
    fixes = [(START, 41.07957, 2.807113, 17.6, 0),
             (START + timedelta(hours=64.4), 37.084672, 23.721952, 17.6, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    assert gap["snaps"] == {}
    assert gap["filled_km"] == pytest.approx(2000.0, abs=1)
    assert gap["filled_km"] > gap["direct_km"]


def test_same_graph_node_cannot_turn_rounding_into_a_repair():
    port = Port(port_id="UN:BEZEL", name="Zelzate", latitude=51.18, longitude=3.79,
                country_code="BE", source="WPI", geofence_radius_m=5000)
    fixes = [(START, 51.19827, 3.8015966666666667, 10, 0),
             (START + timedelta(hours=1.5), 51.153823333333335, 3.7841966666666664, 10, 0)]
    result = leg_emissions(fixes, SHIP, MRV, ports=lambda: PortIndex([port]))
    assert result.nm == leg_emissions(fixes, SHIP, MRV, 2).nm
    assert not result.repairs
    assert result.rejected[0]["reason"] == "no_path"


def test_port_far_from_the_graph_is_not_joined_across_land():
    # Barranquilla's nearest graph node is about 64 km away near Santa Marta, across land.
    port = Port(port_id="WPI:11930", name="Barranquilla", latitude=10.97, longitude=-74.758,
                country_code="CO", source="WPI")
    fixes = [(START, 11.6, -75.8, 12, 0), (START + timedelta(hours=14), 10.969, -74.758, 12, 0)]
    result = leg_emissions(fixes, SHIP, MRV, ports=lambda: PortIndex([port]))
    # Without the limit: 134 km direct drawn as 238 km through the node near Santa Marta.
    assert not result.repairs
    assert result.rejected[0]["reason"] == "unsafe_path"


def _turns(path):
    """Heading changes in degrees between consecutive legs of a GeoJSON path."""
    from math import atan2, degrees

    bearings = [degrees(atan2(q[0] - p[0], q[1] - p[1])) for p, q in zip(path, path[1:])
                if (q[0] - p[0], q[1] - p[1]) != (0, 0)]
    return [abs((b - a + 180) % 360 - 180) for a, b in zip(bearings, bearings[1:])]


def test_route_does_not_run_back_to_a_node_behind_the_ship():
    # SICILIA, Palma to Valencia, 26 December: the line passes over Ibiza. The nearest graph
    # node to the first fix lay 30 km east, behind the ship, and the route ran back to it
    # (148.6 km, a Z over open water). The fix now joins the graph part way along that edge.
    fixes = [(START, 39.025, 1.751, 18, 0), (START + timedelta(hours=4), 38.977, 0.85, 18, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    assert max(_turns(gap["path"])) < 120
    assert gap["filled_km"] < 115

@pytest.mark.parametrize("hour, a, b", [
    (11.9, (39.025, 1.751), (38.977, 0.85)),   # Palma to Valencia, 26 December
    (0.25, (38.95, 0.85), (39.128, 1.957)),     # Valencia to Palma, 26 December
])
def test_estimate_passes_ibiza_with_a_sea_margin(hour, a, b):
    # Both SICILIA gaps cross Ibiza. Earlier routes clipped its north-east tip (0.1 km of land
    # at 1.594E 39.098N) or hugged the shore; every join must now stay 0.5 km off land.
    start = START.replace(hour=0) + timedelta(hours=hour)
    fixes = [(start, *a, 18, 0), (start + timedelta(hours=4), *b, 18, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    path = gap["path"]
    for p, q in zip(path, path[1:]):
        km = _haversine_nm(p[1], p[0], q[1], q[0]) * 1.852
        assert not near_land(p, q, km, margin_km=0.45, step_km=0.05)


SICILIA_FIXES = [(datetime(2026, 12, 26, 11, 54), 39.025, 1.751),
                 (datetime(2026, 12, 26, 15, 54), 38.977, 0.85)]
OLD_Z = [[1.751, 39.025], [2.079, 39.145], [1.263, 39.242], [0.85, 38.977]]


def _leg_db(fixes, version, nm, tonnes, stored=None):
    """A database with one stored leg as an older method left it."""
    db = duckdb.connect(":memory:")
    migrate(db)
    ensure_schema(db)
    db.executemany(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, sog_knots,"
        " nav_status, source, record_kind) VALUES (?, ?, ?, ?, 18, 0, 'test', 'underway')",
        [(SHIP.mmsi, *fix) for fix in fixes],
    )
    db.execute(
        """INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,
               arrival_ts, actual_sailed_km, actual_sailed_nm, estimated_voyage_ttw_t_co2,
               ttw_kg_co2_per_nm, intensity_source, commercial_safe)
           VALUES ('a>b', ?, 'a', 'b', ?, ?, ?, ?, ?, 1, 'AIS_PHYSICS', true)""",
        [SHIP.mmsi, fixes[0][0], fixes[-1][0], nm * 1.852, nm, tonnes],
    )
    db.execute("INSERT INTO voyage_emissions (voyage_id, method_version, basis, computed_at)"
               " VALUES ('a>b', ?, 'positions', ?)", [version, START])  # fmt: skip
    for done in range(2, version + 1):
        db.execute("INSERT INTO emission_method_runs (version, started_at, finished_at)"
                   " VALUES (?, ?, ?)", [done, START, START])  # fmt: skip
    if stored:
        db.execute("INSERT INTO voyage_repairs VALUES ('a>b', true, 'sea_route_shortest', ?, 1, ?)",
                   [stored[0]["filled_km"], json.dumps(stored)])  # fmt: skip
    return db


def _state(db):
    return db.execute(
        """SELECT v.actual_sailed_nm, v.actual_sailed_km, v.estimated_voyage_ttw_t_co2,
                  e.method_version, r.repaired, r.filled_km, r.segments
           FROM voyages v JOIN voyage_emissions e USING (voyage_id)
           LEFT JOIN voyage_repairs r USING (voyage_id)"""
    ).fetchone()


def _old_stamp(fixes, path):
    from app.engines.sea_gap import utc

    km = sum(_haversine_nm(p[1], p[0], q[1], q[0]) for p, q in zip(path, path[1:])) * 1.852
    direct = _haversine_nm(fixes[0][1], fixes[0][2], fixes[1][1], fixes[1][2]) * 1.852
    return [dict(start=utc(fixes[0][0]), end=utc(fixes[1][0]), direct_km=direct, path=path,
                 method="sea_route_shortest", filled_km=km, snaps={})]


def _upgrade_from_method_3(fixes, path, raw_extra_nm=10, raw_tonnes=100.0):
    """The leg as method 3 stored it: the old estimate added to the raw distance and CO2."""
    from app.db.emission_method import _replay

    stamp = _old_stamp(fixes, path)
    points = [(*fix, 18, 0) for fix in fixes]
    base = leg_emissions(points, SHIP, None, 2)
    old = leg_emissions(points, SHIP, None, repairer=_replay(stamp))
    nm = base.nm + raw_extra_nm + (stamp[0]["filled_km"] - stamp[0]["direct_km"]) / 1.852
    return _leg_db(fixes, 3, nm, raw_tonnes * old.co2_kg / base.co2_kg, stamp), base


def _run(db):
    return apply_emission_method(lambda operation: operation(db), START + timedelta(days=9))


def test_method_4_recomputes_a_method_3_leg_once_without_counting_twice():
    run = _run
    base = leg_emissions([(*fix, 18, 0) for fix in SICILIA_FIXES], SHIP, None, 2)
    clean = _leg_db(SICILIA_FIXES, 2, base.nm + 10, 100.0)
    assert run(clean)["repaired"] == 1
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    before = _state(upgraded)
    assert before[3] == 3 and before[5] == pytest.approx(148.6, abs=0.5)
    assert run(upgraded)["repaired"] == 1
    after, expected = _state(upgraded), _state(clean)
    # Same distance, km, CO2, version and stamp as a clean run from the method 2 values.
    assert after[:3] == pytest.approx(expected[:3], rel=1e-9)
    assert after[3:6] == pytest.approx(expected[3:6]) and after[5] < 90
    assert json.loads(after[6]) == json.loads(expected[6])
    assert after[1] < before[1]
    # The voyage export reports the new estimate.
    assert db_export_km(upgraded) == pytest.approx(after[5])
    # Interrupted after the leg was written: resuming changes nothing; a finished run is a no-op.
    upgraded.execute("UPDATE emission_method_runs SET finished_at = NULL WHERE version = 4")
    assert run(upgraded)["repaired"] == 0
    assert _state(upgraded) == after
    assert run(upgraded) is None


def test_method_4_drops_an_old_estimate_it_does_not_confirm():
    # Open water: no line over land, so method 4 sees no gap. An older stamp there (built here by
    # hand) must go, and with it the estimated distance and CO2.
    fixes = [(START, 54.0, 3.0), (START + timedelta(hours=4), 54.5, 4.0)]
    detour = [[3.0, 54.0], [3.0, 54.6], [4.0, 54.5]]
    db, base = _upgrade_from_method_3(fixes, detour)
    apply_emission_method(lambda operation: operation(db), START + timedelta(days=9))
    nm, km, tonnes, version, repaired, *_ = _state(db)
    assert repaired is None and version == 4
    assert nm == pytest.approx(base.nm + 10)
    assert tonnes == pytest.approx(100.0)


def db_export_km(db):
    return db.execute(EVENTS["voyages"]).fetchone()[-1]
