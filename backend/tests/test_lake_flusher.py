import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.config import R2_BUCKET_NAME, Settings
from app.db import lake_flusher
from app.db.connection import read_rows
from app.db.lake_flusher import LakeFlusher
from app.db.writer import BatchWriter
from app.engines.emissions import METHOD_VERSION
from app.ingestion.enrichment import apply_sanctions, parse_sanctions
from app.ingestion.openwaters import ingest, subscription
from app.ingestion.replay import positions, replay_store, run_file
from app.main import create_app
from app.schemas import AISPosition, Port, VesselStatic
from app.state.live_store import LiveStore

MMSI = 514569000
NOW = datetime(2026, 12, 10, 12, 30, tzinfo=UTC)
OLD = NOW - timedelta(hours=5)


@pytest.fixture
def local(tmp_path):
    settings = Settings(
        _env_file=None,
        duckdb_path=tmp_path / "test.duckdb",
        hot_buffer_retention_hours=2,
        enable_digitraffic=False,
    )
    writer = BatchWriter.open(settings)
    try:
        yield settings, writer, LakeFlusher(writer, settings), Path(settings.lake_base_uri)
    finally:
        writer.db.close()


def point(ts, mmsi=MMSI, latitude=60):
    return AISPosition(
        mmsi=mmsi, ts=ts, latitude=latitude, longitude=24, sog_knots=0, source="digitraffic"
    )


def stage(writer, *points):
    for fix in points:
        writer.position(fix)
    asyncio.run(writer._flush())


def test_completed_hours_and_contract_exports(local):
    settings, writer, lake, base = local
    cutoff = NOW - timedelta(hours=2)
    stage(writer, point(OLD), point(cutoff - timedelta(seconds=1)), point(cutoff), point(NOW))
    lake.flush(NOW)
    lake.snapshot()
    assert [
        row["ts"] for row in read_rows(writer.db, "SELECT ts FROM ais_positions ORDER BY ts")
    ] == [
        cutoff.replace(tzinfo=None),
        NOW.replace(tzinfo=None),
    ]
    assert not (base / "ais/dt=2026-12-10/hour=12.parquet").exists()
    assert not (base / "ais/dt=2026-12-10/hour=08.parquet").exists()
    assert (base / "ais/dt=2026-12-10/hour=10.parquet").exists()
    assert json.loads((base / "live/latest_snapshot.json").read_text()) == {
        "type": "snapshot",
        "upserts": [],
        "removed": [],
    }

    uri = str(base / "ais/dt=2026-12-10/hour=07.parquet")
    assert read_rows(writer.db, "SELECT DISTINCT compression FROM parquet_metadata(?)", [uri]) == [
        {"compression": "ZSTD"}
    ]
    assert read_rows(
        writer.db, "SELECT mmsi, dt FROM read_parquet(?, hive_partitioning = true)", [uri]
    ) == [{"mmsi": MMSI, "dt": OLD.date()}]

    for path in (
        "reference/ports",
        "reference/vessels",
        "reference/thetis_mrv",
        "events/port_calls",
        "events/voyages",
    ):
        result = read_rows(
            writer.db, "SELECT count(*) AS n FROM read_parquet(?)", [str(base / f"{path}.parquet")]
        )
        assert result == [{"n": 0}]

    schema = read_rows(
        writer.db, "DESCRIBE FROM read_parquet(?)", [str(base / "events/voyages.parquet")]
    )
    expected = (
        dict.fromkeys(
            "voyage_id origin_port_id origin_unlocode dest_port_id dest_unlocode "
            "intensity_source boundary".split(),
            "VARCHAR",
        )
        | dict.fromkeys(
            "actual_sailed_km actual_sailed_nm avg_sog_knots ais_coverage_pct estimated_route_km "
            "estimated_voyage_ttw_t_co2 ttw_kg_co2_per_nm".split(),
            "DOUBLE",
        )
        | {
            "mmsi": "BIGINT",
            "imo": "BIGINT",
            "departure_ts": "TIMESTAMP",
            "arrival_ts": "TIMESTAMP",
            "mrv_reporting_year": "INTEGER",
            "commercial_safe": "BOOLEAN",
        }
    )
    assert {row["column_name"]: row["column_type"] for row in schema} == expected
    writer.db.close()
    with duckdb.connect(str(settings.database), read_only=True) as restarted:
        assert restarted.execute(
            """
            SELECT last_flushed_ts, last_flush_uri, row_count FROM lake_watermarks
            WHERE dataset = 'ais_positions/dt=2026-12-10/hour=07'
            """
        ).fetchone() == (datetime(2026, 12, 10, 8), uri, 1)


def test_failed_hour_does_not_prune_and_late_arrival_merges(local, monkeypatch):
    _, writer, lake, base = local
    other = OLD + timedelta(hours=2)
    stage(writer, point(OLD), point(other))
    original = lake_flusher._copy

    def fail_one_hour(db, uri, *args, **kwargs):
        if uri.endswith("hour=07.parquet"):
            raise OSError("disk write failure")
        return original(db, uri, *args, **kwargs)

    monkeypatch.setattr(lake_flusher, "_copy", fail_one_hour)
    lake.flush(NOW)
    assert read_rows(writer.db, "SELECT ts FROM ais_positions") == [
        {"ts": OLD.replace(tzinfo=None)}
    ]
    assert not (base / "ais/dt=2026-12-10/hour=07.parquet").exists()
    assert (base / "ais/dt=2026-12-10/hour=09.parquet").exists()
    monkeypatch.setattr(lake_flusher, "_copy", original)
    lake.flush(NOW)
    late = OLD + timedelta(minutes=5)
    stage(writer, point(OLD), point(late))
    lake.flush(NOW)
    lake.flush(NOW)
    assert not read_rows(writer.db, "SELECT * FROM ais_positions")
    assert lake.track(MMSI, OLD, include_lake=True) == [
        (24, 60, fix.replace(tzinfo=None), 0) for fix in (OLD, late, other)
    ]
    parquet = base / "ais/dt=2026-12-10/hour=07.parquet"
    assert read_rows(writer.db, "SELECT count(*) AS n FROM read_parquet(?)", [str(parquet)]) == [
        {"n": 2}
    ]


def test_retries_watermark_failure_and_filters_old_partitions(local, monkeypatch):
    _, writer, lake, base = local
    stage(writer, point(OLD), point(OLD + timedelta(hours=2)))
    original = lake_flusher._watermark

    def fail_once(db, name, *args, **kwargs):
        if name.endswith("/hour=07"):
            raise OSError("after parquet copy")
        return original(db, name, *args, **kwargs)

    monkeypatch.setattr(lake_flusher, "_watermark", fail_once)
    lake.flush(NOW)
    assert len(read_rows(writer.db, "SELECT * FROM ais_positions")) == 1
    assert (base / "ais/dt=2026-12-10/hour=07.parquet").is_file()
    monkeypatch.setattr(lake_flusher, "_watermark", original)
    lake.flush(NOW)
    # A query starting after hour 07 should not open that partition.
    (base / "ais/dt=2026-12-10/hour=07.parquet").unlink()
    recent = OLD + timedelta(hours=2)
    assert lake.track(MMSI, recent, include_lake=True) == [(24, 60, recent.replace(tzinfo=None), 0)]


def test_r2_configuration_requires_all_keys(tmp_path):
    partial = Settings(duckdb_path=tmp_path / "test.duckdb", r2_bucket="test")
    assert not partial.r2_enabled
    assert partial.lake_base_uri == str(tmp_path / "lake")
    full = Settings(
        duckdb_path=tmp_path / "test.duckdb",
        r2_bucket="test",
        r2_account_id="test-account",
        r2_access_key_id="test-id",
        r2_secret_access_key="test-key",
        r2_endpoint_url="https://r2.example.com:8443",
    )
    writer = BatchWriter.open(full)
    try:
        [secret] = read_rows(
            writer.db, "SELECT type, persistent FROM duckdb_secrets() WHERE name = 'r2_lake'"
        )
        assert secret == {"type": "r2", "persistent": False}
        assert full.lake_base_uri == "r2://test"
        [endpoint] = read_rows(
            writer.db, "SELECT contains(secret_string, 'endpoint=r2.example.com:8443') AS matched "
            "FROM duckdb_secrets() WHERE name = 'r2_lake'"
        )
        assert endpoint["matched"] is True
    finally:
        writer.db.close()


def test_known_sanctions_match_persists_and_excludes_secondary_matches(local):
    _, writer, lake, base = local
    store = LiveStore(writer)
    store.vessel(VesselStatic(mmsi=MMSI, ais_ship_type=70), None, None)
    store.position(point(NOW))
    store.vessel(VesselStatic(mmsi=230123456, imo=8518780, ais_ship_type=70), None, None)
    store.vessel(VesselStatic(mmsi=230123457, imo=1234567, ais_ship_type=70), None, None)
    contents = """type,caption,imo,risk,mmsi,datasets
VESSEL,JIE SHUN,IMO8518780,sanction,514569000,eu_journal_sanctions
VESSEL,Detained vessel,IMO1234567,mare.detained,230123457,port_state_controls
ORGANIZATION,Operator,IMO1234567,sanction,,eu_journal_sanctions
"""
    index = parse_sanctions(contents)
    apply_sanctions(store, index)
    apply_sanctions(store, index)
    assert store.vessels[MMSI].sanctioned
    assert store.vessels[230123456].sanctioned
    assert not store.vessels[230123457].sanctioned
    asyncio.run(writer._flush())
    assert read_rows(writer.db, "SELECT count(*) AS n FROM vessels WHERE sanctioned") == [{"n": 2}]
    assert read_rows(
        writer.db,
        "SELECT count(*) AS n FROM vessel_anomalies WHERE event_type = 'SANCTIONED_MATCH'",
    ) == [{"n": 2}]
    lake.snapshot()
    [snapshot] = json.loads((base / "live/latest_snapshot.json").read_text())["upserts"]
    assert snapshot["sanctioned"] is True


def test_dma_replay_persists_track_and_closed_port_call(local, tmp_path):
    _, writer, lake, base = local
    writer.write_ports(
        [
            Port(
                port_id="TEST",
                name="Test port",
                country_code="FI",
                latitude=60,
                longitude=24,
                source="TEST",
            ),
        ]
    )
    path = tmp_path / "dma.csv"
    path.write_text(
        "# Timestamp,MMSI,Latitude,Longitude,Navigational status,SOG,Heading\n"
        "10/12/2026 07:25:00,514569000,60,24,Moored,0,511\n"
        "10/12/2026 07:45:00,514569000,60,24,Moored,0,511\n"
        "10/12/2026 07:50:00,514569000,60,25,Under way,5,120\n"
        "10/12/2026 07:55:00,514569000,91,181,Under way,5,120\n"
    )
    live = LiveStore(writer)
    live.hydrate()
    live.vessel(VesselStatic(mmsi=MMSI, ais_ship_type=70), None, None)
    replay = replay_store(live)
    asyncio.run(run_file(path, 1_000_000, replay))
    asyncio.run(writer._flush())
    assert len(replay.track(MMSI)) == 3
    assert read_rows(writer.db, "SELECT count(*) AS n FROM ais_positions") == [{"n": 3}]
    [call] = read_rows(writer.db, "SELECT * FROM port_calls")
    assert call["detection_source"] == "LOCAL_GEOFENCE"
    assert call["dwell_hours"] == pytest.approx(25 / 60)
    assert call["departure_ts"] == datetime(2026, 12, 10, 7, 50)
    lake.flush(NOW)
    assert len(lake.track(MMSI, OLD - timedelta(minutes=5), include_lake=True)) == 3
    assert read_rows(
        writer.db, "SELECT port_id FROM read_parquet(?)", [str(base / "events/port_calls.parquet")]
    ) == [{"port_id": "TEST"}]


def test_noaa_geoparquet_point_geometry(local, tmp_path):
    _, writer, _, _ = local
    path = tmp_path / "noaa.parquet"
    writer.serialized(
        lambda db: db.execute(
            """
            COPY (SELECT 514569000 AS MMSI, TIMESTAMP '2026-12-10 07:30:00' AS BaseDateTime,
                         ST_Point(24.5, 60.2) AS geometry, 2.5 AS SOG)
            TO ? (FORMAT PARQUET)
            """,
            [str(path)],
        )
    )
    [fix] = list(positions(path))
    assert fix.source == "noaa_replay"
    assert (fix.longitude, fix.latitude, fix.ts, fix.sog_knots) == (24.5, 60.2, OLD, 2.5)


@pytest.mark.parametrize("tier", ["personal", "commercial"])
def test_openwaters_position_and_static_normalization(local, tier):
    settings, writer, _, _ = local
    settings = settings.model_copy(update={"openwaters_tier": tier})
    store = LiveStore(writer)
    store.vessel(VesselStatic(mmsi=MMSI, ais_ship_type=70), None, None)
    assert len(subscription(settings)["bbox"]) == 60
    settings.openwaters_watchlist = [MMSI]
    assert subscription(settings)["mmsi"] == [MMSI]
    frame = {"type": "event", "mmsi": MMSI, "time": NOW.isoformat(), "lat": 60, "lon": 24}
    assert ingest(
        frame
        | {
            "message": {
                "MessageID": 1,
                "UserID": MMSI,
                "Latitude": 60,
                "Longitude": 24,
                "TrueHeading": 511,
                "Sog": 102.3,
                "Cog": 360,
            }
        },
        store,
        settings,
    )
    assert store.latest[MMSI].heading_deg is None
    assert store.latest[MMSI].source == f"openwaters_{tier}"
    with pytest.raises(ValueError):
        ingest(
            frame | {"message": {"MessageID": 19, "Latitude": 91, "Longitude": 181}},
            store,
            settings,
        )
    assert ingest(
        frame
        | {
            "message": {
                "MessageID": 5,
                "ImoNumber": 8518780,
                "Name": "JIE SHUN@@",
                "Type": 70,
                "Dimension": {"A": 40, "B": 20, "C": 7, "D": 7},
            }
        },
        store,
        settings,
    )
    assert store.vessels[MMSI].imo == 8518780
    assert store.vessels[MMSI].length_m == 60
    assert f"openwaters_{tier}" in store.vessels[MMSI].data_sources.split(",")
    # Message 24 comes from a Class B transponder: dropped, and the vessel is forgotten.
    assert ingest(
        frame
        | {
            "time": (NOW + timedelta(seconds=1)).isoformat(),
            "message": {
                "MessageID": 24,
                "PartNumber": 1,
                "ReportB": {"CallSign": "TEST@"},
            },
        },
        store,
        settings,
    )
    assert MMSI not in store.vessels and MMSI not in store.latest
    assert store.privacy.dropped["class_b"] == 1


def test_api_track_unions_overlap_and_pruned_lake(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb",
        hot_buffer_retention_hours=2,
        enable_digitraffic=False,
    )
    now = datetime.now(UTC)
    old = now - timedelta(hours=4)
    retained = now - timedelta(hours=1, minutes=5)
    writer = BatchWriter.open(settings)
    try:
        stage(writer, point(old), point(retained))
        LakeFlusher(writer, settings).flush(now)
    finally:
        writer.db.close()
    with TestClient(create_app(settings)) as client:
        track = client.get(f"/api/vessels/{MMSI}/track", params={"hours": 6})
        assert track.status_code == 200
        assert track.json() == [
            [24, 60, fix.isoformat().replace("+00:00", "Z"), 0] for fix in (old, retained)
        ]
        assert len(client.get(f"/api/vessels/{MMSI}/track", params={"hours": 2}).json()) == 1
        health = client.get("/api/health").json()
        assert health["lake_mode"] == "local"
        assert health["lake_base_uri"] == settings.lake_base_uri
        assert health["last_lake_flush_ts"].endswith("Z")


def test_legacy_voyage_migration_defaults_false_on_each_open(tmp_path):
    settings = Settings(duckdb_path=tmp_path / "test.duckdb")
    with duckdb.connect(str(settings.database)) as legacy:
        migrations = Path(__file__).parents[1] / "app/db/migrations.sql"
        legacy.execute("\n".join(
            line for line in migrations.read_text().splitlines() if "commercial_safe" not in line
        ))
        legacy.execute(
            """
            INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,
                arrival_ts, actual_sailed_km, actual_sailed_nm, intensity_source)
            VALUES ('legacy', 514569000, 'a', 'b', timestamp '2026-12-09',
                timestamp '2026-12-10', 1, 0.54, 'AIS_PHYSICS')
            """
        )
    for _ in range(2):
        writer = BatchWriter.open(settings)
        try:
            assert read_rows(writer.db, "SELECT commercial_safe FROM voyages") == [
                {"commercial_safe": False},
            ]
        finally:
            writer.db.close()


def test_configuration_and_credentialed_cors(tmp_path, monkeypatch):
    from pydantic import ValidationError

    template = Path(__file__).parents[2] / ".env.example"
    settings = Settings(_env_file=template, duckdb_path=tmp_path / "test.duckdb",
                        enable_digitraffic=False)
    assert settings.r2_bucket == R2_BUCKET_NAME
    assert not settings.r2_enabled
    assert settings.openwaters_tier == "personal"
    assert {
        name for name in Settings.model_fields if name.endswith(("_api_token", "_api_key"))
    } == {"openwaters_api_key"}
    monkeypatch.setenv("OPENWATERS_TIER", "invalid")
    with pytest.raises(ValidationError, match="openwaters_tier"):
        Settings()
    headers = ("CF-Access-Client-Id", "CF-Access-Client-Secret", "CF-Access-Jwt-Assertion")
    with TestClient(create_app(settings)) as client:
        for origin in (
            "http://localhost:5173",
            "https://sealanelog.pages.dev",
            "https://preview.sealanelog.pages.dev",
            "https://sealanelog.leosforge.xyz",
        ):
            preflight = client.options("/api/voyages/context", headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": ", ".join(headers),
            })
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == origin
            assert preflight.headers["access-control-allow-credentials"] == "true"
            assert all(
                name.lower() in preflight.headers["access-control-allow-headers"].lower()
                for name in headers
            )
            response = client.get("/api/health", headers={
                "Origin": origin, "Cookie": "CF_Authorization=test-fixture",
                **dict.fromkeys(headers, "test-fixture"),
            })
            assert response.headers["access-control-allow-origin"] == origin
            assert response.headers["access-control-allow-credentials"] == "true"
            assert "Origin" in response.headers["vary"]
            assert "test-fixture" not in response.text
            assert response.json()["lake_mode"] == "local"
        denied = "https://sealanelog.leosforge.xyz.example.org"
        assert client.options("/api/health", headers={
            "Origin": denied, "Access-Control-Request-Method": "GET",
        }).status_code == 400
        assert "access-control-allow-origin" not in client.get(
            "/api/health", headers={"Origin": denied}
        ).headers
        assert set(client.get("/openapi.json").json()["paths"]) >= {
            "/api/health", "/api/vessels", "/api/vessels/{mmsi}",
            "/api/vessels/{mmsi}/track", "/api/ports", "/api/ports/{port_id}/calls",
            "/api/anomalies", "/api/recognize/image", "/api/replay",
            "/api/voyages", "/api/voyages/context",
        }
        assert client.get("/api/replay").json()["configured"] is False


def test_no_voyage_export_while_an_emission_method_run_is_open(local):
    # Legs would be exported under two method versions; the export waits for the run.
    settings, writer, lake, base = local
    writer.db.execute("INSERT INTO emission_method_runs (version, started_at) VALUES (?, ?)",
                      [METHOD_VERSION, NOW.replace(tzinfo=None)])  # fmt: skip
    lake.flush(NOW)
    assert not (base / "events/voyages.parquet").exists()
    assert (base / "events/port_calls.parquet").exists()
    writer.db.execute("UPDATE emission_method_runs SET finished_at = ?",
                      [NOW.replace(tzinfo=None)])  # fmt: skip
    lake.flush(NOW)
    assert (base / "events/voyages.parquet").exists()


def test_an_interrupted_older_method_run_does_not_hold_the_export(local):
    settings, writer, lake, base = local
    writer.db.execute("INSERT INTO emission_method_runs (version, started_at, finished_at)"
                      " VALUES (?, ?, NULL), (?, ?, ?)",
                      [METHOD_VERSION - 1, NOW.replace(tzinfo=None), METHOD_VERSION]
                      + [NOW.replace(tzinfo=None)] * 2)  # fmt: skip
    lake.flush(NOW)
    assert (base / "events/voyages.parquet").exists()


def test_the_export_checks_the_method_run_under_the_same_lock_as_the_copy(local, monkeypatch):
    # A run starting between the check and the copy would let a mixed export through.
    from app.db import lake_flusher

    settings, writer, lake, base = local
    calls = []
    real = lake_flusher._copy

    def copy(db, *args, **kwargs):
        calls.append(db.execute("SELECT count(*) FROM emission_method_runs").fetchone()[0])
        return real(db, *args, **kwargs)

    def starts_run(db):
        db.execute("INSERT INTO emission_method_runs (version, started_at) VALUES (?, now())",
                   [METHOD_VERSION])
        return lake_flusher.method_run_open(db)

    monkeypatch.setattr(lake_flusher, "_copy", copy)
    lake.export("voyages", "events/voyages.parquet", lake_flusher.EVENTS["voyages"],
                unless=starts_run)
    assert not (base / "events/voyages.parquet").exists() and calls == []
