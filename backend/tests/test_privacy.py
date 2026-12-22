"""Privacy filter, MMSI blocklist, lake retention. Every test uses its own temporary DuckDB."""

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import blocklist
from app.config import R2_BUCKET_NAME, Settings
from app.db import lake_flusher
from app.db.connection import read_rows
from app.db.lake_flusher import EVENTS, REFERENCES, LakeFlusher
from app.db.r2 import R2Client
from app.db.writer import BatchWriter
from app.ingestion import barentswatch, digitraffic, openwaters
from app.ingestion.replay import positions, replay_store
from app.main import create_app
from app.privacy import PrivacyFilter
from app.schemas import AISPosition, Port, PortCall, VesselAnomaly, VesselLatestState, VesselStatic
from app.state.live_store import LiveStore

MMSI = 230031000
NOW = datetime.now(UTC)
CARGO = 70


def settings_for(tmp_path, **extra):
    return Settings(
        **{
            "_env_file": None,
            "duckdb_path": tmp_path / "test.duckdb",
            "lake_path": tmp_path / "lake",
            "blocklist_spool_dir": tmp_path / "spool",
            "r2_account_id": "",
            "enable_digitraffic": False,
        } | extra
    )


@pytest.fixture
def env(tmp_path):
    settings = settings_for(tmp_path)
    writer = BatchWriter.open(settings)
    try:
        yield settings, writer, LiveStore(writer)
    finally:
        writer.db.close()


def fix(mmsi=MMSI, ts=NOW, **extra):
    return AISPosition(
        mmsi=mmsi, ts=ts, latitude=60, longitude=24, sog_knots=5, source="digitraffic", **extra
    )


def snapshot(mmsi=MMSI, ts=NOW):
    return VesselLatestState.model_validate(fix(mmsi, ts).model_dump(exclude={"eta_raw"}))


def static(mmsi=MMSI, ship_type=CARGO, **extra):
    return VesselStatic(mmsi=mmsi, ais_ship_type=ship_type, **({"name": "Fixture"} | extra))


def flush(writer):
    asyncio.run(writer._flush())


def count(writer, table, mmsi=MMSI):
    return read_rows(writer.db, f"SELECT count(*) AS n FROM {table} WHERE mmsi = ?", [mmsi])[0]["n"]


# ---- the rules ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "rule"),
    [
        ({"ship_type": 35}, "military"),
        ({"ship_type": 36}, "leisure"),
        ({"ship_type": 37}, "leisure"),
        ({"class_b": True}, "class_b"),
        ({"class_b": True, "ship_type": CARGO}, "class_b"),
        ({"mmsi": 992111000}, "not_a_vessel"),
        ({"mmsi": 111232511}, "not_a_vessel"),
        ({"mmsi": 970123456}, "not_a_vessel"),
        ({"mmsi": 123_456_789}, "blocklist"),
        ({"ship_type": CARGO}, None),
        ({"ship_type": None}, None),
        ({"ship_type": 30}, None),
    ],
)
def test_each_rule_and_its_counter(kwargs, rule):
    privacy = PrivacyFilter(blocklist=[123_456_789])
    assert privacy.evaluate(**({"mmsi": MMSI} | kwargs)) == rule
    assert sum(privacy.dropped.values()) == (rule is not None)
    if rule:
        assert privacy.metrics()[rule] == 1


def test_class_b_mmsi_is_remembered_across_feeds():
    privacy = PrivacyFilter()
    assert privacy.evaluate(MMSI, class_b=True) == "class_b"
    assert privacy.evaluate(MMSI, ship_type=CARGO) == "class_b"
    assert privacy.metrics()["class_b"] == 2


def test_unknown_ship_type_is_held_out_until_static_data_confirms(env):
    _, writer, store = env
    store.position(fix())
    assert MMSI not in store.latest and not writer._pending["positions"]
    assert store.privacy.metrics()["held_unknown_type"] == 1
    store.vessel(static(ship_type=None, name="Unknown type"), "HELSINKI", None)
    assert MMSI not in store.vessels and not writer._pending["vessels"]
    store.vessel(static(), None, None)
    assert store.vessels[MMSI].name == "Fixture" and store.vessels[MMSI].ais_ship_type == CARGO
    assert store.latest[MMSI].latitude == 60 and len(writer._pending["positions"]) == 1
    assert MMSI not in store.held


@pytest.mark.parametrize("excluded", [35, 36, 37])
def test_excluded_type_is_dropped_and_stored_rows_are_purged(env, excluded):
    _, writer, store = env
    store.vessel(static(), None, None)
    store.position(fix())
    flush(writer)
    assert count(writer, "ais_positions") == 1 and MMSI in store.latest
    store.position(fix(ts=NOW + timedelta(seconds=1)))
    store.vessel(static(ship_type=excluded, last_updated_at=NOW), None, None)
    assert MMSI not in store.latest and MMSI not in store.vessels and MMSI not in store.tracks
    assert not writer._pending["positions"]
    flush(writer)
    for table in ("ais_positions", "vessel_latest_state", "vessels"):
        assert count(writer, table, MMSI) == 0
    store.position(fix(ts=NOW + timedelta(seconds=2)))
    assert MMSI not in store.latest
    assert store.privacy.dropped["military" if excluded == 35 else "leisure"] >= 2


def test_class_b_position_is_never_stored(env):
    _, writer, store = env
    store.vessel(static(), None, None)
    store.position(fix(), class_b=True)
    assert MMSI not in store.latest and not writer._pending["positions"]
    store.position(fix(ts=NOW + timedelta(seconds=1)))
    assert MMSI not in store.latest


def test_hydrate_purges_stored_excluded_and_untyped_vessels(env):
    _, writer, store = env
    leisure, untyped, good = 230031001, 230031002, 230031003
    for mmsi, ship_type in ((leisure, 37), (untyped, None), (good, CARGO)):
        writer.vessel(static(mmsi, ship_type))
        writer.position(fix(mmsi))
        writer.snapshot(snapshot(mmsi))
    flush(writer)
    fresh = LiveStore(writer)
    fresh.hydrate()
    assert set(fresh.latest) == {good} and set(fresh.vessels) == {good}
    flush(writer)
    assert read_rows(writer.db, "SELECT mmsi FROM vessels ORDER BY mmsi") == [{"mmsi": good}]
    assert read_rows(writer.db, "SELECT DISTINCT mmsi FROM ais_positions") == [{"mmsi": good}]


# ---- every connector ---------------------------------------------------------------------------


def test_digitraffic_mqtt_and_rest_apply_the_filter(env):
    _, _, store = env
    meta = {"timestamp": 1_796_912_051_000, "name": "BOAT", "shipType": 37, "destination": "X"}
    location = {"time": 1_796_912_051, "lat": 60.0, "lon": 24.0, "sog": 3, "navStat": 0}
    topic = "vessels-v2/{}/{}"
    digitraffic.ingest_message(store, topic.format(MMSI, "metadata"), json.dumps(meta))
    digitraffic.ingest_message(store, topic.format(MMSI, "location"), json.dumps(location))
    assert MMSI not in store.latest and MMSI not in store.vessels
    ok = MMSI + 1
    digitraffic.ingest_message(
        store, topic.format(ok, "metadata"), json.dumps(meta | {"shipType": CARGO}),
    )
    digitraffic.ingest_message(store, topic.format(ok, "location"), json.dumps(location))
    assert set(store.latest) == {ok}
    assert store.privacy.metrics()["leisure"] == 2

    def respond(request):
        if request.url.path.endswith("/locations"):
            def feature(mmsi):
                return {
                    "mmsi": mmsi, "type": "Feature",
                    "properties": {"timestampExternal": 1_796_912_051_000, "navStat": 0},
                    "geometry": {"type": "Point", "coordinates": [24.0, 60.0]},
                }
            return httpx.Response(200, json={
                "type": "FeatureCollection", "features": [feature(MMSI + 2), feature(MMSI + 3)],
            })
        return httpx.Response(200, json=[
            {"mmsi": MMSI + 2, "timestamp": 1_796_912_051_000, "shipType": 36, "name": "SAIL"},
            {"mmsi": MMSI + 3, "timestamp": 1_796_912_051_000, "shipType": 70, "name": "FERRY"},
        ])

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond), base_url="https://example.test/api/ais/v1/"
        ) as client:
            await digitraffic.bootstrap(client, store, "vessels")
            await digitraffic.bootstrap(client, store, "locations")

    asyncio.run(run())
    assert set(store.latest) == {ok, MMSI + 3}


BW_ROW = {
    "mmsi": MMSI, "msgtime": "2026-12-11T00:00:00Z", "latitude": 60, "longitude": 24,
    "speedOverGround": 5, "navigationalStatus": 0, "name": "Fixture", "shipType": CARGO,
}


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"shipType": 37}, "leisure"),
        ({"shipType": 35}, "military"),
        ({"messageType": 18}, "class_b"),
        ({"messageType": 19}, "class_b"),
        ({"mmsi": 992111000}, "not_a_vessel"),
    ],
)
def test_barentswatch_applies_the_filter(env, overrides, rule):
    _, writer, store = env
    row = BW_ROW | overrides
    barentswatch.ingest(row, store)
    assert row["mmsi"] not in store.latest and row["mmsi"] not in store.vessels
    assert not writer._pending["positions"] and not writer._pending["vessels"]
    assert store.privacy.metrics()[rule] >= 1
    barentswatch.ingest(BW_ROW | {"mmsi": MMSI + 9, "messageType": 1}, store)
    assert set(store.latest) == {MMSI + 9}


@pytest.mark.parametrize("kind", [18, 19])
def test_openwaters_class_b_positions_are_dropped(env, kind):
    settings, writer, store = env
    store.vessel(static(), None, None)
    frame = {
        "type": "event", "mmsi": MMSI, "time": NOW.isoformat(),
        "message": {"MessageID": kind, "UserID": MMSI, "Latitude": 60, "Longitude": 24},
    }
    assert openwaters.ingest(frame, store, settings)
    assert MMSI not in store.latest and not writer._pending["positions"]
    assert store.privacy.metrics()["class_b"] == 1


@pytest.mark.parametrize(
    ("ship_type", "rule"), [(35, "military"), (36, "leisure"), (37, "leisure")]
)
def test_openwaters_static_types_and_class_a_pass(env, ship_type, rule):
    settings, _, store = env
    base = {"type": "event", "mmsi": MMSI, "time": NOW.isoformat()}
    message = {"MessageID": 5, "UserID": MMSI, "Name": "BOAT", "Type": ship_type}
    openwaters.ingest(base | {"message": message}, store, settings)
    assert MMSI not in store.vessels
    assert store.privacy.metrics()[rule] == 1
    position = {"MessageID": 1, "UserID": MMSI, "Latitude": 60, "Longitude": 24}
    openwaters.ingest(base | {"message": position}, store, settings)
    assert MMSI not in store.latest

    other = base | {"mmsi": MMSI + 1}
    openwaters.ingest(other | {"message": message | {"UserID": MMSI + 1, "Type": CARGO}},
                      store, settings)
    openwaters.ingest(other | {"message": position | {"UserID": MMSI + 1}}, store, settings)
    assert MMSI + 1 in store.latest


def test_openwaters_message_24_is_class_b(env):
    settings, _, store = env
    frame = {
        "type": "event", "mmsi": MMSI, "time": NOW.isoformat(),
        "message": {
            "MessageID": 24, "UserID": MMSI, "PartNumber": 0, "ReportA": {"Name": "PRIVATE"},
        },
    }
    openwaters.ingest(frame, store, settings)
    assert MMSI not in store.vessels and store.privacy.metrics()["class_b"] == 1


def test_replay_file_and_replay_store_apply_the_filter(env, tmp_path):
    _, _, store = env
    path = tmp_path / "dma.csv"
    path.write_text(
        "# Timestamp,Type of mobile,MMSI,Latitude,Longitude,Navigational status,SOG,Ship type\n"
        "10/12/2026 07:25:00,Class A,230031000,60,24,Moored,0,Cargo\n"
        "10/12/2026 07:26:00,Class B,230031001,60,24,Moored,0,Undefined\n"
        "10/12/2026 07:27:00,Class A,230031002,60,24,Moored,0,Pleasure\n"
        "10/12/2026 07:28:00,Class A,230031003,60,24,Moored,0,Sailing\n"
        "10/12/2026 07:29:00,Class A,230031004,60,24,Moored,0,Military\n"
    )
    assert [fix.mmsi for fix in positions(path)] == [230031000]
    store.privacy.blocked.add(230031000)
    replay = replay_store(store)
    store.vessels[230031000] = static(230031000)
    replay.position(next(positions(path)))
    assert 230031000 not in replay.latest and store.privacy.metrics()["blocklist"] == 1


# ---- blocklist ---------------------------------------------------------------------------------


def insert_rows(writer, mmsi):
    writer.vessel(static(mmsi))
    writer.position(fix(mmsi))
    writer.snapshot(snapshot(mmsi))
    writer.anomaly(VesselAnomaly(
        event_id=f"a{mmsi}", mmsi=mmsi, event_type="AIS_DARK_GAP", severity="LOW", detected_ts=NOW,
    ))
    writer.call(PortCall(
        call_id=f"c{mmsi}", mmsi=mmsi, port_id="UN:FIHEL", arrival_ts=NOW - timedelta(hours=4),
        departure_ts=NOW - timedelta(hours=3), detection_source="LOCAL_GEOFENCE",
    ))
    flush(writer)
    writer.serialized(lambda db: db.execute(
        "INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts, "
        "arrival_ts, actual_sailed_km, actual_sailed_nm, intensity_source) "
        "VALUES (?, ?, 'UN:A', 'UN:B', ?, ?, 1, 1, 'AIS_PHYSICS')",
        [f"v{mmsi}", mmsi, NOW - timedelta(hours=2), NOW - timedelta(hours=1)],
    ))
    writer.serialized(lambda db: db.execute(
        "INSERT INTO port_call_provenance VALUES (?, 'dma_ais', 'f', 'l', now(), 'r')",
        [f"c{mmsi}"],
    ))


TABLES = ("ais_positions", "vessel_latest_state", "vessels", "port_calls", "vessel_anomalies",
          "voyages")


def test_blocklisted_mmsi_is_dropped_at_ingestion_and_purged_everywhere(env):
    _, writer, store = env
    other = MMSI + 5
    for mmsi in (MMSI, other):
        insert_rows(writer, mmsi)
    store.hydrate()
    assert {MMSI, other} <= set(store.latest)

    writer.add_blocklist([blocklist.make_entry(MMSI, "owner request", "email")])
    store.apply_blocklist(writer.blocklisted())
    result = blocklist.run_purge(writer, env[0], lake=False)
    assert result["blocklisted"] == 1
    for table in TABLES:
        assert count(writer, table, MMSI) == 0, table
        assert count(writer, table, other) == 1, table
    assert read_rows(writer.db, "SELECT count(*) AS n FROM port_call_provenance") == [{"n": 1}]
    assert MMSI not in store.latest and other in store.latest

    store.vessel(static(), None, None)
    store.position(fix(ts=NOW + timedelta(seconds=9)))
    assert MMSI not in store.latest and MMSI not in store.vessels
    assert not writer._pending["positions"]
    assert store.privacy.metrics()["blocklist"] >= 2
    row = read_rows(writer.db, "SELECT * FROM mmsi_blocklist")[0]
    assert (row["mmsi"], row["reason"], row["source"]) == (MMSI, "owner request", "email")
    assert row["requested_at"] is not None and row["added_at"] is not None


def test_blocklist_survives_restart_and_hides_stored_rows_in_api_responses(tmp_path):
    settings = settings_for(tmp_path)
    writer = BatchWriter.open(settings)
    try:
        writer.write_ports([Port(
            port_id="UN:FIHEL", name="Helsinki", country_code="FI", latitude=60.17,
            longitude=24.95, source="UNLOCODE",
        )])
        insert_rows(writer, MMSI)
        insert_rows(writer, MMSI + 1)
        # Rows are present but the MMSI is blocked: every API answer must still hide them.
        writer.add_blocklist([blocklist.make_entry(MMSI, "test", "test")])
    finally:
        writer.db.close()

    with TestClient(create_app(settings)) as client:
        assert [v["mmsi"] for v in client.get("/api/vessels").json()] == [MMSI + 1]
        assert client.get(f"/api/vessels/{MMSI}").status_code == 404
        assert client.get(f"/api/vessels/{MMSI}/track").json() == []
        assert client.get(f"/api/vessels/{MMSI}/history").status_code == 404
        assert client.get(f"/api/vessels/{MMSI + 1}").status_code == 200
        calls = client.get("/api/ports/UN:FIHEL/calls").json()
        assert [call["mmsi"] for call in calls] == [MMSI + 1]
        assert {a["mmsi"] for a in client.get("/api/anomalies").json()} == {MMSI + 1}
        assert {v["mmsi"] for v in client.get("/api/voyages").json()} == {MMSI + 1}
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"action": "subscribe", "bbox": [-180, -90, 180, 90]})
            assert [v["mmsi"] for v in ws.receive_json()["upserts"]] == [MMSI + 1]
        assert client.get("/api/health").json()["privacy_dropped"]["blocklist"] >= 0
        paths = client.get("/openapi.json").json()["paths"]
        assert not [path for path in paths if "blocklist" in path]
        assert all(set(methods) <= {"get", "post"} for methods in paths.values())
        assert "/api/blocklist" not in paths and client.post("/api/blocklist").status_code == 404


def test_lake_exports_exclude_blocklisted_mmsis(env):
    settings, writer, _ = env
    for mmsi in (MMSI, MMSI + 1):
        insert_rows(writer, mmsi)
    writer.add_blocklist([blocklist.make_entry(MMSI, "test", "test")])
    lake = LakeFlusher(writer, settings)
    base = Path(settings.lake_base_uri)
    for folder, datasets in (("reference", REFERENCES), ("events", EVENTS)):
        for name in datasets:
            if name in {"vessels", "port_calls", "voyages"}:
                lake.export(name, f"{folder}/{name}.parquet", datasets[name])
                rows = read_rows(
                    writer.db, "SELECT mmsi FROM read_parquet(?)",
                    [str(base / f"{folder}/{name}.parquet")],
                )
                assert {row["mmsi"] for row in rows} == {MMSI + 1}, name
    lake.snapshot()
    snapshot = json.loads((base / "live/latest_snapshot.json").read_text())
    assert [v["mmsi"] for v in snapshot["upserts"]] == [MMSI + 1]


def test_lake_export_of_vessels_drops_excluded_types(env):
    settings, writer, _ = env
    for mmsi, ship_type in ((1, CARGO), (2, 37), (3, 36), (4, 35), (5, None)):
        writer.vessel(static(230_000_000 + mmsi, ship_type))
    flush(writer)
    lake = LakeFlusher(writer, settings)
    lake.export("vessels", "reference/vessels.parquet", REFERENCES["vessels"])
    rows = read_rows(
        writer.db, "SELECT mmsi FROM read_parquet(?)",
        [str(Path(settings.lake_base_uri) / "reference/vessels.parquet")],
    )
    assert rows == [{"mmsi": 230_000_001}]


def test_lake_partitions_are_rewritten_without_blocklisted_mmsis(env):
    settings, writer, _ = env
    old = NOW - timedelta(days=3)
    for mmsi in (MMSI, MMSI + 1):
        writer.position(fix(mmsi, old))
    flush(writer)
    lake = LakeFlusher(writer, settings)
    lake.flush(NOW)
    assert lake.partitions()
    assert lake.purge_mmsis([MMSI]) == 1
    rows = read_rows(
        writer.db, "SELECT mmsi FROM read_parquet(?, hive_partitioning = true)",
        [str(Path(settings.lake_base_uri) / "ais/*/*.parquet")],
    )
    assert rows == [{"mmsi": MMSI + 1}]
    assert lake.purge_mmsis([MMSI]) == 0


def test_cli_add_and_purge_end_to_end_without_running_service(tmp_path, monkeypatch, capsys):
    settings = settings_for(tmp_path)
    writer = BatchWriter.open(settings)
    try:
        insert_rows(writer, MMSI)
    finally:
        writer.db.close()
    monkeypatch.setenv("DUCKDB_PATH", str(settings.duckdb_path))
    monkeypatch.setenv("LAKE_PATH", str(tmp_path / "lake"))
    monkeypatch.setenv("BLOCKLIST_SPOOL_DIR", str(tmp_path / "spool"))
    monkeypatch.setattr(
        "sys.argv",
        ["blocklist", "add", "--mmsi", str(MMSI), "--reason", "owner request", "--source", "mail"],
    )
    blocklist.main()
    assert "Blocked" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["blocklist", "purge"])
    blocklist.main()
    assert '"blocklisted": 1' in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["blocklist", "add", "--mmsi", "12", "--reason", "x"])
    with pytest.raises(SystemExit):
        blocklist.main()
    writer = BatchWriter.open(settings)
    try:
        assert writer.blocklisted() == [MMSI]
        for table in TABLES:
            assert count(writer, table) == 0
    finally:
        writer.db.close()


def test_running_service_applies_spooled_requests(env):
    settings, writer, store = env
    insert_rows(writer, MMSI)
    store.hydrate()
    assert MMSI in store.latest
    blocklist.spool_entry(settings, blocklist.make_entry(MMSI, "owner request", "mail"))
    (settings.blocklist_spool / "broken.json").write_text("{not json")

    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(blocklist.sync(store, settings, stop))
        for _ in range(100):
            if MMSI not in store.latest and count(writer, "vessels") == 0:
                break
            await asyncio.sleep(0.05)
        stop.set()
        await task

    asyncio.run(run())
    assert MMSI not in store.latest and writer.blocklisted() == [MMSI]
    assert count(writer, "port_calls") == 0
    assert list(settings.blocklist_spool.iterdir()) == []
    store.position(fix(ts=NOW + timedelta(seconds=3)))
    assert MMSI not in store.latest


# ---- 30-day Bronze retention in the lake -------------------------------------------------------


def touch(base: Path, day: date, hour: int) -> str:
    key = f"ais/dt={day}/hour={hour:02d}.parquet"
    path = base / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"PAR1")
    return key


def watermark(writer, key):
    dataset = "ais_positions/" + key.removeprefix("ais/").removesuffix(".parquet")
    writer.serialized(lambda db: db.execute(
        "INSERT INTO lake_watermarks (dataset, last_flushed_ts, last_flush_uri, row_count) "
        "VALUES (?, now(), ?, 1)", [dataset, key],
    ))


def test_prune_deletes_partitions_older_than_thirty_days_only(env):
    settings, writer, _ = env
    base = Path(settings.lake_base_uri)
    today = NOW.date()
    old = [touch(base, today - timedelta(days=d), 3) for d in (31, 45, 400)]
    keep = [touch(base, today - timedelta(days=d), 3) for d in (0, 1, 29, 30)]
    (base / "reference").mkdir()
    (base / "reference/vessels.parquet").write_bytes(b"PAR1")
    for key in old + keep:
        watermark(writer, key)
    lake = LakeFlusher(writer, settings)
    assert lake.lake_retention == timedelta(days=30)
    assert lake.prune(NOW) == 3
    assert not any((base / key).exists() for key in old)
    assert all((base / key).exists() for key in keep)
    assert (base / "reference/vessels.parquet").exists()
    left = read_rows(writer.db, "SELECT count(*) AS n FROM lake_watermarks")[0]["n"]
    assert left == len(keep)
    assert lake.prune(NOW) == 0


def test_flush_runs_the_prune_and_retention_is_configurable(tmp_path):
    settings = settings_for(tmp_path, lake_retention_days=7)
    writer = BatchWriter.open(settings)
    try:
        base = Path(settings.lake_base_uri)
        old = touch(base, NOW.date() - timedelta(days=8), 0)
        recent = touch(base, NOW.date() - timedelta(days=6), 0)
        LakeFlusher(writer, settings).flush(NOW, strict=True)
        assert not (base / old).exists() and (base / recent).exists()
    finally:
        writer.db.close()


def test_hot_buffer_rows_are_not_touched_by_the_lake_prune(env):
    settings, writer, _ = env
    writer.position(fix(ts=NOW - timedelta(hours=1)))
    flush(writer)
    LakeFlusher(writer, settings).prune(NOW + timedelta(days=90))
    assert count(writer, "ais_positions") == 1


class FakeR2:
    objects: set[str]

    def __init__(self, settings):
        self.deleted = []

    def list(self, prefix):
        return sorted(key for key in FakeR2.objects if key.startswith(prefix))

    def delete(self, key):
        FakeR2.objects.discard(key)
        self.deleted.append(key)

    def close(self):
        pass


def test_prune_on_r2_lists_and_deletes_through_the_r2_client(tmp_path, monkeypatch):
    settings = settings_for(
        tmp_path, r2_account_id="acct", r2_access_key_id="id", r2_secret_access_key="secret",
    )
    assert settings.lake_base_uri == f"r2://{R2_BUCKET_NAME}"
    today = NOW.date()
    FakeR2.objects = {
        f"ais/dt={today - timedelta(days=40)}/hour=01.parquet",
        f"ais/dt={today - timedelta(days=2)}/hour=01.parquet",
        "reference/vessels.parquet",
        "live/latest_snapshot.json",
    }
    monkeypatch.setattr(lake_flusher, "R2Client", FakeR2)
    writer = SimpleNamespace(serialized=lambda operation: None)
    assert LakeFlusher(writer, settings).prune(NOW) == 1
    assert FakeR2.objects == {
        f"ais/dt={today - timedelta(days=2)}/hour=01.parquet",
        "reference/vessels.parquet",
        "live/latest_snapshot.json",
    }


def test_r2_client_signs_list_and_delete_requests_without_leaking_the_secret(tmp_path):
    settings = settings_for(
        tmp_path, r2_account_id="acct", r2_access_key_id="AKID", r2_secret_access_key="TOPSECRET",
    )
    seen = []
    listing = (
        '<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<IsTruncated>false</IsTruncated>"
        "<Contents><Key>ais/dt=2026-01-01/hour=00.parquet</Key></Contents></ListBucketResult>"
    )

    def respond(request):
        seen.append(request)
        return httpx.Response(200 if request.method == "GET" else 204, text=listing)

    client = R2Client(settings, transport=httpx.MockTransport(respond))
    assert client.list("ais/") == ["ais/dt=2026-01-01/hour=00.parquet"]
    client.delete("ais/dt=2026-01-01/hour=00.parquet")
    client.close()
    listed, deleted = seen
    assert listed.url.host == "acct.r2.cloudflarestorage.com"
    assert dict(listed.url.params) == {"list-type": "2", "prefix": "ais/"}
    assert deleted.method == "DELETE"
    expected = f"/{R2_BUCKET_NAME}/ais/dt%3D2026-01-01/hour%3D00.parquet"
    assert deleted.url.raw_path == expected.encode()
    for request in seen:
        assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKID/")
        assert "TOPSECRET" not in str(request.headers) and "TOPSECRET" not in str(request.url)
