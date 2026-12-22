import asyncio
import importlib.util
import json
import logging
import math
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import R2_BUCKET_NAME, Settings
from app.ingestion import barentswatch, openwaters
from app.ingestion.source_licenses import COMMERCIAL_SAFE_SOURCES
from app.ingestion.supervisor import supervise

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
        store.position.side_effect = lambda position, **_: positions.put_nowait(position)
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
    settings = Settings(_env_file=None, openwaters_bbox=[(0, 0, 10, 40)])
    assert openwaters.subscription(settings)["bbox"] == [[0, 0, 10, 40]]
    settings.openwaters_bbox = [(0, 0, 10, 40.5)]
    with pytest.raises(ValueError, match="clear OPENWATERS_BBOX"):
        openwaters.subscription(settings)
    settings.openwaters_watchlist = [257011940, 257011940]
    assert openwaters.subscription(settings) == {"type": "subscribe", "mmsi": [257011940]}


def test_openwaters_wide_preset_boxes_and_ports(monkeypatch):
    from app.ingestion.presets import GLOBAL_PORTS_WIDE

    monkeypatch.setenv("OPENWATERS_PRESET", "global_ports_wide")
    boxes = openwaters.subscription(Settings(_env_file=None))["bbox"]
    assert boxes == [list(box) for box in GLOBAL_PORTS_WIDE] and len(boxes) == 140
    assert all(-90 <= s < n <= 90 and -180 <= w < e <= 180 for s, w, n, e in boxes)
    total = math.fsum((n - s) * (e - w) for s, w, n, e in boxes)
    assert total == pytest.approx(399.3825) and total <= openwaters.FALLBACK_AREA
    for i, (s1, w1, n1, e1) in enumerate(boxes):
        for s2, w2, n2, e2 in boxes[i + 1:]:
            assert min(n1, n2) <= max(s1, s2) or min(e1, e2) <= max(w1, w2)

    def covered(lat, lon):
        return any(s <= lat <= n and w <= lon <= e for s, w, n, e in boxes)

    assert all(covered(*point) for point in [
        (-23.95, -46.3), (-24.15, -46.15), (-25.5, -48.52), (-22.9, -43.17),  # Santos, Rio
        (-13.0, -38.48), (-12.78, -38.5), (-12.75, -38.62),  # Salvador, Aratu, Madre de Deus
        (42.23, -8.75), (43.37, -8.4), (43.56, -5.7), (43.45, -3.78), (37.15, -6.9),  # Spain
        (36.53, -6.29), (37.57, -0.97), (39.97, 0.02), (41.08, 1.22), (39.55, 2.63),
        (28.13, -15.4), (28.47, -16.23), (36.13, -5.43), (39.44, -0.3), (41.35, 2.17),
        (51.95, 4.1), (49.48, 0.1), (53.53, 9.94), (1.26, 103.82), (22.3, 114.15),
        (35.45, 139.75), (33.74, -118.26), (29.35, -94.75), (-33.97, 151.22),
    ])
    assert not any(covered(*point) for point in [
        (59.9, 10.7), (60.15, 24.9), (69.65, 18.96), (59.9, 30.0),  # Nordic, St Petersburg
        (31.36, 121.61), (21.5, 39.15), (6.45, 3.4), (-4.05, 39.67), (3.0, 101.3),
    ])
    # Digitraffic and BarentsWatch already cover these waters live.
    assert not any(n > 57.25 and e > 17 for s, w, n, e in boxes)
    assert not any(n > 56.25 and w < 8.5 and e > 1.5 for s, w, n, e in boxes)


def test_openwaters_area_cap_follows_the_welcome_claim():
    settings = Settings(_env_file=None, openwaters_bbox=[(0, 0, 10, 40)])
    assert openwaters.subscription(settings, {"area": 400})["bbox"] == [[0, 0, 10, 40]]
    settings.openwaters_bbox = [(0, 0, 10, 40.5)]
    for limits in ({"area": 400}, None):
        with pytest.raises(ValueError, match="over the 400 allowed"):
            openwaters.subscription(settings, limits)
    settings.openwaters_bbox = [(-60, -100, 60, 100)]
    assert openwaters.subscription(settings, {"rate": 200, "conns": 5})["bbox"]
    with pytest.raises(ValueError, match="over the 100 allowed"):
        openwaters.subscription(settings, {"area": 100})
    commercial = settings.model_copy(update={"openwaters_tier": "commercial"})
    assert openwaters.area_cap(commercial, None) is None
    assert openwaters.area_cap(settings, None) == 400


def test_openwaters_welcome_logs_tier_without_subject(caplog):
    frame = {
        "type": "welcome", "sub": "ed25519:fixture-subject", "role": "personal",
        "feeder": True, "limits": {"conns": 5, "rate": 200, "mmsis": 200},
    }
    with caplog.at_level(logging.INFO, logger="app.ingestion.openwaters"):
        assert openwaters.welcome_limits(frame) == {"conns": 5, "rate": 200, "mmsis": 200}
    assert "role=personal feeder=True" in caplog.text and '"rate": 200' in caplog.text
    assert "fixture-subject" not in caplog.text
    assert openwaters.welcome_limits({"type": "welcome", "limits": None}) == {}


def test_openwaters_rate_watch_warns_when_seconds_hit_the_cap(caplog):
    now = [100.0]
    watch = openwaters.RateWatch(3, clock=lambda: now[0], window=10)
    with caplog.at_level(logging.WARNING):
        for second in range(10):
            now[0] = 100.0 + second
            for _ in range(2):
                watch.event()
        now[0] = 110.0
        watch.event()
        assert "thinned" not in caplog.text
        for second in range(11, 21):
            now[0] = second + 100.0
            for _ in range(3 if second in (12, 15) else 1):
                watch.event()
    assert "likely thinned: 2 s of the last 10 s reached the 3 msg/s cap" in caplog.text


def _fake_openwaters(monkeypatch, frames):
    connection = AsyncMock()
    socket = connection.__aenter__.return_value
    socket.recv.side_effect = [*frames, asyncio.CancelledError()]
    monkeypatch.setattr(openwaters.websockets, "connect", Mock(return_value=connection))
    ingested = []
    monkeypatch.setattr(
        openwaters, "ingest", lambda frame, store, settings: ingested.append(frame) or True
    )
    return socket, ingested


def test_openwaters_run_subscribes_after_the_welcome(monkeypatch, caplog):
    settings = Settings(
        _env_file=None, openwaters_api_key="fixture-key", openwaters_preset="global_ports_wide",
    )
    event = json.dumps({"type": "event", "mmsi": 1})
    welcome = json.dumps({"type": "welcome", "role": "personal", "feeder": False,
                          "limits": {"area": 400, "rate": 50}})
    socket, ingested = _fake_openwaters(monkeypatch, [welcome, event])
    store = Mock(active_feeds=set(), openwaters_streams={})
    with caplog.at_level(logging.INFO, logger="app.ingestion.openwaters"):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(openwaters.run(store, settings))
    assert len(json.loads(socket.send.call_args.args[0])["bbox"]) == 140
    assert ingested == [{"type": "event", "mmsi": 1}]
    assert "role=personal" in caplog.text and "fixture-key" not in caplog.text

    socket, ingested = _fake_openwaters(monkeypatch, [event])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(openwaters.run(store, settings))
    assert socket.send.call_count == 1 and ingested == [{"type": "event", "mmsi": 1}]


def test_openwaters_run_stops_when_boxes_exceed_the_claim(monkeypatch, caplog):
    settings = Settings(
        _env_file=None, openwaters_api_key="fixture-key", openwaters_tier="commercial",
        openwaters_bbox=[(0, 0, 20, 25)],
    )
    welcome = json.dumps({"type": "welcome", "role": "personal", "limits": {"area": 400}})
    socket, _ = _fake_openwaters(monkeypatch, [welcome])
    with caplog.at_level(logging.ERROR):
        asyncio.run(openwaters.run(Mock(active_feeds=set(), openwaters_streams={}), settings))
    socket.send.assert_not_called()
    assert "Open Waters stopped: Open Waters boxes cover 500 square degrees" in caplog.text

    welcome = json.dumps({"type": "welcome", "role": "feeder", "limits": {"rate": 200}})
    socket, _ = _fake_openwaters(monkeypatch, [welcome])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(openwaters.run(Mock(active_feeds=set(), openwaters_streams={}), settings))
    assert json.loads(socket.send.call_args.args[0])["bbox"] == [[0, 0, 20, 25]]


def test_openwaters_split_balances_wide_preset_over_two_streams(monkeypatch, caplog):
    from app.ingestion.presets import GLOBAL_PORTS_WIDE, GLOBAL_PORTS_WIDE_WEIGHTS

    assert len(GLOBAL_PORTS_WIDE_WEIGHTS) == len(GLOBAL_PORTS_WIDE)
    settings = Settings(_env_file=None, openwaters_preset="global_ports_wide",
                        openwaters_streams=2)
    requests = openwaters.plan(settings, {"area": 400, "conns": 2}, 2)
    assert len(requests) == 2
    groups = [request["bbox"] for request in requests]
    flat = [tuple(box) for group in groups for box in group]
    assert sorted(flat) == sorted(GLOBAL_PORTS_WIDE) and len(flat) == len(set(flat))
    index = {box: i for i, box in enumerate(GLOBAL_PORTS_WIDE)}
    weight = [sum(GLOBAL_PORTS_WIDE_WEIGHTS[index[tuple(b)]] for b in g) for g in groups]
    assert abs(weight[0] - weight[1]) <= 0.02 * sum(weight)
    assert all([index[tuple(b)] for b in g] == sorted(index[tuple(b)] for b in g) for g in groups)
    assert math.fsum(openwaters._area(g) for g in groups) <= 400
    # Rotterdam and Singapore, the two heaviest boxes, go to different streams.
    assert [[tuple(b) for b in g].count(GLOBAL_PORTS_WIDE[0]) for g in groups] in ([1, 0], [0, 1])
    single = openwaters.plan(settings, {"area": 400}, 1)
    assert single == [openwaters.subscription(settings, {"area": 400})]
    assert len(single[0]["bbox"]) == 140


def test_openwaters_area_counts_across_streams_and_explicit_boxes_split_by_area():
    settings = Settings(_env_file=None, openwaters_bbox=[(0, 0, 10, 30), (20, 0, 30, 15)],
                        openwaters_streams=2)
    with pytest.raises(ValueError, match="cover 450 square degrees, over the 400"):
        openwaters.plan(settings, {"area": 400}, 2)
    settings.openwaters_bbox = [(0, 0, 10, 20), (20, 0, 30, 10), (40, 0, 50, 10)]
    assert [r["bbox"] for r in openwaters.plan(settings, None, 2)] == [
        [[0, 0, 10, 20]], [[20, 0, 30, 10], [40, 0, 50, 10]],
    ]
    settings.openwaters_watchlist = [257011940]
    assert openwaters.plan(settings, None, 2) == [{"type": "subscribe", "mmsi": [257011940]}]
    assert openwaters.stream_count(settings, {"conns": 2}) == 1


def test_openwaters_stream_count_never_exceeds_the_conns_claim(caplog):
    settings = Settings(_env_file=None, openwaters_streams=3)
    with caplog.at_level(logging.ERROR):
        assert openwaters.stream_count(settings, {"conns": 2}) == 2
    assert "refusing to open 3 streams, the token allows 2 connections" in caplog.text
    assert openwaters.stream_count(settings, None) == 2
    assert openwaters.stream_count(settings, {"conns": 5}) == 3
    assert openwaters.stream_count(settings, {}) == 3
    commercial = settings.model_copy(update={"openwaters_tier": "commercial"})
    assert openwaters.stream_count(commercial, None) == 3
    assert Settings(_env_file=None).openwaters_streams == 1
    with pytest.raises(ValidationError):
        Settings(_env_file=None, openwaters_streams=0)


def test_openwaters_dedupe_drops_repeats_only():
    dedupe = openwaters.Dedupe(size=2)
    a = {"type": "event", "mmsi": 1, "time": "t", "message": {"MessageID": 1}}
    assert not dedupe.seen(a) and dedupe.seen(dict(a))
    assert not dedupe.seen({**a, "mmsi": 2}) and not dedupe.seen({**a, "id": "x"})
    assert not dedupe.seen(a)  # evicted after two newer keys


def _sockets(monkeypatch, scripts):
    """One fake connection per script; each socket replays its frames, then waits forever."""
    connections, sockets = [], []
    for frames in scripts:
        connection = AsyncMock()
        socket = connection.__aenter__.return_value
        queue = list(frames)

        async def recv(queue=queue):
            if queue:
                return queue.pop(0)
            await asyncio.Event().wait()

        socket.recv.side_effect = recv
        connections.append(connection)
        sockets.append(socket)
    connect = Mock(side_effect=connections)
    monkeypatch.setattr(openwaters.websockets, "connect", connect)
    return connect, sockets


def test_openwaters_runs_two_streams_with_labels_dedupe_and_health(monkeypatch, caplog):
    settings = Settings(
        _env_file=None, openwaters_api_key="fixture-key", openwaters_preset="global_ports_wide",
        openwaters_streams=2,
    )
    welcome = json.dumps({"type": "welcome", "role": "personal",
                          "limits": {"area": 400, "rate": 50, "conns": 2}})
    shared_event = json.dumps({"type": "event", "mmsi": 7, "time": "t", "id": "same"})
    connect, sockets = _sockets(monkeypatch, [
        [welcome, shared_event, json.dumps({"type": "event", "mmsi": 8, "time": "t"})],
        [welcome, shared_event],
    ])
    ingested = []
    monkeypatch.setattr(
        openwaters, "ingest", lambda frame, store, settings: ingested.append(frame) or True
    )
    store = Mock(active_feeds=set(), openwaters_streams={})

    async def probe():
        task = asyncio.create_task(openwaters.run(store, settings))
        await asyncio.sleep(0.1)
        assert store.active_feeds == {"openwaters"}
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.INFO, logger="app.ingestion.openwaters"):
        asyncio.run(probe())
    assert connect.call_count == 2
    boxes = [json.loads(s.send.call_args.args[0])["bbox"] for s in sockets]
    assert len(boxes[0]) + len(boxes[1]) == 140
    assert not {tuple(b) for b in boxes[0]} & {tuple(b) for b in boxes[1]}
    assert sorted(f["mmsi"] for f in ingested) == [7, 8]
    streams = store.openwaters_streams
    assert sorted(streams) == ["1/2", "2/2"]
    assert sum(s["duplicates_dropped"] for s in streams.values()) == 1
    assert {s["boxes"] for s in streams.values()} == {len(boxes[0]), len(boxes[1])}
    assert all(s["rate_limit"] == 50 and s["role"] == "personal" for s in streams.values())
    assert "welcome (stream 1/2)" in caplog.text and "welcome (stream 2/2)" in caplog.text
    assert store.active_feeds == set() and not any(s["connected"] for s in streams.values())
    assert "fixture-key" not in caplog.text


def test_openwaters_opens_one_stream_when_the_welcome_allows_one(monkeypatch, caplog):
    settings = Settings(
        _env_file=None, openwaters_api_key="fixture-key", openwaters_preset="global_ports_wide",
        openwaters_streams=2,
    )
    welcome = json.dumps({"type": "welcome", "role": "personal", "limits": {"conns": 1}})
    connect, sockets = _sockets(monkeypatch, [[welcome], [welcome]])
    store = Mock(active_feeds=set(), openwaters_streams={})

    async def probe():
        task = asyncio.create_task(openwaters.run(store, settings))
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.ERROR):
        asyncio.run(probe())
    assert connect.call_count == 1
    assert len(json.loads(sockets[0].send.call_args.args[0])["bbox"]) == 140
    assert list(store.openwaters_streams) == ["1/1"]
    assert "refusing to open 2 streams, the token allows 1 connections" in caplog.text


def test_openwaters_rate_watch_reports_rate_without_a_cap():
    now = [0.0]
    watch = openwaters.RateWatch(None, clock=lambda: now[0], window=10, label="2/2")
    for second in range(11):
        now[0] = float(second)
        for _ in range(4):
            watch.event()
    assert watch.last_capped == 0 and watch.last_rate == pytest.approx(41 / 10)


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
         f"/{R2_BUCKET_NAME}/_healthcheck/run/_healthcheck.parquet"),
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
    key = uri.removeprefix(f"r2://{R2_BUCKET_NAME}/")
    assert key.startswith("_healthcheck/") and key.endswith("/_healthcheck.parquet")
    delete.assert_called_once_with(settings, key)
    if not fail_copy:
        writer.db.execute.assert_called_with("SELECT probe FROM read_parquet(?)", [uri])
    writer.db.close.assert_called_once()


def _barentswatch_transport(stream_started=None):
    class Idle(httpx.AsyncByteStream):
        async def __aiter__(self):
            if stream_started:
                stream_started.set()
            await asyncio.Event().wait()
            yield b""

    def respond(request):
        if request.url.path == "/connect/token":
            return httpx.Response(200, json={"access_token": "fixture-token", "expires_in": 300})
        if request.url.path == "/v1/latest/combined":
            return httpx.Response(200, json=[ROW])
        return httpx.Response(200, stream=Idle())

    return httpx.MockTransport(respond)


@pytest.mark.parametrize("error", [RuntimeError, OSError, AttributeError, MemoryError])
def test_barentswatch_logs_backs_off_and_recovers_from_any_exception(
    settings, monkeypatch, caplog, error,
):
    delays = []
    real_sleep = asyncio.sleep

    async def sleep(delay):
        delays.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(barentswatch.asyncio, "sleep", sleep)
    active = set()
    store = Mock(active_feeds=active)
    store.vessel.side_effect = [error("fixture-boom"), None]

    async def probe():
        up = asyncio.Event()
        client = httpx.AsyncClient(transport=_barentswatch_transport(up))
        monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
        task = asyncio.create_task(barentswatch.run(store, settings))
        try:
            async with asyncio.timeout(4):
                await up.wait()
            assert not task.done()
            assert active == {"barentswatch"}
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not active

    with caplog.at_level(logging.WARNING):
        asyncio.run(probe())
    assert delays == [1]
    (record,) = [r for r in caplog.records if "BarentsWatch failed" in r.getMessage()]
    assert error.__name__ in record.getMessage()
    assert record.exc_info and record.exc_info[0] is error
    assert "fixture-token" not in caplog.text
    assert store.position.call_count == 1


def test_barentswatch_backoff_grows_and_is_capped(settings, monkeypatch):
    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 9:
            raise asyncio.CancelledError

    monkeypatch.setattr(barentswatch.asyncio, "sleep", sleep)
    store = Mock(active_feeds=set(), openwaters_streams={})
    store.vessel.side_effect = RuntimeError("fixture-boom")
    client = httpx.AsyncClient(transport=_barentswatch_transport())
    monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(barentswatch.run(store, settings))
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_barentswatch_cancellation_is_not_swallowed(settings, monkeypatch):
    async def probe():
        up = asyncio.Event()
        client = httpx.AsyncClient(transport=_barentswatch_transport(up))
        monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
        active = set()
        task = asyncio.create_task(barentswatch.run(Mock(active_feeds=active), settings))
        await asyncio.wait_for(up.wait(), 4)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()
        assert not active

    asyncio.run(probe())


@pytest.mark.parametrize("signal", [SystemExit, KeyboardInterrupt])
def test_barentswatch_lets_process_exit_signals_through(settings, monkeypatch, signal):
    store = Mock(active_feeds=set(), openwaters_streams={})
    store.vessel.side_effect = signal
    client = httpx.AsyncClient(transport=_barentswatch_transport())
    monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
    with pytest.raises(signal):
        asyncio.run(barentswatch.run(store, settings))


def test_barentswatch_token_validation_errors_do_not_echo_the_token(settings, caplog):
    def respond(request):
        return httpx.Response(200, json={"access_token": "fixture-leaky-token"})

    async def probe():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with pytest.raises(ValueError) as caught:
                await barentswatch.TokenCache(client, settings).headers()
        return caught.value

    error = asyncio.run(probe())
    assert "fixture-leaky-token" not in repr(error)
    assert error.__cause__ is None and error.__suppress_context__


def test_supervisor_restarts_crashed_feed_with_exponential_backoff(caplog):
    delays = []
    runs = []

    async def sleep(delay):
        delays.append(delay)

    async def feed():
        runs.append(1)
        if len(runs) <= 4:
            raise [RuntimeError, OSError, AttributeError, MemoryError][len(runs) - 1]("boom")

    with caplog.at_level(logging.WARNING):
        asyncio.run(supervise("fixture", feed, sleep=sleep))
    assert len(runs) == 5
    assert delays == [1, 2, 4, 8]
    assert caplog.text.count("Feed fixture crashed") == 4
    assert all(r.exc_info for r in caplog.records)


def test_supervisor_caps_backoff_and_resets_after_stable_run():
    delays = []
    outcomes = iter([("crash", 0)] * 6 + [("crash", 100)] + [("crash", 0)] * 2 + [("done", 0)])
    now = 0

    async def sleep(delay):
        delays.append(delay)

    def clock():
        return now

    async def feed():
        nonlocal now
        kind, lifetime = next(outcomes)
        now += lifetime
        if kind == "crash":
            raise RuntimeError("boom")

    asyncio.run(
        supervise("fixture", feed, max_backoff=20, stable_after=60, sleep=sleep, clock=clock)
    )
    assert delays == [1, 2, 4, 8, 16, 20, 1, 2, 4]


def test_supervisor_returns_on_clean_exit_and_propagates_cancellation():
    calls = []

    async def finished():
        calls.append(1)

    asyncio.run(supervise("fixture", finished))
    assert calls == [1]

    async def probe():
        up = asyncio.Event()

        async def forever():
            up.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(supervise("fixture", forever))
        await up.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(probe())


def test_app_restarts_a_crashed_feed(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    attempts = []

    async def flaky(store, settings):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("fixture crash")
        store.active_feeds.add("barentswatch")
        await asyncio.Event().wait()

    monkeypatch.setattr("app.main.barentswatch.run", flaky)
    app = create_app(Settings(
        _env_file=None, duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False,
    ))
    with TestClient(app) as client:
        async def restarted():
            async with asyncio.timeout(10):
                while "barentswatch" not in app.state.store.active_feeds:
                    await asyncio.sleep(0.05)

        client.portal.call(restarted)
    assert len(attempts) == 2


def test_configure_logging_reenables_warnings_and_mutes_noisy_loggers(tmp_path):
    from app.logging_config import configure_logging

    log = tmp_path / "logs" / "app.log"
    settings = Settings(_env_file=None, log_file=log)
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    logging.disable(logging.CRITICAL)
    try:
        configure_logging(settings)
        configure_logging(settings)
        assert logging.root.manager.disable == 0
        assert root.level == logging.WARNING
        assert sum(getattr(h, "_sealanelog", False) for h in root.handlers) == 2
        logging.getLogger("app.fixture").warning("fixture warning")
        logging.getLogger("app.fixture").info("fixture info")
        logging.getLogger("httpx").warning("fixture httpx")
        for handler in root.handlers:
            handler.flush()
        text = log.read_text()
        assert "fixture warning" in text
        assert "fixture info" not in text and "fixture httpx" not in text
    finally:
        for handler in root.handlers[:]:
            if getattr(handler, "_sealanelog", False):
                root.removeHandler(handler)
                handler.close()
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


class _NullWriter:
    """Discards writes so only LiveStore's own retained state is measured."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def test_barentswatch_stream_keeps_bounded_memory(settings, monkeypatch):
    import tracemalloc
    from datetime import UTC, datetime, timedelta

    from app.state import live_store
    from app.state.live_store import LiveStore

    vessels, fixes = 100, 150
    now = datetime.now(UTC)
    step = timedelta(seconds=10)
    done = None

    def line(vessel, fix):
        ts = now - (fixes - fix) * step
        row = ROW | {
            "mmsi": 257_000_000 + vessel,
            "msgtime": ts.isoformat().replace("+00:00", "Z"),
            "latitude": 60 + vessel / 1000,
            "longitude": 5 + fix / 1000,
            "navigationalStatus": 0,
        }
        return json.dumps(row).encode() + b"\n"

    class Feed(httpx.AsyncByteStream):
        async def __aiter__(self):
            for fix in range(fixes):
                yield b"".join(line(vessel, fix) for vessel in range(vessels))
                await asyncio.sleep(0)
            done.set()
            await asyncio.Event().wait()

    def respond(request):
        if request.url.path == "/connect/token":
            return httpx.Response(200, json={"access_token": "fixture-token", "expires_in": 300})
        if request.url.path == "/v1/latest/combined":
            return httpx.Response(200, json=[])
        return httpx.Response(200, stream=Feed())

    store = LiveStore(_NullWriter())

    async def main():
        nonlocal done
        done = asyncio.Event()
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(barentswatch.httpx, "AsyncClient", lambda **kwargs: client)
        task = asyncio.create_task(barentswatch.run(store, settings))
        try:
            await asyncio.wait_for(done.wait(), 120)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        asyncio.run(main())
        peak = tracemalloc.get_traced_memory()[1] - before
    finally:
        tracemalloc.stop()

    assert len(store.latest) == vessels
    kept = -(-fixes * 10_000_000 // live_store.TRACK_MIN_INTERVAL_US)
    assert all(len(track.ts) == kept for track in store.tracks.values())
    assert all(len(store.track(mmsi)) == kept for mmsi in store.tracks)
    # 15k fixes kept as pydantic objects cost ~30 MB; thinned packed tracks stay far below.
    assert peak < 5_000_000, peak


def test_hydrate_streams_positions_into_thinned_tracks(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.db.writer import BatchWriter
    from app.schemas import AISPosition, VesselLatestState, VesselStatic
    from app.state import live_store
    from app.state.live_store import LiveStore

    monkeypatch.setattr(live_store, "HYDRATE_CHUNK", 7)
    now = datetime.now(UTC).replace(microsecond=0)
    writer = BatchWriter.open(Settings(_env_file=None, duckdb_path=tmp_path / "test.duckdb"))
    try:
        for vessel in range(3):
            writer.vessel(VesselStatic(mmsi=257_000_001 + vessel, ais_ship_type=70))
            for fix in range(60):
                last = fix == 59
                position = AISPosition(
                    mmsi=257_000_001 + vessel, ts=now - timedelta(seconds=10 * (59 - fix)),
                    latitude=60, longitude=5 + fix / 100, sog_knots=None if fix == 0 else 5,
                    destination="BERGEN" if last else None,
                    eta_raw="12-14 08:00" if last else None, source="barentswatch",
                )
                writer.position(position)
                if last:
                    writer.snapshot(VesselLatestState.model_validate(
                        position.model_dump(exclude={"eta_raw"})
                    ))
        asyncio.run(writer._flush())
        store = LiveStore(writer)
        store.hydrate()
        assert len(store.tracks) == 3
        for mmsi in (257_000_001, 257_000_002, 257_000_003):
            points = store.track(mmsi)
            assert len(points) == 20
            assert points[0].sog_knots is None and points[1].sog_knots == 5
            assert [p.ts for p in points] == sorted(p.ts for p in points)
            assert points[0].ts == now - timedelta(seconds=590)
            assert store.navigation[mmsi] == ("BERGEN", "12-14 08:00")
    finally:
        writer.db.close()


def test_track_caps_points_per_vessel(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.schemas import AISPosition, VesselStatic
    from app.state import live_store
    from app.state.live_store import LiveStore

    monkeypatch.setattr(live_store, "TRACK_MAX_POINTS", 10)
    store = LiveStore(_NullWriter())
    store.vessel(VesselStatic(mmsi=257_000_001, ais_ship_type=70), None, None)
    now = datetime.now(UTC)
    for minute in range(40, 0, -1):
        store.position(AISPosition(
            mmsi=257_000_001, ts=now - timedelta(minutes=minute),
            latitude=60, longitude=5, source="barentswatch",
        ))
    points = store.track(257_000_001)
    assert len(points) == 10
    assert [p.ts for p in points] == sorted(p.ts for p in points)
