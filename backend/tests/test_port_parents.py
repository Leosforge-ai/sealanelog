from datetime import datetime, timedelta

import duckdb
import pytest

from app.db.connection import migrate, read_rows
from app.db.legs import vessel_legs
from app.db.writer import BatchWriter, fill_call_parents, purge_mmsis
from app.ingestion.port_parents import HAND_LINKS, port_links, refresh_parents
from app.schemas import Port

M_PER_DEG = 111_195.0
T0 = datetime(2026, 12, 15, 8)


def port(port_id, name, lat, lon, size=None, radius=2000, country="BE"):
    return Port(port_id=port_id, name=name, country_code=country, latitude=lat, longitude=lon,
                harbor_size=size, geofence_radius_m=radius, source="UNLOCODE")


ANTWERPEN = port("UN:BEANR", "Antwerpen", 51.2167, 4.4, "L", 8000)
MERKSEM = port("UN:BEMRK", "Merksem", 51.2167 + 5000 / M_PER_DEG, 4.4)  # inside, 5 km
DOEL = port("UN:BEDEL", "Doel", 51.3167, 4.2667)  # 14.5 km: a hand link
MECHELEN = port("UN:BEECH", "Mechelen", 51.2167 - 21_000 / M_PER_DEG, 4.4)  # a town 21 km away
DUTCH = port("UN:NLXXX", "Across the border", 51.2167, 4.4 + 0.05, country="NL")
MEDIUM = port("UN:BEMED", "Medium port", 51.2167, 4.4 - 0.05, "M", 5000)


def test_links_by_hand_and_inside_a_large_port():
    links = port_links([ANTWERPEN, MERKSEM, DOEL, MECHELEN, DUTCH, MEDIUM])
    assert {k: (v.parent_port_id, v.link) for k, v in links.items()} == {
        "UN:BEMRK": ("UN:BEANR", "inferred"),
        "UN:BEDEL": ("UN:BEANR", "hand"),
    }
    assert links["UN:BEMRK"].distance_m == 5000
    assert all(child != parent for child, parent in HAND_LINKS.items())
    assert not set(HAND_LINKS) & set(HAND_LINKS.values())  # a main port is never a terminal


@pytest.fixture
def writer(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    writer = BatchWriter(db)
    writer.write_ports([ANTWERPEN, MERKSEM, DOEL, MECHELEN])
    yield writer
    db.close()


def add_call(db, port_id, arrival, departure, mmsi=205000001):
    call_id = f"{mmsi}:{port_id}:{arrival.isoformat()}"
    db.execute("INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts,"
               " detection_source) VALUES (?, ?, ?, ?, ?, 'LOCAL_GEOFENCE')",
               [call_id, mmsi, port_id, arrival, departure])
    return call_id


def parents(db):
    return {r["call_id"]: (r["port_id"], r["parent_port_id"], r["link"])
            for r in read_rows(db, "SELECT * FROM port_call_parents")}


def test_each_call_stores_its_terminal_and_main_port(writer):
    doel = add_call(writer.db, "UN:BEDEL", T0, T0 + timedelta(hours=9))
    main = add_call(writer.db, "UN:BEANR", T0 + timedelta(hours=12), None)
    assert refresh_parents(writer) == {"links": 2, "calls": 2}
    assert parents(writer.db) == {
        doel: ("UN:BEDEL", "UN:BEANR", "hand"), main: ("UN:BEANR", "UN:BEANR", None)}
    assert refresh_parents(writer) == {"links": 2, "calls": 0}  # idempotent
    # A new call is linked as it is stored; a purge removes the link with the call.
    merksem = add_call(writer.db, "UN:BEMRK", T0 + timedelta(days=1), None, mmsi=205000002)
    assert fill_call_parents(writer.db, [merksem]) == 1
    assert parents(writer.db)[merksem] == ("UN:BEMRK", "UN:BEANR", "inferred")
    purge_mmsis(writer.db, [205000002])
    assert merksem not in parents(writer.db)
    purge_mmsis(writer.db, [205000001], {205000001: [(T0, T0 + timedelta(hours=10))]})
    assert list(parents(writer.db)) == [main]


def test_a_leg_between_two_terminals_of_one_port_is_a_shift_labelled_with_the_port(writer):
    db = writer.db
    first = add_call(db, "UN:BEDEL", T0, T0 + timedelta(hours=9))
    second = add_call(db, "UN:BEMRK", T0 + timedelta(hours=12), T0 + timedelta(hours=20))
    refresh_parents(writer)
    db.execute(
        "INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,"
        " arrival_ts, actual_sailed_km, actual_sailed_nm, intensity_source)"
        " VALUES (?, 205000001, 'UN:BEDEL', 'UN:BEMRK', ?, ?, 30, 16.2, 'AIS_PHYSICS')",
        [f"{first}>{second}", T0 + timedelta(hours=9), T0 + timedelta(hours=12)])
    (leg,) = vessel_legs(db, 205000001)["legs"]
    assert (leg["kind"], leg["shift_decided_by"]) == ("shift", "parent_port")
    assert leg["from"]["name"] == leg["to"]["name"] == "Antwerpen"
    assert (leg["from_original"]["name"], leg["to_original"]["name"]) == ("Doel", "Merksem")
    assert leg["sailed_nm"] == 16.2  # the shift keeps its own distance
