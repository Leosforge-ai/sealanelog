import asyncio
import importlib.util
import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.ingestion import barentswatch, openwaters
from app.ingestion.source_licenses import COMMERCIAL_SAFE_SOURCES

ROW = {
    "mmsi": 257011940,
    "msgtime": "2026-12-11T00:00:00Z",
    "latitude": 69.5,
    "longitude": 17.7,
    "speedOverGround": 6.5,
    "courseOverGround": 356.7,
    "trueHeading": 511,
    "navigationalStatus": 5,
    "imoNumber": 9811000,
    "callSign": "TEST",
    "name": "Fixture",
    "destination": "Tromsø",
    "shipType": 70,
    "shipLength": 120,
    "shipWidth": 20,
    "draught": 54,
}


@pytest.fixture
def settings():
    return Settings(
        _env_file=None, barentswatch_enable=True,
        barentswatch_client_id="fixture-client", barentswatch_secret="fixture-secret",
    )


@pytest.mark.parametrize("name", ["BARENTSWATCH_CLIENT_SECRET", "BARENTSWATCH_SECRET"])
def test_barentswatch_secret_env_names(monkeypatch, name):
    monkeypatch.setenv(name, "fixture-secret")
    settings = Settings(_env_file=None, barentswatch_client_id="fixture-client")
    assert settings.barentswatch_secret.get_secret_value() == "fixture-secret"
    assert barentswatch.configured(settings)


def test_barentswatch_settings_and_token_cache(settings, monkeypatch):
    assert settings.barentswatch_secret_id is None
    monkeypatch.setenv("BARENTSWATCH_SECRET_ID", "fixture-metadata")
    settings = settings.model_copy(update={"barentswatch_secret_id": "fixture-metadata"})
    assert Settings(_env_file=None).barentswatch_secret_id == "fixture-metadata"
    assert "fixture-secret" not in repr(settings)
    assert "barentswatch" in COMMERCIAL_SAFE_SOURCES
    now = Mock(return_value=100)
    monkeypatch.setattr(barentswatch, "monotonic", now)
    posts = []

    def respond(request):
        assert request.url == settings.barentswatch_token_url
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
        assert parse_qs(request.content.decode()) == {
            "client_id": ["fixture-client"], "client_secret": ["fixture-secret"],
            "grant_type": ["client_credentials"], "scope": ["ais"],
        }
        posts.append(request)
        return httpx.Response(200, json={"access_token": str(len(posts)), "expires_in": 300})

    async def probe():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            auth = barentswatch.TokenCache(client, settings)
            assert await auth.headers() == {"Authorization": "Bearer 1"}
            now.return_value = 339
            assert await auth.headers() == {"Authorization": "Bearer 1"}
            now.return_value = 340
            assert await auth.headers() == {"Authorization": "Bearer 2"}

    asyncio.run(probe())


@pytest.mark.parametrize(
    "overrides", [{"barentswatch_enable": False}, {"barentswatch_client_id": ""}],
)
def test_barentswatch_skips_without_network(settings, monkeypatch, overrides):
    client = Mock(side_effect=AssertionError)
    monkeypatch.setattr(barentswatch.httpx, "AsyncClient", client)
    asyncio.run(barentswatch.run(Mock(), settings.model_copy(update=overrides)))
    client.assert_not_called()


def test_barentswatch_normalizes_native_fields():
    store = Mock()
    barentswatch.ingest(ROW, store)
    (position,) = store.position.call_args.args
    vessel, destination, _ = store.vessel.call_args.args
    assert (position.mmsi, position.ts.isoformat()) == (ROW["mmsi"], "2026-12-11T00:00:00+00:00")
    assert (position.latitude, position.longitude) == (69.5, 17.7)
    assert (position.sog_knots, position.cog_deg, position.heading_deg) == (6.5, 356.7, None)
    assert (position.nav_status, position.destination) == (5, destination)
    assert (vessel.imo, vessel.callsign, vessel.name, vessel.ais_ship_type) == (
        9811000, "TEST", "Fixture", 70,
    )
    assert (vessel.length_m, vessel.beam_m, vessel.draught_m) == (120, 20, 5.4)
    assert position.source == vessel.data_sources == "barentswatch"


@pytest.mark.parametrize("coords", [{"latitude": 91}, {"longitude": 181}])
def test_barentswatch_discards_sentinels(coords):
    store = Mock()
    with pytest.raises(ValidationError):
        barentswatch.ingest(ROW | coords, store)
    store.position.assert_not_called()
    store.vessel.assert_not_called()


def test_barentswatch_bootstraps_refreshes_401_and_cancels(settings, monkeypatch, caplog):
    calls = []
    active = set()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"bad fixture-token\n" + json.dumps(ROW).encode() + b"\n"
            await asyncio.Event().wait()

    async def respond(request):
        endpoint = request.url.path
        calls.append(endpoint)
        if endpoint == "/connect/token":
            token = f"fixture-token-{calls.count(endpoint)}"
            return httpx.Response(200, json={"access_token": token, "expires_in": 300})
        assert request.url.params == httpx.QueryParams(barentswatch.MODEL)
        if endpoint == "/v1/latest/combined":
            assert request.headers["Authorization"] == "Bearer fixture-token-1"
            return httpx.Response(200, json=[ROW])
        if calls.count(endpoint) == 1:
            return httpx.Response(401, text="fixture-token-1")
        assert request.headers["Authorization"] == "Bearer fixture-token-2"
        return httpx.Response(200, stream=Stream())

    async def probe():
        positions = asyncio.Queue()
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
        store = Mock(active_feeds=active)
        store.position.side_effect = positions.put_nowait
        task = asyncio.create_task(barentswatch.run(store, settings))
        try:
            async with asyncio.timeout(4):
                assert (await positions.get()).source == "barentswatch"
                assert (await positions.get()).source == "barentswatch"
                assert active == {"barentswatch"}
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not active

    with caplog.at_level(logging.WARNING):
        asyncio.run(probe())
    assert calls == [
        "/connect/token", "/v1/latest/combined", "/v1/combined", "/connect/token", "/v1/combined",
    ]
    assert "BarentsWatch dead letter" in caplog.text
    assert "fixture-token" not in caplog.text


def test_openwaters_preset_dimensions_and_ports(settings, monkeypatch):
    monkeypatch.setenv("OPENWATERS_BBOX", "")
    assert Settings(_env_file=None).openwaters_bbox is None
    boxes = openwaters.subscription(settings)["bbox"]
    assert len(boxes) == 60
    assert all(n - s == e - w == 2 for s, w, n, e in boxes)
    assert sum((n - s) * (e - w) for s, w, n, e in boxes) == 240

    def covered(lat, lon):
        return any(s <= lat <= n and w <= lon <= e for s, w, n, e in boxes)

    assert all(covered(*point) for point in [
        (51.95, 4.1), (51.27, 4.33), (53.53, 9.94), (31.26, 32.31),
        (25.01, 55.06), (1.26, 103.82), (31.36, 121.61), (30.63, 122.06),
        (33.74, -118.26), (-33.97, 151.22), (-33.91, 18.44),
    ])
    assert not any(covered(*point) for point in [(59.9, 10.7), (60.15, 24.9), (69.65, 18.96)])


def test_openwaters_legacy_multi_and_personal_area(monkeypatch):
    monkeypatch.setenv("OPENWATERS_BBOX", "[[50,0],[52,2]]")
    assert openwaters.subscription(Settings(_env_file=None))["bbox"] == [[50, 0, 52, 2]]
    monkeypatch.setenv("OPENWATERS_BBOX", "[[[1,2],[3,4]],[5,6,7,8]]")
    assert openwaters.subscription(Settings(_env_file=None))["bbox"] == [[1, 2, 3, 4], [5, 6, 7, 8]]
    settings = Settings(_env_file=None, openwaters_bbox=[(0, 0, 10, 39)])
    assert openwaters.subscription(settings)["bbox"] == [[0, 0, 10, 39]]
    settings.openwaters_bbox = [(0, 0, 10, 39.5)]
    with pytest.raises(ValueError, match="clear OPENWATERS_BBOX"):
        openwaters.subscription(settings)
    settings.openwaters_watchlist = [257011940, 257011940]
    assert openwaters.subscription(settings) == {"type": "subscribe", "mmsi": [257011940]}


@pytest.fixture
def smoke_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "smoke_live.py"
    spec = importlib.util.spec_from_file_location("smoke_live", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_smoke_mocked_no_secret_output(settings, smoke_module, monkeypatch, capsys):
    settings = settings.model_copy(update={"openwaters_api_key": SecretStr("test-key")})
    monkeypatch.setattr(smoke_module, "check_openwaters", AsyncMock(return_value="OK"))
    monkeypatch.setattr(
        smoke_module, "check_barentswatch", AsyncMock(side_effect=ValueError("fixture-secret"))
    )
    assert asyncio.run(smoke_module.smoke(settings)) == 1
    assert capsys.readouterr() == (
        "Open Waters: CONFIGURED\nOpen Waters check: OK\n"
        "BarentsWatch: CONFIGURED\n"
        "BarentsWatch check: FAIL (connectivity or authentication check failed)\nR2: UNSET\n",
        "",
    )


def test_smoke_openwaters_waits_for_subscription_ack(settings, smoke_module, monkeypatch):
    settings = settings.model_copy(update={"openwaters_api_key": SecretStr("test-key")})
    connection = AsyncMock()
    socket = connection.__aenter__.return_value
    socket.__aiter__.return_value = iter(['{"type":"welcome"}', '{"type":"ack"}'])
    connect = Mock(return_value=connection)
    monkeypatch.setattr(smoke_module.websockets, "connect", connect)
    assert asyncio.run(smoke_module.check_openwaters(settings)) == "OK"
    assert connect.call_args.kwargs["additional_headers"] == {"Authorization": "Bearer test-key"}
    assert len(json.loads(socket.send.call_args.args[0])["bbox"]) == 60


def test_smoke_r2_cleanup_targets_eu_endpoint(smoke_module, monkeypatch):
    settings = Settings(
        _env_file=None, r2_account_id="fixture-id", r2_access_key_id="fixture-access",
        r2_secret_access_key="fixture-secret",
        r2_endpoint_url="https://fixture-id.eu.r2.cloudflarestorage.com",
    )
    seen = []

    def respond(request):
        seen.append((request.method, request.url.host, request.url.path))
        assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(smoke_module.httpx, "Client", lambda **kwargs: client)
    smoke_module.delete_r2_probe(settings, "_healthcheck/run/_healthcheck.parquet")
    assert seen == [
        ("DELETE", "fixture-id.eu.r2.cloudflarestorage.com",
         "/openseawatch-data/_healthcheck/run/_healthcheck.parquet"),
    ]


@pytest.mark.parametrize("fail_copy", [False, True])
def test_r2_probe_cleanup_after_success_or_partial_write(smoke_module, monkeypatch, fail_copy):
    settings = Settings(
        _env_file=None, r2_account_id="fixture-id", r2_access_key_id="fixture-access",
        r2_secret_access_key="fixture-secret",
        r2_endpoint_url="https://fixture-id.eu.r2.cloudflarestorage.com",
    )
    writer = Mock()
    writer.serialized.side_effect = lambda operation: operation(writer.db)
    writer.db.execute.return_value.fetchone.return_value = (1,)
    open_writer = Mock(return_value=writer)
    copy = Mock(side_effect=OSError("fixture-secret") if fail_copy else None)
    delete = Mock()
    monkeypatch.setattr(smoke_module.BatchWriter, "open", open_writer)
    monkeypatch.setattr(smoke_module, "_copy", copy)
    monkeypatch.setattr(smoke_module, "delete_r2_probe", delete)
    result = asyncio.run(smoke_module.check_r2(settings))
    assert result == ("FAIL (R2 write or read failed)" if fail_copy else "OK")
    (probe_settings,) = open_writer.call_args.args
    assert probe_settings.database != settings.database
    assert probe_settings.r2_endpoint_url == settings.r2_endpoint_url
    _, uri, _, _ = copy.call_args.args
    key = uri.removeprefix("r2://openseawatch-data/")
    assert key.startswith("_healthcheck/") and key.endswith("/_healthcheck.parquet")
    delete.assert_called_once_with(settings, key)
    if not fail_copy:
        writer.db.execute.assert_called_with("SELECT probe FROM read_parquet(?)", [uri])
    writer.db.close.assert_called_once()
