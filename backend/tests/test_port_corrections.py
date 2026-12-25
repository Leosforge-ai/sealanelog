from datetime import UTC, datetime

import duckdb
import pytest

from app.db.connection import migrate, read_rows
from app.db.writer import BatchWriter
from app.geo import distance_m
from app.ingestion.port_corrections import CORRECTIONS, apply_corrections, correct_registry
from app.schemas import Port

# The registry rows as seeded from UN/LOCODE and WPI before the correction.
BRSSA = Port(port_id="UN:BRSSA", unlocode="BRSSA", name="Salvador", country_code="BR",
             latitude=-13.0, longitude=-38.483333333333334, geofence_radius_m=2000,
             source="UNLOCODE")
WPI_SALVADOR = Port(port_id="WPI:12770", wpi_number=12770, name="Port De Salvador",
                    country_code="BR", latitude=-12.966667, longitude=-38.516667,
                    harbor_size="M", harbor_type="Coastal (Breakwater)", max_vessel_draft_m=14.7,
                    geofence_radius_m=5000, source="WPI")
BRARB = Port(port_id="UN:BRARB", unlocode="BRARB", name="Aratu Pt / Candeias", country_code="BR",
             latitude=-12.783333333333333, longitude=-38.5, geofence_radius_m=2000,
             source="UNLOCODE")
BRMDD = Port(port_id="UN:BRMDD", unlocode="BRMDD", wpi_number=12775, name="Madre De Deus",
             country_code="BR", latitude=-12.75, longitude=-38.616667, harbor_size="V",
             harbor_type="Open Roadstead", geofence_radius_m=2000, source="WPI+UNLOCODE")
# Ships Open Waters saw moored in the port of Salvador (berths, TECON, ferry and tug piers).
BERTHS = [(-12.9625, -38.5081), (-12.9664, -38.5103), (-12.9701, -38.5152),
          (-12.9797, -38.5215), (-12.9536, -38.5049), (-12.9792, -38.5232)]


def at(latitude, longitude):
    return Port(port_id="x", name="x", country_code="BR", latitude=latitude,
                longitude=longitude, source="x")


def test_brssa_moves_to_the_berths_and_absorbs_the_wpi_duplicate():
    ports = {p.port_id: p for p in apply_corrections([BRSSA, WPI_SALVADOR, BRARB, BRMDD])}
    assert sorted(ports) == ["UN:BRARB", "UN:BRMDD", "UN:BRSSA"]
    salvador = ports["UN:BRSSA"]
    assert (salvador.latitude, salvador.longitude, salvador.geofence_radius_m) == (
        -12.9709, -38.5164, 3000)
    assert (salvador.wpi_number, salvador.harbor_size, salvador.max_vessel_draft_m) == (
        12770, "M", 14.7)
    assert salvador.source == "WPI+UNLOCODE" and salvador.unlocode == "BRSSA"
    assert all(distance_m(salvador, at(*berth)) <= 3000 for berth in BERTHS)
    assert distance_m(BRSSA, at(*BERTHS[2])) > BRSSA.geofence_radius_m  # the old point missed
    for other in (ports["UN:BRARB"], ports["UN:BRMDD"]):
        assert distance_m(salvador, other) > salvador.geofence_radius_m + other.geofence_radius_m
    assert ports["UN:BRARB"] == BRARB and ports["UN:BRMDD"] == BRMDD
    assert apply_corrections([BRARB]) == [BRARB]
    assert all(c.evidence for c in CORRECTIONS)


@pytest.fixture
def writer(tmp_path):
    db = duckdb.connect(str(tmp_path / "test.duckdb"))
    migrate(db)
    yield BatchWriter(db)
    db.close()


def ports(writer):
    return {r["port_id"]: r for r in read_rows(writer.db, "SELECT * FROM ports")}


def test_correct_registry_updates_once_and_keeps_a_referenced_duplicate(writer, caplog):
    writer.write_ports([BRSSA, WPI_SALVADOR, BRARB, BRMDD])
    correct_registry(writer)
    after = ports(writer)
    assert sorted(after) == ["UN:BRARB", "UN:BRMDD", "UN:BRSSA"]
    assert (after["UN:BRSSA"]["latitude"], after["UN:BRSSA"]["geofence_radius_m"]) == (
        -12.9709, 3000)
    assert "UN:BRSSA moved to -12.9709, -38.5164" in caplog.text
    stamp = after["UN:BRSSA"]["updated_at"]
    caplog.clear()
    correct_registry(writer)
    assert ports(writer)["UN:BRSSA"]["updated_at"] == stamp and caplog.text == ""

    # A duplicate already used by a port call stays.
    writer.write_ports([BRSSA, WPI_SALVADOR])
    writer.db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, detection_source)"
        " VALUES ('c1', 1, 'WPI:12770', ?, 'LOCAL_GEOFENCE')", [datetime(2026, 12, 1, tzinfo=UTC)])
    correct_registry(writer)
    assert "WPI:12770" in ports(writer) and "WPI:12770 kept" in caplog.text
    assert ports(writer)["UN:BRSSA"]["longitude"] == -38.5164


def test_correct_registry_without_the_port_is_a_noop(writer):
    writer.write_ports([BRARB])
    correct_registry(writer)
    assert list(ports(writer)) == ["UN:BRARB"]


def test_a_reseed_keeps_the_correction(tmp_path):
    from app.ingestion.ports_seeder import load_ports

    locode = tmp_path / "locode.csv"
    locode.write_text(",BR,,Brazil,,,,,,,,\n"
                      ",BR,SSA,Salvador,Salvador,BA,1-------,AI,0901,,1300S 03829W,\n"
                      ",BR,ARB,Aratu Pt / Candeias,Aratu Pt / Candeias,BA,1-------,AI,0901,,"
                      "1247S 03830W,\n")
    wpi = tmp_path / "wpi.csv"
    wpi.write_text("World Port Index Number,Main Port Name,Country Code,UN/LOCODE,Latitude,"
                   "Longitude,Harbor Size,Harbor Type,Maximum Vessel Draft (m)\n"
                   "12770,Port De Salvador,Brazil,,-12.966667,-38.516667,Medium,"
                   "Coastal (Breakwater),14.7\n")
    seeded = {p.port_id: p for p in load_ports([locode], wpi_file=wpi)}
    assert sorted(seeded) == ["UN:BRARB", "UN:BRSSA"]
    assert (seeded["UN:BRSSA"].latitude, seeded["UN:BRSSA"].wpi_number) == (-12.9709, 12770)
