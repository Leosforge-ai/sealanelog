import json
from dataclasses import replace
from datetime import datetime, timedelta
from math import cos, radians

import duckdb
import pytest

from app.db.connection import migrate, read_rows
from app.db.writer import BatchWriter
from app.engines.drift import GOLD_COLUMNS
from app.engines.port_calls import PortCallDetector, PortIndex, PortZone
from app.geo import Point, distance_m
from app.ingestion import port_berths
from app.ingestion.port_berths import (
    BerthRules,
    Evidence,
    Stay,
    base_registry,
    cluster_stays,
    infer_zones,
    load_evidence,
)
from app.ingestion.port_corrections import (
    active_ports,
    apply_corrections,
    correct_registry,
    merge_duplicates,
    merged_port,
    pair_duplicates,
    reload_inferred,
    terminal_zones,
)
from app.schemas import Port, VesselPosition

DAY = datetime(2026, 12, 14)
# A port whose registry point is the town, 6 km from its terminal.
TOWN = Port(port_id="UN:XXTWN", unlocode="XXTWN", name="Town", country_code="XX",
            latitude=10.0, longitude=20.0, geofence_radius_m=2000, source="UNLOCODE")


def offset(lat: float, lon: float, east_m: float, north_m: float) -> Point:
    return Point(lat + north_m / 111_195, lon + east_m / (111_195 * cos(radians(lat))))


def berth(lat, lon, n=20, ships=10, spread_m=300.0, start=DAY):
    """n stays of `ships` ships scattered over a small quay around (lat, lon)."""
    stays = []
    for i in range(n):
        point = offset(lat, lon, (i % 5 - 2) * spread_m / 4, (i // 5 % 5 - 2) * spread_m / 4)
        entered = start + timedelta(hours=7 * i)
        stays.append(Stay(*point, 1000 + i % ships, entered, entered + timedelta(hours=5)))
    return stays


def evidence(stays, anchorages=()):
    return Evidence(list(stays), list(anchorages), [Point(s.latitude, s.longitude) for s in stays])


TERMINAL = offset(10.0, 20.0, 6000, 0)


def test_dense_quays_cluster_and_scattered_stays_do_not():
    rules = BerthRules()
    far = offset(10.0, 20.0, 20_000, 0)
    scattered = [Stay(*offset(10.0, 20.0, 2500 * i, -9000), 2000 + i, DAY, DAY) for i in range(30)]
    clusters = cluster_stays([*berth(*TERMINAL), *berth(*far, n=30), *scattered], rules)
    assert sorted(len(c.stays) for c in clusters) == [20, 30]
    near = min(clusters, key=lambda c: distance_m(c, TERMINAL))
    assert distance_m(near, TERMINAL) < 100
    assert rules.zone_min_radius_m <= near.radius_m <= rules.zone_max_radius_m
    # Too few stays, or too few distinct ships, make no cluster.
    assert cluster_stays(berth(*TERMINAL, n=14), rules) == []
    assert cluster_stays(berth(*TERMINAL, n=40, ships=7), rules) == []


def test_a_port_with_no_berths_in_its_geofence_moves_to_them(tmp_path):
    zones, rejected = infer_zones([TOWN], evidence(berth(*TERMINAL, n=30)))
    assert rejected == []
    (zone,) = zones
    assert zone["kind"] == "reference" and zone["zone"] == "reference"
    assert distance_m(Point(zone["latitude"], zone["longitude"]), TERMINAL) < 100
    assert zone["from"] == {"latitude": 10.0, "longitude": 20.0, "radius_m": 2000}
    assert zone["evidence"] == {
        "stays": 30, "ships": 10, "stays_in_zone": 30, "stays_in_old_geofence": 0,
        "first_day": "2026-12-14", "last_day": "2026-12-22",
    }
    moved = apply_corrections([TOWN], inferred=write(zones, tmp_path / "zones.json"))
    assert moved[0].latitude == zone["latitude"] and moved[0].geofence_radius_m == zone["radius_m"]


def write(zones, path):
    path.write_text(json.dumps({"zones": zones}))
    reload_inferred()
    return path


@pytest.fixture(autouse=True)
def fresh_cache():
    reload_inferred()
    yield
    reload_inferred()


def test_a_busy_port_keeps_its_point_and_gains_terminal_zones(tmp_path):
    own = berth(10.0, 20.0, n=40)
    second = offset(10.0, 20.0, 0, 7000)
    zones, _ = infer_zones([TOWN], evidence([*own, *berth(*TERMINAL, n=30),
                                             *berth(*second, n=20)]))
    assert [(z["kind"], z["zone"], z["evidence"]["stays"]) for z in zones] == [
        ("terminal", "T1", 30), ("terminal", "T2", 20)]
    # Port-call detection uses the zone: a ship slowing at the terminal makes a call.
    detector = PortCallDetector([TOWN], zones=terminal_zones(write(zones, tmp_path / "zones.json")))
    calls = [detector.observe(VesselPosition(
        mmsi=211_000_000, ts=DAY + timedelta(minutes=m), latitude=TERMINAL.latitude,
        longitude=TERMINAL.longitude, sog_knots=0.1, source="test"))[1] for m in (0, 20)]
    assert calls[1] is not None and calls[1].port_id == TOWN.port_id
    assert PortCallDetector([TOWN]).index.nearest(TERMINAL) is None


def test_an_anchorage_is_not_a_berth():
    anchored = [offset(*TERMINAL, 50 * i, 0) for i in range(-20, 21)]
    zones, rejected = infer_zones([TOWN], evidence(berth(*TERMINAL, n=30), anchored))
    assert zones == [] and rejected[0]["reason"].startswith("anchorage: 39 anchorage and 30 berth")


def test_load_evidence_keeps_only_ships_alongside(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    db.execute(open(port_berths.ROOT / "backend/app/db/silver_gold.sql").read())
    # mmsi: (ship type, IMO, length, beam); 52 is a tug, 7 and 8 are inland barges.
    vessels = {1: (70, 9000001, 120, 20), 2: (52, None, 30, 9), 3: (80, None, None, None),
               4: (70, None, None, None), 5: (70, None, None, None), 6: (70, None, None, None),
               7: (79, None, None, None), 8: (70, None, 110, 11.4), 9: (70, None, 110, 18)}
    for mmsi, (ship_type, imo, length, beam) in vessels.items():
        db.execute("INSERT INTO vessels (mmsi, ais_ship_type, imo, length_m, beam_m)"
                   " VALUES (?, ?, ?, ?, ?)", [mmsi, ship_type, imo, length, beam])
    db.execute("INSERT INTO mmsi_blocklist (mmsi) VALUES (6)")
    stays = {  # mmsi: (stay_type, hours, swing)
        1: ("berth", 5, 10), 2: ("berth", 5, 10), 3: ("anchorage", 5, 300),
        4: ("berth", 0.5, 10), 5: ("berth", 5, 140), 6: ("berth", 5, 10),
        7: ("berth", 5, 10), 8: ("berth", 5, 10), 9: ("berth", 5, 10),
    }
    for mmsi, (kind, hours, swing) in stays.items():
        row = dict(mmsi=mmsi, entered_at=DAY, departed_at=DAY + timedelta(hours=hours),
                   duration_s=hours * 3600, centroid_lat=10.0, centroid_lon=20.0,
                   max_swing_m=swing, ping_count=9, stay_type=kind, is_open=False,
                   port_id=None, anchorage_id=None, h3_cell=None)
        db.execute(f"INSERT INTO gold_stationary_stays VALUES ({','.join('?' * 13)})",
                   [row[c] for c in GOLD_COLUMNS])
    found = load_evidence(db, BerthRules())
    assert [s.mmsi for s in found.berths] == [1, 9]
    assert len(found.anchorage_points) == 1 and len(found.berth_points) == 6
    assert all(s.through is None for s in found.berths)  # no Silver positions around them


def test_ships_that_pass_through_mark_a_lock_not_a_berth(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    db.execute(open(port_berths.ROOT / "backend/app/db/silver_gold.sql").read())
    stays = berth(*TERMINAL, n=4, ships=4)

    def ping(mmsi, ts, north_m):
        point = offset(*TERMINAL, 0, north_m)
        db.execute("INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, source,"
                   " record_kind) VALUES (?, ?, ?, ?, 'test', 'underway')", [mmsi, ts, *point])

    for i, stay in enumerate(stays):
        ping(stay.mmsi, stay.entered_at - timedelta(minutes=30), -3000)  # came from the south
        ping(stay.mmsi, stay.departed_at + timedelta(minutes=30), 3000 if i < 3 else -3000)
    through = port_berths.passes_through(db, stays, BerthRules())
    assert [through[(s.mmsi, s.entered_at)] for s in stays] == [True, True, True, False]

    def flagged(share):
        n = len(BUSY_TOWN[40:])
        return [replace(s, through=i < share * n) for i, s in enumerate(BUSY_TOWN[40:])]

    zones, rejected = infer_zones([TOWN], evidence([*BUSY_TOWN[:40], *flagged(0.8)]))
    assert zones == [] and rejected[0]["reason"].startswith("passage: 24 of 30 ships passed")
    zones, _ = infer_zones([TOWN], evidence([*BUSY_TOWN[:40], *flagged(0.3)]))
    assert [z["zone"] for z in zones] == ["T1"]


def neighbour_at(east_of_terminal_m, radius_m):
    return TOWN.model_copy(update={
        "port_id": "UN:XXNBR", "name": "Neighbour", "geofence_radius_m": radius_m,
        **dict(zip(("latitude", "longitude"), offset(*TERMINAL, east_of_terminal_m, 0))),
    })


# Town has berths of its own, so its terminal 6 km east becomes a terminal zone.
BUSY_TOWN = [*berth(10.0, 20.0, n=40), *berth(*TERMINAL, n=30, spread_m=200)]


def test_zones_keep_clear_of_neighbouring_ports():
    # The neighbour's point is farther from the terminal than Town's, but its 5.8 km geofence
    # reaches to 700 m from it: the zone shrinks to 700 m instead of 1 km.
    neighbour = neighbour_at(6500, 5800)
    zones, _ = infer_zones([TOWN, neighbour], evidence(BUSY_TOWN))
    (zone,) = zones
    assert (zone["port_id"], zone["kind"], zone["radius_m"]) == ("UN:XXTWN", "terminal", 700)
    centre = Point(zone["latitude"], zone["longitude"])
    assert distance_m(centre, neighbour) >= zone["radius_m"] + neighbour.geofence_radius_m - 1
    assert zone["evidence"]["stays_in_zone"] == 30
    assert infer_zones([TOWN, neighbour_at(6500, 4000)], evidence(BUSY_TOWN))[0][0][
        "radius_m"] == 1000


def test_a_zone_that_cannot_fit_is_dropped():
    zones, rejected = infer_zones([TOWN, neighbour_at(6500, 6200)], evidence(BUSY_TOWN))
    assert zones == [] and rejected[0]["reason"] == "would overlap UN:XXNBR"
    assert rejected[0]["port_id"] == "UN:XXTWN"


def test_no_port_within_the_attach_limit():
    # A 2 km geofence reaches clusters up to 8 km from its point, an 8 km one up to 14 km.
    nine_km = berth(*offset(10.0, 20.0, 9000, 0), n=30)
    zones, rejected = infer_zones([TOWN], evidence(nine_km))
    assert zones == [] and rejected[0] | {"latitude": 0, "longitude": 0} == {
        "latitude": 0, "longitude": 0, "radius_m": 1000, "stays": 30, "ships": 10,
        "port_id": "UN:XXTWN", "reason": "no port near enough"}
    large = TOWN.model_copy(update={"geofence_radius_m": 8000})
    assert [z["kind"] for z in infer_zones([large], evidence(nine_km))[0]] == ["reference"]
    far = berth(*offset(10.0, 20.0, 40_000, 0), n=30)
    assert infer_zones([large], evidence(far))[1][0]["port_id"] is None


def test_a_moved_port_keeps_its_registry_geofence_as_a_zone(tmp_path):
    zones, _ = infer_zones([TOWN], evidence(berth(*TERMINAL, n=30)))
    (old,) = terminal_zones(write(zones, tmp_path / "zones.json"))
    assert (old.latitude, old.longitude, old.radius_m) == (10.0, 20.0, 2000)


def test_an_approach_that_ends_in_a_neighbour_makes_a_call_there():
    big = TOWN.model_copy(update={"port_id": "UN:XXBIG", "geofence_radius_m": 4000})
    small = TOWN.model_copy(update={**dict(zip(("latitude", "longitude"),
                                               offset(10.0, 20.0, 5500, 0))),
                                    "geofence_radius_m": 1000})
    detector = PortCallDetector([big, small])

    def at(minute, east_m, sog):
        point = offset(10.0, 20.0, east_m, 0)
        return detector.observe(VesselPosition(
            mmsi=211_000_000, ts=DAY + timedelta(minutes=minute), latitude=point.latitude,
            longitude=point.longitude, sog_knots=sog, source="test"))

    assert at(0, 3500, 8)[0].current_port_id == "UN:XXBIG"
    # 5.2 km east: inside the big port's exit band, but in the small port's geofence.
    assert at(10, 5200, 0.2)[0].current_port_id == "UN:XXTWN"
    state, call = at(30, 5200, 0.1)
    assert state.port_state == "BERTHED" and call.port_id == "UN:XXTWN"


ARATU_WPI = Port(port_id="WPI:12772", wpi_number=12772, name="Aratu", country_code="BR",
                 latitude=-12.783333, longitude=-38.5, harbor_size="S",
                 harbor_type="Open Roadstead", max_vessel_draft_m=14.8, geofence_radius_m=3000,
                 source="WPI")
ARATU_UN = Port(port_id="UN:BRARB", unlocode="BRARB", name="Aratu Pt / Candeias",
                country_code="BR", latitude=-12.783333333333333, longitude=-38.5,
                geofence_radius_m=2000, source="UNLOCODE")
KEPPEL = Port(port_id="WPI:50000", wpi_number=50000, name="Keppel - (East Singapore)",
              country_code="SG", latitude=1.266667, longitude=103.833333, harbor_size="L",
              geofence_radius_m=8000, source="WPI")
SINGAPORE = Port(port_id="UN:SGSIN", unlocode="SGSIN", name="Singapore", country_code="SG",
                 latitude=1.283333, longitude=103.85, geofence_radius_m=2000, source="UNLOCODE")
CANDEIAS = Port(port_id="WPI:99999", wpi_number=99999, name="Candeias Norte", country_code="BR",
                latitude=-12.70, longitude=-38.5, geofence_radius_m=2000, source="WPI")


def test_duplicates_by_distance_and_name_words():
    pairs = pair_duplicates([ARATU_WPI, KEPPEL, CANDEIAS], [ARATU_UN, SINGAPORE])
    assert [(p.wpi.port_id, p.locode.port_id, p.rule) for p in pairs] == [
        ("WPI:12772", "UN:BRARB", "tokens"), ("WPI:50000", "UN:SGSIN", "tokens")]
    merged = {p.port_id: p for p in merge_duplicates([ARATU_WPI, ARATU_UN, KEPPEL, SINGAPORE,
                                                      CANDEIAS])}
    assert sorted(merged) == ["UN:BRARB", "UN:SGSIN", "WPI:99999"]
    assert merged["UN:BRARB"].wpi_number == 12772 and merged["UN:BRARB"].source == "WPI+UNLOCODE"
    # Differing names keep the UN/LOCODE name and point, with the larger radius.
    singapore = merged["UN:SGSIN"]
    assert (singapore.name, singapore.latitude, singapore.longitude) == ("Singapore", 1.283333,
                                                                        103.85)
    assert singapore.geofence_radius_m == 8000
    # Same words but 9 km apart, or a different place: not the same port.
    far = ARATU_WPI.model_copy(update={"latitude": -12.70})
    assert pair_duplicates([far], [ARATU_UN]) == []


@pytest.fixture
def writer(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    yield BatchWriter(db)
    db.close()


def ports(writer):
    return {r["port_id"]: Port.model_validate(r) for r in read_rows(writer.db,
                                                                    "SELECT * FROM ports")}


def test_registry_merge_keeps_a_referenced_duplicate_out_of_detection(writer, caplog, tmp_path):
    writer.write_ports([ARATU_WPI, ARATU_UN, KEPPEL, SINGAPORE])
    writer.db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, detection_source)"
        " VALUES ('c1', 1, 'WPI:50000', ?, 'LOCAL_GEOFENCE')", [DAY])
    correct_registry(writer, inferred=tmp_path / "none.json")
    after = ports(writer)
    assert sorted(after) == ["UN:BRARB", "UN:SGSIN", "WPI:50000"]  # the referenced one stays
    assert "WPI:50000 kept, it is still referenced" in caplog.text
    assert after["UN:SGSIN"].wpi_number == 50000
    assert sorted(p.port_id for p in active_ports(list(after.values()))) == ["UN:BRARB", "UN:SGSIN"]
    caplog.clear()
    # The kept WPI row pairs with nothing else later, not even a UN/LOCODE row of its name.
    keppel = SINGAPORE.model_copy(update={"port_id": "UN:SGKEP", "unlocode": "SGKEP",
                                          "name": "Keppel", "latitude": 1.2667})
    writer.write_ports([keppel])
    after["UN:SGKEP"] = ports(writer)["UN:SGKEP"]
    correct_registry(writer, inferred=tmp_path / "none.json")
    assert ports(writer) == after and "merged" not in caplog.text and "one port" not in caplog.text
    assert merge_duplicates(list(after.values()), {}) == sorted(
        active_ports(list(after.values())), key=lambda p: p.port_id)


def test_inference_and_correction_are_idempotent(writer, tmp_path):
    writer.write_ports([TOWN])
    stays = berth(*TERMINAL, n=30)
    for stay in stays:
        writer.db.execute("INSERT OR IGNORE INTO vessels (mmsi, ais_ship_type) VALUES (?, 70)",
                          [stay.mmsi])
    writer.db.execute(open(port_berths.ROOT / "backend/app/db/silver_gold.sql").read())
    for stay in stays:
        writer.db.execute(
            "INSERT INTO gold_stationary_stays (mmsi, entered_at, departed_at, duration_s, "
            "centroid_lat, centroid_lon, max_swing_m, ping_count, stay_type, is_open) "
            "VALUES (?, ?, ?, 18000, ?, ?, 5, 10, 'berth', false)",
            [stay.mmsi, stay.entered_at, stay.departed_at, stay.latitude, stay.longitude])
    path = tmp_path / "zones.json"
    first = port_berths.run(writer.db, previous=path)
    path.write_text(json.dumps(first))
    reload_inferred()
    correct_registry(writer, inferred=path)
    moved = ports(writer)["UN:XXTWN"]
    assert distance_m(moved, TERMINAL) < 100
    # Run again on the corrected registry: the same zones, and nothing more to change.
    second = port_berths.run(writer.db, previous=path)
    assert second["zones"] == first["zones"]
    stamp = moved.updated_at
    correct_registry(writer, inferred=path)
    assert ports(writer)["UN:XXTWN"].updated_at == stamp
    assert base_registry(list(ports(writer).values()), path) == [
        TOWN.model_copy(update={"updated_at": stamp})]


def test_a_reseed_keeps_the_inferred_point_and_the_merge(tmp_path):
    from app.ingestion.ports_seeder import load_ports

    locode = tmp_path / "locode.csv"
    locode.write_text(",SG,,Singapore,,,,,,,,\n"
                      ",SG,SIN,Singapore,Singapore,,1-------,AI,0901,,0117N 10351E,\n"
                      ",XX,,Nowhere,,,,,,,,\n"
                      ",XX,TWN,Town,Town,,1-------,AI,0901,,1000N 02000E,\n")
    wpi = tmp_path / "wpi.csv"
    wpi.write_text("World Port Index Number,Main Port Name,Country Code,UN/LOCODE,Latitude,"
                   "Longitude,Harbor Size,Harbor Type,Maximum Vessel Draft (m)\n"
                   "50000,Keppel - (East Singapore),Singapore,,1.266667,103.833333,Large,"
                   "Coastal (Natural),16\n")
    zones, _ = infer_zones([TOWN], evidence(berth(*TERMINAL, n=30)))
    path = write(zones, tmp_path / "zones.json")
    seeded = {p.port_id: p for p in load_ports([locode], wpi_file=wpi, inferred=path)}
    assert sorted(seeded) == ["UN:SGSIN", "UN:XXTWN"]
    assert seeded["UN:SGSIN"].wpi_number == 50000 and seeded["UN:SGSIN"].name == "Singapore"
    assert distance_m(seeded["UN:XXTWN"], TERMINAL) < 100
    assert seeded["UN:XXTWN"].geofence_radius_m == zones[0]["radius_m"]


def test_port_index_picks_the_area_that_holds_the_position():
    big = TOWN.model_copy(update={"port_id": "UN:XXBIG", "geofence_radius_m": 8000})
    small = TOWN.model_copy(update={**dict(zip(("latitude", "longitude"),
                                               offset(10.0, 20.0, 3000, 0))),
                                    "geofence_radius_m": 1000})
    index = PortIndex([big, small])
    # 2.5 km east: nearer the small port's point, but outside its 1 km geofence.
    port, _ = index.nearest(offset(10.0, 20.0, 1500, 0))
    assert port.port_id == "UN:XXBIG"
    zone = PortZone("UN:XXBIG", *offset(10.0, 20.0, 0, 12_000), 1000)
    index = PortIndex([big], [zone])
    assert index.nearest(offset(10.0, 20.0, 0, 12_300))[0].port_id == "UN:XXBIG"
    assert index.inside("UN:XXBIG", offset(10.0, 20.0, 0, 13_100), 1.25)
    assert not index.inside("UN:XXBIG", offset(10.0, 20.0, 0, 13_300), 1.25)
    assert PortIndex([big], [PortZone("UN:NONE", 0, 0, 1)]).areas.keys() == {"UN:XXBIG"}


def test_the_api_discloses_inferred_values(tmp_path, monkeypatch):
    from app.api import routes_ports
    from app.ingestion import port_corrections

    zones, _ = infer_zones([TOWN], evidence(berth(*TERMINAL, n=30)))
    path = write(zones, tmp_path / "zones.json")
    monkeypatch.setattr(routes_ports, "inferred_for",
                        lambda port_id: port_corrections.inferred_for(port_id, path))
    (moved,) = routes_ports._inferences("UN:XXTWN")
    assert (moved.kind, moved.registry_latitude, moved.registry_radius_m) == (
        "reference", 10.0, 2000)
    assert (moved.stays, moved.ships, moved.first_day) == (30, 10, "2026-12-14")
    assert routes_ports._inferences("UN:OTHER") == []


def test_a_merge_keeps_the_point_with_more_port_calls_and_a_rerun_keeps_it(writer, tmp_path):
    far_wpi = ARATU_WPI.model_copy(update={"latitude": -12.783333 + 1500 / 111_195})
    writer.write_ports([far_wpi, ARATU_UN])
    writer.db.execute(open(port_berths.ROOT / "backend/app/db/silver_gold.sql").read())
    for i in range(3):
        writer.db.execute(
            "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, detection_source)"
            " VALUES (?, 1, 'WPI:12772', ?, 'LOCAL_GEOFENCE')",
            [f"c{i}", DAY + timedelta(days=i)])
    path = tmp_path / "zones.json"
    first = port_berths.run(writer.db, previous=path)
    (choice,) = first["merges"]
    assert (choice["point"], choice["evidence"]) == ("wpi", {"calls_unlocode": 0, "calls_wpi": 3})
    assert (choice["latitude"], choice["radius_m"]) == (far_wpi.latitude, 3000)
    path.write_text(json.dumps(first, default=str))
    reload_inferred()
    correct_registry(writer, inferred=path)
    merged = ports(writer)["UN:BRARB"]
    assert (merged.latitude, merged.geofence_radius_m, merged.name) == (
        far_wpi.latitude, 3000, "Aratu Pt / Candeias")
    # Merged in the registry now, the pair is no longer found; the choice is carried over.
    assert port_berths.run(writer.db, previous=path)["merges"] == first["merges"]
    # Without calls either way the UN/LOCODE point stays.
    assert merge_duplicates([far_wpi, ARATU_UN], {})[0].latitude == ARATU_UN.latitude


def test_an_open_call_at_a_merged_row_resumes_at_the_merged_port_and_closes():
    from app.ingestion.port_corrections import retired_aliases
    from app.schemas import PortCall, VesselLatestState

    merged = merged_port(KEPPEL, SINGAPORE, "tokens")
    assert retired_aliases([KEPPEL, merged, ARATU_UN]) == {"WPI:50000": "UN:SGSIN"}
    call = PortCall(call_id="c1", mmsi=563000001, port_id="WPI:50000", arrival_ts=DAY,
                    detection_source="LOCAL_GEOFENCE")
    # The vessel's state was already reset to under way by a restart without the alias.
    latest = VesselLatestState(mmsi=563000001, ts=DAY + timedelta(hours=1), latitude=1.2833,
                               longitude=103.85, source="test")
    detector = PortCallDetector([merged], latest=[latest], open_calls=[call],
                                aliases=retired_aliases([KEPPEL, merged]))
    track = detector.tracks[563000001]
    assert (track.latest.port_state, track.latest.current_port_id) == ("BERTHED", "UN:SGSIN")
    away = offset(1.2833, 103.85, 0, -12_000)
    _, departure = detector.observe(VesselPosition(
        mmsi=563000001, ts=DAY + timedelta(hours=5), latitude=away.latitude,
        longitude=away.longitude, sog_knots=11, source="test"))
    assert (departure.call_id, departure.port_id) == ("c1", "WPI:50000")
    assert departure.departure_ts == DAY.replace(tzinfo=departure.departure_ts.tzinfo) + \
        timedelta(hours=5)
