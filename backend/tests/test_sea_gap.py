import json
from datetime import datetime, timedelta
from math import cos, hypot, radians

import duckdb
import pytest

from app.api.routes_voyages import _voyages
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema
from app.db.emission_method import apply_emission_method
from app.db.lake_flusher import EVENTS
from app.db.writer import apply_repairs, store_repair
from app.engines.emissions import METHOD_VERSION
from app.engines.port_calls import PortIndex, PortZone
from app.engines.sea_gap import crosses, land, near_land
from app.engines.voyages import _haversine_nm, leg_emissions
from app.schemas import Port, VesselEmissionsMRV, VesselStatic

START = datetime(2026, 12, 19, 1, 11, 48)
SHIP = VesselStatic(mmsi=477764400)
# Too long for the Kiel Canal (235 m) and too wide for the Corinth Canal (22.5 m).
LARGE = VesselStatic(mmsi=477764400, length_m=300, beam_m=48, draught_m=14)
MRV = VesselEmissionsMRV(imo=9579054, reporting_year=2024, ttw_kg_co2_per_nm=100)


def test_skagen_gap_changes_distance_emissions_and_stored_stamp():
    fixes = [
        (START, 54.041613, 8.014983, 12, 0),
        (START + timedelta(hours=73), 58.355787, 20.704868, 12, 0),
    ]
    # A ship too large for the Kiel Canal goes around Skagen.
    old = leg_emissions(fixes, LARGE, MRV, 2)
    result = leg_emissions(fixes, LARGE, MRV)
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
        assert row[:5] == (True, "sea_route_shortest", 1, True, METHOD_VERSION)
        assert row[5] == pytest.approx(row[6])
        exported = db.execute(EVENTS["voyages"]).fetchone()
        assert exported[-1] == pytest.approx(row[6])
        assert exported[-2] is True
        [listed] = _voyages(db, None, LARGE.mmsi, commercial_safe_only=True)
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


def _inside_kiel_canal(path):
    from app.engines.passages import areas

    kiel = next(area for area in areas() if area.id == "kiel_canal")
    return sum(kiel.contains(*point) for point in path)


def test_kiel_canal_transit_is_allowed():
    # Elbe mouth to Rostock in 20 h at 12 kn fits the Kiel Canal (about 290 km); the sea graph
    # has no canal and went around Skagen (about 1,010 km, 27 kn), so the gap stayed unrepaired.
    # The canal is an allowed passage area with its own route: its banks do not block it.
    fixes = [(START, 54.0, 8.45, 12, 0), (START + timedelta(hours=20), 54.25, 12.1, 12, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    assert gap["passages"] == ["kiel_canal"]
    assert gap["filled_km"] == pytest.approx(287, abs=3)
    assert _inside_kiel_canal(gap["path"]) >= 20
    # 236 m long: too long for the canal, too slow to go around Skagen in 20 h.
    long = VesselStatic(mmsi=SHIP.mmsi, length_m=236)
    result = leg_emissions(fixes, long, MRV)
    assert not result.repairs
    assert result.rejected[0]["reason"] == "ship_too_large_for_passage"
    assert result.nm == leg_emissions(fixes, long, MRV, 2).nm
    with duckdb.connect(":memory:") as db:
        migrate(db)
        store_repair(db, "a>b", result, result.nm)
        assert db.execute("SELECT repaired,gap_fill,filled_km FROM voyage_repairs").fetchone() == (
            False, "not_repaired", 0.0
        )
    # A ship that reported 25 kn on the leg could have sailed around Skagen in that time.
    fast = [(START, 54.0, 8.45, 25, 0), (START + timedelta(hours=20), 54.25, 12.1, 25, 0)]
    [around] = leg_emissions(fast, long, MRV).repairs
    assert "kiel_canal" not in around.get("passages", []) and around["filled_km"] > 900


def test_corinth_canal_is_refused_to_a_ship_too_wide_for_it():
    # Gulf of Corinth to the Saronic Gulf: 43.5 km through the canal (largest breadth 22.5 m).
    fixes = [(START, 38.0, 22.85, 12, 0), (START + timedelta(hours=5), 37.85, 23.30, 12, 0)]
    for ship in (SHIP, VesselStatic(mmsi=SHIP.mmsi, length_m=120, beam_m=18, draught_m=6)):
        [gap] = leg_emissions(fixes, ship, MRV).repairs
        assert gap["passages"] == ["corinth_canal"]
        assert gap["filled_km"] == pytest.approx(43.5, abs=0.5)
    for wide in (LARGE, VesselStatic(mmsi=SHIP.mmsi, beam_m=23), VesselStatic(mmsi=SHIP.mmsi,
                                                                              draught_m=7)):
        result = leg_emissions(fixes, wide, MRV)
        assert not result.repairs
        assert result.rejected[0]["reason"] == "ship_too_large_for_passage"


def test_an_interior_edge_that_clips_ibiza_is_avoided():
    # North-east of Ibiza to south of it. The shortest graph path used the edge from 2.079E
    # 39.145N to 1.407E 38.794N, trusted as an interior edge although it passes Ibiza's
    # north-east cape within 0.5 km. Every edge is now checked; the route goes round the island.
    fixes = [(START, 39.25, 2.0, 15, 0), (START + timedelta(hours=6), 38.70, 1.35, 15, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    path = gap["path"]
    assert [2.078846, 39.144631] not in path or [1.4071, 38.794] not in path
    for p, q in zip(path, path[1:]):
        km = _haversine_nm(p[1], p[0], q[1], q[0]) * 1.852
        assert not near_land(p, q, km, margin_km=0.45, step_km=0.05)
    assert "passages" not in gap


def test_a_route_with_no_way_round_the_land_is_not_repaired(monkeypatch):
    from app.engines import sea_gap

    # Every graph edge over land: nothing is left to route through.
    monkeypatch.setattr(sea_gap, "edge_verdict", lambda u, v: (True, frozenset()))
    monkeypatch.setattr(sea_gap, "add_detour", lambda u, v: None)
    fixes = [(START, 41.07957, 2.807113, 17.6, 0),
             (START + timedelta(hours=64.4), 37.084672, 23.721952, 17.6, 0)]
    result = leg_emissions(fixes, SHIP, MRV)
    assert not result.repairs
    assert result.rejected[0]["reason"] == "route_crosses_land"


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
        assert t > 100 and previous == 100 and version == METHOD_VERSION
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
    # The fix joins the graph further down the river: the Elbe is an allowed passage area.
    assert gap["filled_km"] == pytest.approx(149.131, abs=0.1)
    assert gap["filled_km"] > gap["direct_km"]


def test_nikos_travlos_uses_network_through_narrow_channels():
    fixes = [(START, 41.07957, 2.807113, 17.6, 0),
             (START + timedelta(hours=64.4), 37.084672, 23.721952, 17.6, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    assert gap["snaps"] == {}
    # The graph edge past Cape Malea comes within 0.5 km of land: a waypoint 1 to 30 km beside
    # it takes the route clear (2,000 km before).
    assert gap["filled_km"] == pytest.approx(2003.8, abs=1)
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


def _leg_db(fixes, version, nm, tonnes, stored=None, basis="positions", previous=None):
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
    db.execute("INSERT INTO voyage_emissions (voyage_id, method_version, basis, previous_t_co2,"
               " sea_kg, computed_at) VALUES ('a>b', ?, ?, ?, ?, ?)",
               [version, basis, previous, tonnes * 1000, START])  # fmt: skip
    for done in range(2, version + 1):
        db.execute("INSERT INTO emission_method_runs (version, started_at, finished_at)"
                   " VALUES (?, ?, ?)", [done, START, START])  # fmt: skip
    if stored:
        repaired = any("path" in g for g in stored)
        db.execute("INSERT INTO voyage_repairs VALUES ('a>b', ?, ?, ?, 1, ?)",
                   [repaired, "sea_route_shortest" if repaired else "not_repaired",
                    sum(g["filled_km"] for g in stored), json.dumps(stored)])  # fmt: skip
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


def _upgrade_from_method_3(fixes, path, raw_extra_nm=10, raw_tonnes=100.0, basis="positions"):
    """The leg as method 3 stored it: the old estimate added to the raw distance and CO2.

    ``positions``: repaired by the method 3 run, which kept the value before it. ``assembled``:
    built under method 3 by the writer, its CO2 straight from the positions."""
    from app.engines.voyages import segment_kg

    stamp = _old_stamp(fixes, path)
    points = [(*fix, 18, 0) for fix in fixes]
    base = leg_emissions(points, SHIP, None, 2)
    hours = (fixes[1][0] - fixes[0][0]).total_seconds() / 3600
    extra = (segment_kg(SHIP, None, 3, 18, 0, stamp[0]["filled_km"] / 1.852, hours)[1]
             - segment_kg(SHIP, None, 3, 18, 0, stamp[0]["direct_km"] / 1.852, hours)[1])
    added_nm = (stamp[0]["filled_km"] - stamp[0]["direct_km"]) / 1.852
    if basis == "positions":
        nm = base.nm + raw_extra_nm + added_nm
        tonnes = raw_tonnes * (base.co2_kg + extra) / base.co2_kg
        return _leg_db(fixes, 3, nm, tonnes, stamp, previous=raw_tonnes), base
    db = _leg_db(fixes, 3, base.nm + added_nm, (base.co2_kg + extra) / 1000, stamp, "assembled")
    return db, base


def _run(db, lake=None):
    return apply_emission_method(lambda operation: operation(db), START + timedelta(days=9),
                                 lake=lake)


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
    upgraded.execute("UPDATE emission_method_runs SET finished_at = NULL WHERE version = ?",
                     [METHOD_VERSION])
    resumed = run(upgraded)
    # The summary adds up the attempts: the leg counted once, nothing repaired again.
    assert (resumed["repaired"], resumed["attempts"]) == (1, 2)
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
    assert repaired is None and version == METHOD_VERSION
    assert nm == pytest.approx(base.nm + 10)
    assert tonnes == pytest.approx(100.0)


def db_export_km(db):
    return db.execute(EVENTS["voyages"]).fetchone()[-1]


# --- review findings on method 4 --------------------------------------------------------------

LAKE = "r2://test-lake"  # read through a stubbed track_read only
MIDPOINT = (datetime(2026, 12, 26, 13, 54), 39.14, 1.30)  # a real position north of Ibiza


def _approximate(upgraded):
    """The unrepaired values of a method 3 writer leg: its stored intensity, no positions."""
    nm, km, tonnes, *_ , segments = _state(upgraded)
    [gap] = json.loads(segments)
    nm0 = nm - (gap["filled_km"] - gap["direct_km"]) / 1.852
    return nm0, tonnes * nm0 / nm


@pytest.mark.parametrize("basis", ["positions", "assembled"])
def test_a_gap_that_gained_a_real_position_is_taken_back_from_its_stamp(basis):
    # Finding 1: Silver gained a real position inside the old gap. Detecting the gap again misses
    # it; the stored values alone must take the old estimate back, distance and CO2.
    upgraded, base = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis=basis)
    nm0, t0 = _approximate(upgraded)
    upgraded.execute("INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude,"
                     " sog_knots, nav_status, source, record_kind)"
                     " VALUES (?, ?, ?, ?, 18, 0, 't', 'underway')", [SHIP.mmsi, *MIDPOINT])
    three = sorted([*SICILIA_FIXES, MIDPOINT])
    points = [(*fix, 18, 0) for fix in three]
    raw, new = leg_emissions(points, SHIP, None, 2), leg_emissions(points, SHIP, None)
    summary = _run(upgraded)
    nm, km, tonnes, version, *_ = _state(upgraded)
    if basis == "positions":
        clean = _leg_db(three, 2, base.nm + 10, 100.0)
        _run(clean)
        assert _state(upgraded)[:5] == pytest.approx(_state(clean)[:5], rel=1e-9)
    else:
        # Built by the writer under method 3: no value before it was kept, so the estimate goes
        # back at the leg's stored intensity, whatever the positions say now.
        assert list(summary["outcomes"]) == ["repaired_approximate"]
        assert nm == pytest.approx(nm0 + (new.nm - raw.nm))
        assert tonnes == pytest.approx(t0 * new.co2_kg / raw.co2_kg)
    assert version == METHOD_VERSION and tonnes > 0


def test_a_leg_without_positions_is_rolled_back_to_its_unrepaired_values():
    # Finding 2: the positions are gone. The leg may not keep its estimate for good.
    upgraded, base = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    upgraded.execute("DELETE FROM silver_ais_positions WHERE mmsi = ?", [SHIP.mmsi])
    upgraded.execute("INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, source,"
                     " record_kind) VALUES (1, ?, 0, 0, 't', 'underway'), (1, ?, 0, 0, 't', 'u')",
                     [SICILIA_FIXES[0][0], SICILIA_FIXES[1][0]])  # fmt: skip
    summary = _run(upgraded)
    nm, km, tonnes, version, repaired, *_ = _state(upgraded)
    assert repaired is None and version == METHOD_VERSION
    assert nm == pytest.approx(base.nm + 10) and tonnes == pytest.approx(100.0)
    assert summary["outcomes"] == {"rolled_back_exact": 1}


def test_a_leg_whose_values_do_not_change_still_moves_to_the_new_version():
    # Finding 5: a stamped leg that comes out the same was counted as migrated but stayed on 3.
    fixes = [(START, 53.545, 9.97), (START + timedelta(hours=4), 53.87, 8.70)]
    [gap] = leg_emissions([(*f, 18, 0) for f in fixes], SHIP, None).rejected
    base = leg_emissions([(*f, 18, 0) for f in fixes], SHIP, None, 2)
    db = _leg_db(fixes, 3, base.nm, 50.0, [gap], "assembled")
    _run(db)
    nm, km, tonnes, version, repaired, *_ = _state(db)
    assert (nm, tonnes, version, repaired) == (pytest.approx(base.nm), 50.0, METHOD_VERSION, False)


def test_a_snapped_join_that_crosses_land_beyond_the_port_is_rejected(monkeypatch):
    # Finding 4: a port fix whose join to the graph is not clear beyond the port itself was
    # accepted unchecked up to 30 km.
    from app.engines import sea_gap

    port = Port(port_id="UN:DEHAM", name="Hamburg", latitude=53.545, longitude=9.97,
                country_code="DE", source="WPI")
    fixes = [(START, 53.545, 9.97, 12, 0), (START + timedelta(hours=12), 54, 8, 12, 0)]
    monkeypatch.setattr(sea_gap, "PORT_KM", 0.5)
    result = leg_emissions(fixes, SHIP, MRV, ports=lambda: PortIndex([port]))
    assert not result.repairs and result.rejected[0]["reason"] == "unsafe_path"


def test_pull_stays_within_its_reach_inside_a_long_edge():
    # Finding 6: a 667 km edge was taken whole although the reach is 300 km.
    from app.engines.sea_gap import pull

    line = [[0.0, 0.0], [6.0, 0.0], [7.0, 0.0]]
    rest = pull([0.0, 0.1], line, lambda p, q: True, _haversine_nm, reach_km=300)
    assert _haversine_nm(0, 0, rest[0][1], rest[0][0]) * 1.852 <= 300


class _Islet:
    """A fake land mask: a 100 m islet."""

    def __init__(self, lon, lat):
        self.lon, self.lat = lon, lat

    def contains(self, lon, lat):
        return _haversine_nm(lat, lon, self.lat, self.lon) * 1.852 < 0.1


@pytest.mark.parametrize("along_km, side_km", [(0.8, 0.25), (2.0, 0.25)])
def test_clearance_checks_the_whole_margin_also_near_the_ends(monkeypatch, along_km, side_km):
    # Finding 7: only the line and the full margin were sampled, and not in the first kilometre.
    from app.engines import sea_gap

    deg = 1 / 111.2
    monkeypatch.setattr(sea_gap, "land", lambda: _Islet(along_km * deg, side_km * deg))
    assert sea_gap.near_land([0.0, 0.0], [10 * deg, 0.0], 10)


def test_an_estimate_may_not_run_over_the_real_track_next_to_it():
    # Finding 8: the method 3 route ran back east over the real track before the gap.
    from app.engines.sea_gap import overlaps

    before = [[2.4, 39.35], [2.1, 39.2], [1.9, 39.11], [1.751, 39.025]]
    assert overlaps(OLD_Z, (before, [[0.85, 38.977]]), _haversine_nm)
    fixed = [[1.751, 39.025], [1.541, 39.129], [0.85, 38.977]]
    assert not overlaps(fixed, (before, [[0.85, 38.977]]), _haversine_nm)


def test_a_stamped_leg_beyond_silver_is_recomputed_from_its_own_positions():
    # Finding 2: a leg the writer built and repaired after the last Silver run has no Silver
    # positions yet; it is recomputed from the hot buffer, as the writer read it, not dropped.
    upgraded, base = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    nm0, t0 = _approximate(upgraded)
    upgraded.execute("DELETE FROM silver_ais_positions")
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *fix) for fix in SICILIA_FIXES],
    )
    points = [(*fix, 18, 0) for fix in SICILIA_FIXES]
    raw, new = leg_emissions(points, SHIP, None, 2), leg_emissions(points, SHIP, None)
    summary = _run(upgraded)
    assert summary["outcomes"] == {"repaired_approximate": 1}
    nm, km, tonnes, version, repaired, filled, _ = _state(upgraded)
    assert (version, repaired) == (METHOD_VERSION, True)
    assert filled == pytest.approx(new.repairs[0]["filled_km"])
    assert nm == pytest.approx(nm0 + (new.nm - raw.nm))
    assert tonnes == pytest.approx(t0 * new.co2_kg / raw.co2_kg)


def test_another_gaps_straight_line_is_not_real_track():
    # The outbound passage of a round trip was a gap too; its straight line lies where the
    # return estimate runs. Only positions less than an hour apart count as real track.
    out = [(START, 33.946, 130.103, 15, 0), (START + timedelta(hours=8), 35.036, 129.192, 15, 0)]
    port = [(START + timedelta(hours=8, minutes=20 * k), 35.085, 129.098, 15, 0) for k in (1, 2)]
    back = [(START + timedelta(hours=18), 33.929, 130.104, 15, 0)]
    result = leg_emissions(out + port + back, SHIP, MRV)
    assert len(result.repairs) == 2 and not result.rejected


def test_a_rejected_only_stamp_beyond_silver_moves_to_the_new_version():
    fixes = [(START, 53.545, 9.97), (START + timedelta(hours=4), 53.87, 8.70)]
    [gap] = leg_emissions([(*f, 18, 0) for f in fixes], SHIP, None).rejected
    base = leg_emissions([(*f, 18, 0) for f in fixes], SHIP, None, 2)
    db = _leg_db(fixes, 3, base.nm, 50.0, [gap], "assembled")
    db.execute("DELETE FROM silver_ais_positions")
    _run(db)
    assert _state(db)[3:5] == (METHOD_VERSION, False)


# --- second review of method 4 ----------------------------------------------------------------


@pytest.mark.parametrize("speed", [18, 1])
def test_the_rollback_does_not_depend_on_positions_read_again(speed):
    # Critical 1: with the Silver speed cleaned from 18 to 1 kn the rollback wrote -1.2 t. The
    # unrepaired values now come from stored values only, and CO2 stays positive.
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    nm0, t0 = _approximate(upgraded)
    upgraded.execute("UPDATE silver_ais_positions SET sog_knots = ?", [speed])
    summary = _run(upgraded)
    nm, km, tonnes, *_ = _state(upgraded)
    assert tonnes > 0 and nm >= nm0 and tonnes >= t0
    assert summary["refused"] == {} and summary["invalid"] == []


def test_a_leg_that_cannot_reconcile_is_left_as_it_is():
    from app.db.emission_method import reconciles

    leg = {"actual_sailed_nm": 100.0, "estimated_voyage_ttw_t_co2": 10.0}
    gap = {"filled_km": 30.0, "direct_km": 20.0, "extra_t": 1.0}
    assert reconciles(leg, 90.0, 9.0, 90.0 + 10 / 1.852, 10.0, [gap]) is None
    assert reconciles(leg, 90.0, -1.0, 95.0, 1.0, [gap]) == "not_positive"
    assert reconciles(leg, 90.0, 11.0, 95.0, 12.0, [gap]) == "unrepaired_above_stored"
    assert reconciles(leg, 90.0, 9.0, 95.0, 10.0, [{**gap, "extra_t": -0.1}]) == "negative_estimate"
    assert reconciles(leg, 90.0, 9.0, 90.0 + 10 / 1.852, 10.5, [gap]) == "co2_does_not_reconcile"
    # A stored value before method 3 above the stored leg: refused, the leg keeps method 3.
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    upgraded.execute("UPDATE voyage_emissions SET previous_t_co2 = 1e6")
    before = _state(upgraded)
    summary = _run(upgraded)
    assert summary["refused"] == {"a>b": "unrepaired_above_stored"}
    assert _state(upgraded) == before


def test_an_unreadable_archive_leaves_the_leg_for_a_retry(monkeypatch):
    # High 2: a failed archive read was stored as a finished approximate rollback.
    from app.db import emission_method

    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    upgraded.execute("DELETE FROM silver_ais_positions")
    before = _state(upgraded)

    def unreadable(*_):
        raise duckdb.IOException("archive unavailable")

    monkeypatch.setattr(emission_method, "track_read", unreadable)
    first = _run(upgraded, LAKE)
    assert first["retry"] == {"a>b": 1} and _state(upgraded) == before
    assert upgraded.execute("SELECT finished_at FROM emission_method_runs WHERE version = ?",
                            [METHOD_VERSION]).fetchone()[0] is None  # fmt: skip
    monkeypatch.setattr(emission_method, "track_read", lambda *_: ([], True, False))
    assert _run(upgraded, LAKE)["retry"] == {"a>b": 2}
    monkeypatch.undo()
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')", [(SHIP.mmsi, *f) for f in SICILIA_FIXES])
    done = _run(upgraded, LAKE)
    assert done["retry"] == {} and done["outcomes"] == {"repaired_approximate": 1}
    assert _state(upgraded)[3] == METHOD_VERSION and _run(upgraded, LAKE) is None


def test_hot_positions_count_when_silver_spans_the_leg_through_other_ships():
    # High 2: another ship's Silver covered the leg's time, so this ship's hot positions were
    # ignored and the leg rolled back.
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    upgraded.execute("UPDATE silver_ais_positions SET mmsi = 211000001")
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')", [(SHIP.mmsi, *f) for f in SICILIA_FIXES])
    summary = _run(upgraded)
    assert summary["outcomes"] == {"repaired_approximate": 1}
    assert _state(upgraded)[4] is True


def test_a_join_may_not_run_back_over_the_ships_own_recent_fix():
    # High 3: an earlier fix, minutes before the gap, lay 6 % along the first join.
    from app.engines.sea_gap import overlaps

    a, n1, b = [1.751, 39.025], [1.541, 39.129], [0.85, 38.977]
    ahead = [a[0] + 0.06 * (n1[0] - a[0]), a[1] + 0.06 * (n1[1] - a[1])]
    behind = [a[0] - 0.06 * (n1[0] - a[0]), a[1] - 0.06 * (n1[1] - a[1])]
    assert overlaps([a, n1, b], ([ahead, a], [b]), _haversine_nm)
    assert not overlaps([a, n1, b], ([behind, a], [b]), _haversine_nm)


def test_clearance_finds_an_islet_on_the_line_between_samples(monkeypatch):
    # Medium 4: an islet 100 m across centred on the line at 2.125 km fell between samples.
    from app.engines import sea_gap

    deg = 1 / 111.2
    monkeypatch.setattr(sea_gap, "land", lambda: _Islet(2.125 * deg, 0.0))
    assert sea_gap.near_land([0.0, 0.0], [10 * deg, 0.0], 10, margin_km=0.0)


def test_without_a_lake_a_leg_older_than_the_hot_buffer_waits():
    # The hot buffer no longer holds the start of the leg and there is no lake to read it from:
    # recomputing from the rest would be wrong, so the leg waits.
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    upgraded.execute("DELETE FROM silver_ais_positions")
    upgraded.execute(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')", [SHIP.mmsi, *SICILIA_FIXES[1]])
    before = _state(upgraded)
    assert _run(upgraded)["retry"] == {"a>b": 1} and _state(upgraded) == before


# --- third review of method 4 -----------------------------------------------------------------


def test_an_estimate_longer_than_the_leg_is_disclosed_not_stored():
    # High 2: 83.56 km estimated on a 42.56 km leg. The stored distance contradicts the
    # positions: the gap is disclosed, the leg keeps its unrepaired values.
    db = _leg_db(SICILIA_FIXES, 2, 20.0, 100.0)
    summary = _run(db)
    nm, km, tonnes, version, repaired, filled, segments = _state(db)
    assert (nm, tonnes, version, repaired, filled) == (20.0, 100.0, METHOD_VERSION, False, 0)
    assert json.loads(segments)[0]["reason"] == "inconsistent_history"
    assert summary["invalid"] == [] and summary["refused"] == {}


def test_silver_counts_only_when_it_covers_the_whole_leg():
    # High 3: five minutes of Silver stood for a four-hour leg whose hot positions reach both
    # ends, and the repair was erased.
    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    start = SICILIA_FIXES[0][0]
    five = (start + timedelta(minutes=5), 39.03, 1.74)
    upgraded.execute("DELETE FROM silver_ais_positions")
    upgraded.executemany(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status,"
        " source, record_kind) VALUES (?, ?, ?, ?, 18, 0, 't', 'underway')",
        [(SHIP.mmsi, *SICILIA_FIXES[0]), (SHIP.mmsi, *five),
         (211000001, start + timedelta(hours=6), 0.0, 0.0)])  # another ship spans the leg
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *f) for f in (SICILIA_FIXES[0], five, SICILIA_FIXES[1])])
    _run(upgraded)
    assert _state(upgraded)[4] is True


def test_retry_attempts_add_up_in_the_summary(monkeypatch):
    # Medium 4: each retry replaced the summary of the attempts before it.
    from app.db import emission_method

    db, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    other = 211000002
    db.execute("INSERT INTO voyages SELECT * REPLACE ('c>d' AS voyage_id, ? AS mmsi) FROM voyages",
               [other])  # fmt: skip
    db.execute("INSERT INTO voyage_emissions SELECT * REPLACE ('c>d' AS voyage_id,"
               " 'assembled' AS basis, NULL AS previous_t_co2) FROM voyage_emissions")
    db.execute("INSERT INTO voyage_repairs"
               " SELECT * REPLACE ('c>d' AS voyage_id) FROM voyage_repairs")
    real = emission_method.track_read

    def flaky(db_, mmsi, *rest):
        if mmsi == other:
            raise duckdb.IOException("archive unavailable")
        return real(db_, mmsi, *rest)

    monkeypatch.setattr(emission_method, "track_read", flaky)
    first = _run(db, LAKE)
    assert first["retry"] == {"c>d": 1} and first["outcomes"] == {"repaired_exact": 1}
    monkeypatch.undo()
    db.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')", [(other, *f) for f in SICILIA_FIXES])
    second = _run(db, LAKE)
    assert second["retry"] == {} and second["attempts"] == 2
    assert second["outcomes"] == {"repaired_exact": 1, "repaired_approximate": 1}
    assert second["repaired"] == 2


def test_clearance_finds_an_islet_beside_the_line_within_the_margin(monkeypatch):
    # Medium 5: an islet 100 m across, 125 m off the line, fell between the sampled lines.
    from app.engines import sea_gap

    deg = 1 / 111.2
    monkeypatch.setattr(sea_gap, "land", lambda: _Islet(5 * deg, 0.125 * deg))
    assert sea_gap.near_land([0.0, 0.0], [10 * deg, 0.0], 10)


# --- fourth review of method 4 ----------------------------------------------------------------


def test_an_archive_error_is_a_retry_even_when_silver_covers_the_hot_positions(monkeypatch):
    # High 2: after an archive read error, five minutes of Silver were taken for a four-hour
    # leg and its repair erased.
    from app.db import emission_method

    upgraded, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    start = SICILIA_FIXES[0][0]
    five = (start + timedelta(minutes=5), 39.03, 1.74)
    upgraded.execute("DELETE FROM silver_ais_positions")
    upgraded.executemany(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status,"
        " source, record_kind) VALUES (?, ?, ?, ?, 18, 0, 't', 'underway')",
        [(SHIP.mmsi, *SICILIA_FIXES[0]), (SHIP.mmsi, *five),
         (211000001, start + timedelta(hours=6), 0.0, 0.0)])
    real = emission_method.track_read

    def broken_archive(db, mmsi, a, b, lake):
        points, safe, _ = real(db, mmsi, a, b, lake)
        return points, safe, False  # the lake read failed

    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *f) for f in (SICILIA_FIXES[0], five)])
    monkeypatch.setattr(emission_method, "track_read", broken_archive)
    before = _state(upgraded)
    assert _run(upgraded, LAKE)["retry"] == {"a>b": 1} and _state(upgraded) == before


def test_a_real_hot_position_inside_a_silver_gap_counts():
    # High 2: Silver covered both ends; the hot buffer held a real position inside the gap. It
    # was ignored and the leg charged the estimate across it.
    upgraded, base = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *f) for f in sorted([*SICILIA_FIXES, MIDPOINT])])
    three = sorted([*SICILIA_FIXES, MIDPOINT])
    clean = _leg_db(three, 2, base.nm + 10, 100.0)
    _run(clean)
    _run(upgraded)
    assert _state(upgraded)[:5] == pytest.approx(_state(clean)[:5], rel=1e-9)


def test_a_glitch_in_the_hot_buffer_is_not_merged():
    upgraded, base = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z)
    glitch = (SICILIA_FIXES[0][0] + timedelta(hours=2), 45.0, 10.0)  # 600 km off in two hours
    upgraded.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *f) for f in sorted([*SICILIA_FIXES, glitch])])
    clean = _leg_db(SICILIA_FIXES, 2, base.nm + 10, 100.0)
    _run(clean)
    _run(upgraded)
    assert _state(upgraded)[:5] == pytest.approx(_state(clean)[:5], rel=1e-9)


# --- fifth review of method 4 -----------------------------------------------------------------


def _three_stamped_legs():
    """Leg a>b and two copies on other ships, all stamped by method 3, none with Silver."""
    db, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    db.execute("DELETE FROM silver_ais_positions")
    for key, mmsi in (("c>d", 211000003), ("e>f", 211000004)):
        db.execute("INSERT INTO voyages SELECT * REPLACE (? AS voyage_id, ? AS mmsi)"
                   " FROM voyages WHERE voyage_id = 'a>b'", [key, mmsi])  # fmt: skip
        db.execute("INSERT INTO voyage_emissions SELECT * REPLACE (? AS voyage_id)"
                   " FROM voyage_emissions WHERE voyage_id = 'a>b'", [key])  # fmt: skip
        db.execute("INSERT INTO voyage_repairs SELECT * REPLACE (? AS voyage_id)"
                   " FROM voyage_repairs WHERE voyage_id = 'a>b'", [key])  # fmt: skip
    return db


def test_a_run_with_any_mix_of_failures_always_finishes(monkeypatch):
    # A lake row failing validation, an IO error and a partial read: each leg counts its
    # attempts and is abandoned at the limit, kept on method 3 and disclosed; the run finishes.
    from app.db import analytics, emission_method
    from app.schemas import AISPosition

    db = _three_stamped_legs()
    before = db.execute("SELECT voyage_id, actual_sailed_nm, estimated_voyage_ttw_t_co2"
                        " FROM voyages ORDER BY 1").fetchall()  # fmt: skip

    def failing(db_, mmsi, *_):
        if mmsi == SHIP.mmsi:
            AISPosition(mmsi=mmsi, ts=START, latitude=91, longitude=0, source="t")
        if mmsi == 211000003:
            raise duckdb.IOException("archive unavailable")
        return [], True, False

    monkeypatch.setattr(emission_method, "track_read", failing)
    for attempt in range(1, emission_method.MAX_ATTEMPTS + 1):
        summary = _run(db, LAKE)
        finished = db.execute("SELECT finished_at FROM emission_method_runs WHERE version = ?",
                              [METHOD_VERSION]).fetchone()[0]  # fmt: skip
        assert (finished is not None) == (attempt == emission_method.MAX_ATTEMPTS)
    assert summary["abandoned"] == ["a>b", "c>d", "e>f"] and summary["retry"] == {}
    assert summary["attempts"] == emission_method.MAX_ATTEMPTS
    assert db.execute("SELECT voyage_id, actual_sailed_nm, estimated_voyage_ttw_t_co2"
                      " FROM voyages ORDER BY 1").fetchall() == before  # fmt: skip
    assert analytics.method_state(db)["legs_on_previous_method"] == 3
    assert _run(db, LAKE) is None


def test_a_leg_waiting_for_a_missing_lake_ends_abandoned():
    from app.db import emission_method

    db, _ = _upgrade_from_method_3(SICILIA_FIXES, OLD_Z, basis="assembled")
    db.execute("DELETE FROM silver_ais_positions")
    db.execute(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')", [SHIP.mmsi, *SICILIA_FIXES[1]])
    for _ in range(emission_method.MAX_ATTEMPTS):
        summary = _run(db)
    assert summary["abandoned"] == ["a>b"]
    assert db.execute("SELECT finished_at FROM emission_method_runs WHERE version = ?",
                      [METHOD_VERSION]).fetchone()[0] is not None  # fmt: skip


def test_a_real_hot_position_counts_on_an_unstamped_leg_too():
    # The same real midpoint, on a leg no method had repaired yet, was ignored.
    base = leg_emissions([(*f, 18, 0) for f in SICILIA_FIXES], SHIP, None, 2)
    leg = _leg_db(SICILIA_FIXES, 2, base.nm + 10, 100.0)
    leg.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status, source)"
        " VALUES (?, ?, ?, ?, 18, 0, 'digitraffic')",
        [(SHIP.mmsi, *f) for f in sorted([*SICILIA_FIXES, MIDPOINT])])
    clean = _leg_db(sorted([*SICILIA_FIXES, MIDPOINT]), 2, base.nm + 10, 100.0)
    _run(leg)
    _run(clean)
    assert _state(leg)[:5] == pytest.approx(_state(clean)[:5], rel=1e-9)


def test_an_edge_near_an_islet_is_bent_beside_it_not_dropped_for_a_long_way_round():
    # Singapore Strait to Colombo, 20 to 24 December. Dropping the graph edge north of Sumatra
    # that passes an islet within 0.5 km sent the route 666 km round; a waypoint beside the
    # edge keeps it clear at about the same length.
    fixes = [(datetime(2026, 12, 20, 15, 11, 26), 1.92555, 102.28629, 17.5, 0),
             (datetime(2026, 12, 24, 18, 27, 11), 6.94618, 79.82902, 17.5, 0)]
    [gap] = leg_emissions(fixes, SHIP, MRV).repairs
    assert gap["filled_km"] == pytest.approx(2763.3, abs=3)
    path = gap["path"]
    for p, q in zip(path, path[1:]):
        km = _haversine_nm(p[1], p[0], q[1], q[0]) * 1.852
        assert not near_land(p, q, km, margin_km=0.45, step_km=0.05)
    # Between the two joins to the fixes, the whole margin, vertices included.
    for p, q in zip(path[1:-1], path[2:-1]):
        km = _haversine_nm(p[1], p[0], q[1], q[0]) * 1.852
        assert _off_land_everywhere(p, q, km, margin_km=0.48, step_km=0.1)


def test_a_link_across_the_antimeridian_is_no_corridor_of_an_allowed_area():
    # The graph's seam links (180 to -180 E) passed every box's longitude test, so Suez, the
    # Dardanelles, Sabine-Neches and the Mississippi each exempted a band round the globe: a
    # 24-hour gap from 32.21E 30N to 32.5E 29.7N was drawn 33 km inland across Egypt.
    import searoute

    from app.engines.passages import areas

    for area in areas():
        assert all(abs(p[0] - q[0]) <= 180 for p, q in area.segments), area.id
    canal = [(u, v) for u, v, data in searoute.setup_M("networkx").edges(data=True)
             if data.get("passage") == "suez"]  # fmt: skip

    def off_canal_km(x, y):
        kx = 111.2 * cos(radians(y))
        best = 1e9
        for (ax, ay), (bx, by) in canal:
            dx, dy, px, py = (bx - ax) * kx, (by - ay) * 111.2, (x - ax) * kx, (y - ay) * 111.2
            t = max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy or 1.0)))
            best = min(best, hypot(px - t * dx, py - t * dy))
        return best

    fixes = [(START, 30.0, 32.21, 12, 0), (START + timedelta(hours=24), 29.7, 32.5, 12, 0)]
    for gap in leg_emissions(fixes, SHIP, MRV).repairs:
        path = gap["path"]
        for p, q in zip(path, path[1:]):
            for i in range(1, 200):
                x, y = p[0] + (q[0] - p[0]) * i / 200, p[1] + (q[1] - p[1]) * i / 200
                if land().contains(x, y):
                    assert off_canal_km(x, y) <= 2.0, (x, y)


def _off_land_everywhere(p, q, km, margin_km=0.5, step_km=0.05):
    """Land on or within ``margin_km`` of a straight edge, its two ends included, checked on a
    grid independent of the code under test (no narrowing towards either end)."""
    from math import ceil, pi, sin

    kx = 111.2 * cos(radians((p[1] + q[1]) / 2))
    steps = max(1, ceil(km / step_km))
    rings = max(1, ceil(margin_km / step_km))
    for i in range(steps + 1):
        x, y = p[0] + (q[0] - p[0]) * i / steps, p[1] + (q[1] - p[1]) * i / steps
        for r in range(rings + 1):
            radius = margin_km * r / rings
            turns = max(1, ceil(2 * pi * radius / step_km))
            for k in range(turns):
                a = 2 * pi * k / turns
                if land().contains(x + radius * cos(a) / kx, y + radius * sin(a) / 111.2):
                    return False
    return True


def test_interior_edges_keep_the_full_margin_also_at_their_vertices():
    # The margin narrowed towards every vertex, so both graph edges at 120.153E 22.964N (off
    # Tainan) were accepted 210 m from GSHHG land; the text promises 0.5 km.
    from app.engines.sea_gap import _edge, edge_verdict

    node = (120.153351, 22.964479)
    for other in ((120, 23.009311), (120.140991, 22.702108)):
        km = _haversine_nm(node[1], node[0], other[1], other[0]) * 1.852
        assert not _off_land_everywhere(node, other, km)
        assert edge_verdict(*_edge(node, other))[0]


def test_land_491_m_from_an_edge_between_samples_is_found():
    # Stored method 5 edge off Donegal: a 5 m scan finds GSHHG land at 8.289244W 55.156686N,
    # 491 m from it, between the 100 m samples, so the edge was accepted inside the margin.
    from app.engines.sea_gap import _km, edge_verdict

    a, b = (-8.306471, 55.154068), (-8.179763, 55.216103)
    point = (-8.289243891, 55.156685583)
    assert land().contains(*point)
    kx = 111.2 * cos(radians(point[1]))
    ex, ey = (b[0] - a[0]) * kx, (b[1] - a[1]) * 111.2
    px, py = (point[0] - a[0]) * kx, (point[1] - a[1]) * 111.2
    t = (px * ex + py * ey) / (ex * ex + ey * ey)
    assert 0 < t < 1 and hypot(px - t * ex, py - t * ey) < 0.5
    assert edge_verdict(a, b)[0]
    assert sea_gap_land_check(a, b, _km(a, b))


def sea_gap_land_check(a, b, km):
    from app.engines.sea_gap import land_check

    return land_check(list(a), list(b), km)[0]


class _Speck:
    """A fake land mask: one islet 20 m across, with the raster attributes of none."""

    def __init__(self, lon, lat):
        self.lon, self.lat = lon, lat

    def contains(self, lon, lat):
        return _haversine_nm(lat, lon, self.lat, self.lon) * 1.852 < 0.01


@pytest.mark.parametrize("along_km, side_km", [
    (0.037, 0.493), (3.351, -0.497), (7.77, 0.4999), (10.3, 0.2), (-0.31, 0.38), (5.005, 0.0)])
def test_an_islet_20_m_across_anywhere_within_the_margin_blocks_an_edge(monkeypatch, along_km,
                                                                       side_km):
    # The scan is a 10 m grid out to the margin plus half its diagonal: no feature wider than the
    # grid can hide within 0.5 km of an edge or round its ends.
    from app.engines import sea_gap

    deg = 1 / 111.2
    monkeypatch.setattr(sea_gap, "land", lambda: _Speck(along_km * deg, side_km * deg))
    assert sea_gap.land_check([0.0, 0.0], [10 * deg, 0.0], 10)[0]
    # Beyond the margin it is no obstacle.
    monkeypatch.setattr(sea_gap, "land", lambda: _Speck(along_km * deg, 0.53 * deg))
    assert not sea_gap.land_check([0.0, 0.0], [10 * deg, 0.0], 10)[0]


def test_the_kiel_canal_line_comes_from_openstreetmap_and_credits_it():
    from app.engines.passages import document

    [kiel] = [area for area in document()["areas"] if area["id"] == "kiel_canal"]
    assert "OpenStreetMap" in kiel["line_source"]
    assert kiel["line_attribution"].startswith("© OpenStreetMap contributors")
    assert "open waters" not in json.dumps(document()).lower()


def test_a_cape_tip_thinner_than_any_scan_grid_is_found():
    # A stored method 5 join from a fix off Port Said passed the 10 m scan: unexempt GSHHG coast
    # comes within 499.0 m of it at a tip of land too thin for the grid. The boundary itself is
    # tested now, so no land closer than the margin is missed.
    from app.engines import coastline
    from app.engines.passages import areas_at
    from app.engines.sea_gap import _km, _nearness, land_check

    fix, node = [32.356885, 31.224718333333332], [32.06111211494253, 31.714162551724137]
    xs, ys = coastline.samples(fix, node, 0.6)
    gap, margin = _nearness(fix, node, xs, ys, 0.5, "start")
    close = gap <= margin
    outside = [area is None for area in areas_at(xs[close], ys[close])]
    assert any(outside) and 0.498 < min(g for g, o in zip(gap[close], outside) if o) < 0.5
    assert land_check(fix, node, _km(fix, node), taper="start")[0]


def test_a_repair_does_not_depend_on_the_gaps_repaired_before_it(monkeypatch):
    # The graph node off Rostock has two edges, both over land. Hidden for the whole process once
    # one gap had found them, they cut the node off, and a later gap ending there (Berendrecht to
    # Rostock through the Kiel Canal, 20 December) was refused as route_crosses_land although
    # the same gap alone is repaired: its join to the graph passes the node by.
    from app.engines import sea_gap

    kiel = [(START, 51.95183, 3.04401, 17.9, 0), (START + timedelta(hours=60), 54.23555, 11.95345,
                                                   17.9, 0)]  # fmt: skip
    alone = leg_emissions(kiel, SHIP, MRV).repairs
    # Another gap's search may run over both edges at the node and find them over land.
    node = (12.093887, 54.185745)
    for other in ((12.2, 54.5), (11.661987, 54.434908)):
        assert sea_gap.edge_verdict(*sea_gap._edge(node, other))[0]
    fixes = [(START, 54.1, 12.4, 15, 0), (START + timedelta(hours=8), 54.5, 11.0, 15, 0)]
    leg_emissions(fixes, SHIP, MRV)
    for other in ((12.2, 54.5), (11.661987, 54.434908)):
        # As the old search hid them for good after finding them.
        if hasattr(sea_gap, "close_over_land"):
            sea_gap.close_over_land(*sea_gap._edge(node, other))
    after = leg_emissions(kiel, SHIP, MRV).repairs
    assert alone and after and after[0]["path"] == alone[0]["path"]
    assert after[0]["passages"] == ["kiel_canal"]


def test_land_beyond_the_edge_of_an_allowed_corridor_is_found():
    # A join from a fix on the Nieuwe Maas at Rotterdam crosses land 15 m from its line just
    # outside the Rotterdam corridor. The coastline near it lies inside the corridor, so the
    # boundary test exempted it all; where a join meets an allowed area the grid scan runs too.
    from app.engines.passages import area_at
    from app.engines.sea_gap import _km, land_check

    fix, node = [4.373383333333334, 51.89785], [4.254277404761905, 51.92369778571428]
    point = (4.301852796597818, 51.91351918465227)
    assert land().contains(*point) and area_at(*point) is None
    blocked, through = land_check(fix, node, _km(fix, node), taper="start")
    assert blocked


def test_shutdown_stops_a_method_run_between_legs_and_the_next_job_goes_on(monkeypatch):
    # Shutdown waited for the whole run (43 minutes on the production copy). A set stop ends it
    # after the leg at hand; what is done is written and counted, the rest waits for next time.
    import threading


    base = leg_emissions([(*fix, 18, 0) for fix in SICILIA_FIXES], SHIP, None, 2)
    db = _leg_db(SICILIA_FIXES, 2, base.nm + 10, 100.0)
    stop = threading.Event()
    stop.set()
    paused = apply_emission_method(lambda operation: operation(db), START + timedelta(days=9),
                                   stop=stop)  # fmt: skip
    assert paused["interrupted"] and paused["repaired"] == 0
    assert _state(db)[3] == 2  # untouched, still on the old method
    assert db.execute("SELECT finished_at FROM emission_method_runs WHERE version = ?",
                      [METHOD_VERSION]).fetchone()[0] is None  # fmt: skip
    done = _run(db)
    assert done["repaired"] == 1 and not done["interrupted"] and done["attempts"] == 1
    assert _state(db)[3] == METHOD_VERSION
    assert _run(db) is None


def test_preload_loads_each_store_once_also_when_asked_concurrently(monkeypatch):
    # Concurrent first uses each loaded the coastline (and the land mask): twice the memory.
    import threading

    from app.engines import coastline, once

    calls = []

    @once.once
    def slow():
        calls.append(1)
        threading.Event().wait(0.2)
        return object()

    threads = [threading.Thread(target=slow) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(calls) == 1
    assert coastline.load() is coastline.load()
