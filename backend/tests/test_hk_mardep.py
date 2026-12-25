"""Hong Kong Marine Department arrivals and departures, from recorded XML fixtures."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter, write_imported_calls
from app.ingestion import hk_mardep
from app.ingestion.source_licenses import PORT_CALL_SOURCE_LICENCES
from app.schemas import Port, PortCall

FIXTURES = Path(__file__).parent / "fixtures" / "hk_mardep"
AFALES, APEX, MERLION, ATHENA, SUNNY, YACHT = (
    636016001, 412000002, 563000003, 563000004, 667000005, 440000006,
)
VESSELS = [
    # mmsi, imo, callsign, ais_ship_type
    (AFALES, 9300001, "9HA2940", 70),
    (APEX, 9300002, "CQ2536", 70),
    (MERLION, 9300003, "S6NV", 70),
    (ATHENA, 1075909, "OTHER1", 70),  # matched by IMO only: its stored call sign differs
    (SUNNY, 8784456, "9LU2563", 70),
    (YACHT, None, "18009", 70),
]


def contents(*kinds: str) -> dict[str, bytes]:
    return {kind: (FIXTURES / hk_mardep.FEEDS[kind]).read_bytes() for kind in kinds}


ALL = ("arrived", "in_port", "departed")


@pytest.fixture
def writer(tmp_path):
    writer = BatchWriter.open(Settings(_env_file=None, duckdb_path=tmp_path / "test.duckdb"))
    writer.db.executemany(
        "INSERT INTO vessels (mmsi, imo, callsign, ais_ship_type) VALUES (?, ?, ?, ?)", VESSELS
    )
    try:
        yield writer
    finally:
        writer.db.close()


def calls(writer) -> dict[int, dict]:
    return {
        row["mmsi"]: row
        for row in read_rows(writer.db, "SELECT * FROM port_calls ORDER BY arrival_ts")
    }


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_parse_converts_hong_kong_time_and_dead_letters_bad_records(caplog):
    arrived = hk_mardep.parse("arrived", contents("arrived")["arrived"])
    assert [m.call_sign for m in arrived] == ["9HA2940", "CQ2536", "S6NV", "S6TG7"]
    assert arrived[0].arrival_ts == utc(2026, 12, 19, 11, 5)  # 19-DEC-2026 19:05 HKT
    assert "1 invalid arrived records" in caplog.text
    in_port = {m.call_sign: m for m in hk_mardep.parse("in_port", contents("in_port")["in_port"])}
    assert in_port["S6TG7"].imo == 1075909
    assert in_port["18009"].imo is None  # "TEMP00661" is not an IMO number
    assert in_port["9LU2563"].arrival_ts == utc(2024, 8, 19, 6, 30)
    departed = hk_mardep.parse("departed", contents("departed")["departed"])
    assert departed[0].departure_ts == utc(2026, 12, 19, 21, 33)
    # Agent names (companies or people) are never read into a movement.
    assert "agent" not in str(hk_mardep.Movement.__dataclass_fields__).lower()


def test_import_writes_calls_with_provenance_and_skips_what_it_cannot_place(writer):
    result = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-1")
    stored = calls(writer)
    assert set(stored) == {AFALES, APEX, MERLION, ATHENA}
    afales = stored[AFALES]
    assert afales["port_id"] == "UN:HKHKG" and afales["detection_source"] == "HK_MARDEP"
    assert afales["arrival_ts"] == datetime(2026, 12, 19, 11, 5)
    assert afales["departure_ts"] == datetime(2026, 12, 19, 21, 33)
    assert afales["dwell_hours"] == pytest.approx(10.4667, abs=1e-3)
    assert afales["imo"] == 9300001
    assert stored[ATHENA]["departure_ts"] is None and stored[ATHENA]["imo"] == 1075909
    # Grand Sunny arrived in 2024 (before the 2026-12-01 backfill rule), the yacht is excluded.
    assert result["unmatched"]["before_start"] == 1
    assert result["unmatched"]["excluded_type"] == 1
    assert result["inserted"] == 4 and result["ports_added"] == 1
    [port] = read_rows(writer.db, "SELECT * FROM ports")
    assert port["port_id"] == "UN:HKHKG" and "HK_MARDEP" in port["source"]
    provenance = read_rows(writer.db, "SELECT * FROM port_call_provenance")
    assert len(provenance) == 4
    assert {row["source"] for row in provenance} == {"hk_mardep"}
    assert {row["source_licence"] for row in provenance} == {PORT_CALL_SOURCE_LICENCES["hk_mardep"]}
    assert "DATA.GOV.HK" in provenance[0]["source_licence"]


def test_reimport_is_idempotent_and_never_overwrites_an_existing_port(writer):
    writer.write_ports([Port(port_id="UN:HKHKG", name="Hong Kong", country_code="HK",
                       latitude=22.266667, longitude=114.2, source="WPI+UNLOCODE")])
    first = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-1")
    before = calls(writer)
    second = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-2")
    assert first["ports_added"] == 0 and second["inserted"] == 0 and second["updated"] == 0
    assert calls(writer) == before
    assert read_rows(writer.db, "SELECT count(*) AS n FROM port_call_provenance")[0]["n"] == 4
    assert read_rows(writer.db, "SELECT source FROM ports")[0]["source"] == "WPI+UNLOCODE"


def test_a_later_poll_adds_the_departure_to_an_open_call(writer):
    hk_mardep.import_feeds(writer.db, contents("arrived", "in_port"), run_id="run-1")
    assert calls(writer)[APEX]["departure_ts"] is None
    result = hk_mardep.import_feeds(writer.db, contents("departed"), run_id="run-2")
    assert result["updated"] == 3 and result["inserted"] == 0
    assert calls(writer)[APEX]["departure_ts"] == datetime(2026, 12, 20, 11, 34)


def test_calls_detected_from_ais_win_in_both_orders(writer):
    writer.write_ports([
        Port(port_id="UN:HKHKG", name="Hong Kong", country_code="HK",
             latitude=22.266667, longitude=114.2, source="WPI+UNLOCODE"),
        # A different entry for the same harbour, 12 km away.
        Port(port_id="UN:HKHKC", name="Ha Kwai Chung", country_code="HK",
             latitude=22.366667, longitude=114.116667, source="UNLOCODE"),
    ])
    geofence = PortCall(
        call_id="geofence-apex", mmsi=APEX, port_id="UN:HKHKC",
        arrival_ts=utc(2026, 12, 20, 4, 50), departure_ts=utc(2026, 12, 20, 11, 40),
        detection_source="LOCAL_GEOFENCE",
    )
    writer.serialized(lambda db: db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts, "
        "detection_source) VALUES (?, ?, ?, ?, ?, ?)",
        [geofence.call_id, APEX, "UN:HKHKC", datetime(2026, 12, 20, 4, 50),
         datetime(2026, 12, 20, 11, 40), "LOCAL_GEOFENCE"],
    ))
    hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-1")
    apex = read_rows(writer.db, "SELECT call_id FROM port_calls WHERE mmsi = ?", [APEX])
    assert [row["call_id"] for row in apex] == ["geofence-apex"]

    # Imported first, detected afterwards: the next poll removes the imported call.
    writer.db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, detection_source) "
        "VALUES ('geofence-athena', ?, 'UN:HKHKG', ?, 'LOCAL_GEOFENCE')",
        [ATHENA, datetime(2026, 12, 20, 15, 50)],
    )
    result = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-2")
    assert result["removed_for_detected_call"] == 1
    athena = read_rows(writer.db, "SELECT call_id FROM port_calls WHERE mmsi = ?", [ATHENA])
    assert [row["call_id"] for row in athena] == ["geofence-athena"]
    assert not read_rows(
        writer.db, "SELECT * FROM port_call_provenance WHERE call_id LIKE ?", [f"%:{ATHENA}:%"]
    )


def test_blocklisted_excluded_and_ambiguous_vessels_are_not_imported(writer):
    writer.db.execute("INSERT INTO mmsi_blocklist (mmsi) VALUES (?)", [AFALES])
    writer.db.execute("UPDATE vessels SET ais_ship_type = 37 WHERE mmsi = ?", [MERLION])
    # A second vessel claiming APEX's call sign makes the call sign ambiguous.
    writer.db.execute(
        "INSERT INTO vessels (mmsi, callsign, ais_ship_type) VALUES (412999999, 'CQ2536', 70)"
    )
    result = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-1")
    assert set(calls(writer)) == {ATHENA}
    assert result["unmatched"]["no_mmsi_match"] >= 3


def test_dry_run_counts_without_writing(writer):
    result = hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="dry", dry_run=True)
    assert result["inserted"] == 4
    assert not calls(writer)
    assert not read_rows(writer.db, "SELECT * FROM ports")


def test_writer_refuses_detected_calls_as_imports(writer):
    call = PortCall(call_id="x", mmsi=APEX, port_id="UN:HKHKG", arrival_ts=utc(2026, 12, 2),
                    detection_source="LOCAL_GEOFENCE")
    with pytest.raises(ValueError):
        write_imported_calls(writer.db, [call], source="hk_mardep", source_file=None,
                             licence="", run_id="x")


def test_run_returns_when_disabled():
    asyncio.run(hk_mardep.run(None, Settings(_env_file=None, hk_mardep_enable=False)))


def test_imported_calls_reach_the_lake_export(tmp_path):
    from app.db.lake_flusher import EVENTS, LakeFlusher

    settings = Settings(_env_file=None, duckdb_path=tmp_path / "lake.duckdb",
                        lake_path=tmp_path / "lake", r2_account_id="")
    writer = BatchWriter.open(settings)
    try:
        writer.db.executemany(
            "INSERT INTO vessels (mmsi, imo, callsign, ais_ship_type) VALUES (?, ?, ?, ?)", VESSELS
        )
        hk_mardep.import_feeds(writer.db, contents(*ALL), run_id="run-1")
        LakeFlusher(writer, settings).export(
            "port_calls", "events/port_calls.parquet", EVENTS["port_calls"]
        )
        exported = read_rows(
            writer.db, "SELECT DISTINCT detection_source, count(*) AS n FROM read_parquet(?) "
            "GROUP BY 1", [str(tmp_path / "lake" / "events" / "port_calls.parquet")],
        )
        assert exported == [{"detection_source": "HK_MARDEP", "n": 4}]
    finally:
        writer.db.close()


def test_run_imports_and_lists_the_feed_while_it_works(writer, monkeypatch):
    from app.state.live_store import LiveStore

    store = LiveStore(writer)
    seen = []

    async def fetch(client):
        return contents(*ALL)

    async def sleep(delay):
        seen.append(set(store.active_feeds))
        raise asyncio.CancelledError

    monkeypatch.setattr(hk_mardep, "fetch", fetch)
    monkeypatch.setattr(hk_mardep.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(hk_mardep.run(store, Settings(_env_file=None, hk_mardep_enable=True)))
    assert seen == [{"hk_mardep"}]
    assert "hk_mardep" not in store.active_feeds
    assert set(calls(writer)) == {AFALES, APEX, MERLION, ATHENA}
