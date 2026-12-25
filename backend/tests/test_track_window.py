import asyncio
import math
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.lake_flusher import LakeFlusher
from app.db.writer import BatchWriter
from app.engines.drift import DriftConfig, clean_track
from app.engines.track_window import (
    MAX_POINTS,
    WindowError,
    distance_km,
    resolve_window,
    simplify,
    thin,
    windowed_track,
)
from app.main import create_app
from app.schemas import AISPosition

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
MMSI = 209479000
LAT, LON = 55.0, 12.0
M_PER_DEG = 111_195.0


def at(north_m: float, east_m: float = 0.0) -> tuple[float, float]:
    return LAT + north_m / M_PER_DEG, LON + east_m / (M_PER_DEG * math.cos(math.radians(LAT)))


def row(ts, north_m=0.0, east_m=0.0, sog=12.0, nav=None):
    lat, lon = at(north_m, east_m)
    return ts, lat, lon, sog, nav


def voyage(start: datetime, hours: float, step_s=10, knots=12.0, north0=0.0):
    """A ship sailing due north, one fix every ``step_s`` seconds."""
    speed = knots * 1852 / 3600
    return [
        row(start + timedelta(seconds=t), north0 + t * speed, 0.0, knots)
        for t in range(0, int(hours * 3600), step_s)
    ]


def swing(start: datetime, hours: float, radius=60.0, step_s=60):
    """A ship at anchor swinging around its anchor on a 60 m chain."""
    return [
        row(start + timedelta(seconds=t), radius * math.cos(t / 900), radius * math.sin(t / 900),
            0.2, 1)
        for t in range(0, int(hours * 3600), step_s)
    ]  # fmt: skip


# Window logic and the 30-day cap.


def test_presets_end_now_and_default_to_24_hours():
    assert resolve_window(NOW) == (NOW - timedelta(hours=24), NOW)
    assert resolve_window(NOW, hours=168) == (NOW - timedelta(days=7), NOW)
    assert resolve_window(NOW, hours=720) == (NOW - timedelta(days=30), NOW)


@pytest.mark.parametrize("hours", [0, -1, 720.5, 24 * 365])
def test_hours_outside_30_days_are_refused(hours):
    with pytest.raises(WindowError, match="hours"):
        resolve_window(NOW, hours=hours)


def test_custom_window_inside_the_last_30_days():
    start, end = NOW - timedelta(days=12, hours=3), NOW - timedelta(days=2)
    assert resolve_window(NOW, start=start, end=end) == (start, end)
    assert resolve_window(NOW, start=start) == (start, NOW)  # to defaults to now
    naive = resolve_window(NOW, start=start.replace(tzinfo=None), end=end.replace(tzinfo=None))
    assert naive == (start, end)  # a time without offset is UTC


def test_custom_window_is_capped_at_30_days():
    with pytest.raises(WindowError, match="30 days"):
        resolve_window(NOW, start=NOW - timedelta(days=31), end=NOW - timedelta(days=29))
    with pytest.raises(WindowError, match="30 days"):
        resolve_window(NOW, start=NOW - timedelta(days=30, minutes=6))
    # A 30-day preset computed on a browser clock a minute behind is trimmed, not refused.
    start, end = resolve_window(NOW, start=NOW - timedelta(days=30, minutes=1),
                                end=NOW + timedelta(minutes=1))  # fmt: skip
    assert (start, end) == (NOW - timedelta(days=30), NOW)
    assert end - start <= timedelta(days=30)


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        (NOW - timedelta(days=2), NOW - timedelta(days=2), "after"),
        (NOW - timedelta(days=1), NOW - timedelta(days=2), "after"),
        (NOW - timedelta(days=1), NOW + timedelta(hours=1), "future"),
        (NOW + timedelta(minutes=2), None, "after"),
        (None, NOW - timedelta(days=1), "from is required"),
    ],
)
def test_custom_window_end_must_follow_start(start, end, message):
    with pytest.raises(WindowError, match=message):
        resolve_window(NOW, start=start, end=end)


def test_hours_and_from_to_are_exclusive():
    with pytest.raises(WindowError, match="not both"):
        resolve_window(NOW, hours=24, start=NOW - timedelta(hours=3))


# Thinning, simplification and cleaning.


def test_thin_keeps_one_fix_per_30_seconds_like_the_live_store():
    rows = voyage(NOW, 1, step_s=10)
    kept = thin(rows)
    assert len(rows) == 360 and len(kept) == 120
    assert kept[0] == rows[0]
    assert all(b[0] - a[0] >= timedelta(seconds=30) for a, b in zip(kept, kept[1:], strict=False))
    assert thin([]) == []


def test_simplify_drops_points_on_a_straight_line_and_keeps_every_corner():
    straight = [(ts, lat, lon, sog) for ts, lat, lon, sog, _ in voyage(NOW, 6)]
    assert simplify(straight) == [straight[0], straight[-1]]
    corners = [at(0, 0), at(5000, 0), at(5000, 5000), at(0, 5000)]
    path = []
    for (lat_a, lon_a), (lat_b, lon_b) in zip(corners, corners[1:], strict=False):
        for step in range(100):
            path.append((NOW + timedelta(minutes=len(path)), lat_a + (lat_b - lat_a) * step / 100,
                         lon_a + (lon_b - lon_a) * step / 100, 10.0))  # fmt: skip
    path.append((NOW + timedelta(minutes=len(path)), *corners[-1], 10.0))
    kept = simplify(path)
    assert [(round(p[1], 9), round(p[2], 9)) for p in kept] == [
        (round(lat, 9), round(lon, 9)) for lat, lon in corners
    ]
    assert kept[0] == path[0] and kept[-1] == path[-1]


def test_simplify_caps_a_wiggly_month_at_max_points():
    rows = [
        (NOW + timedelta(seconds=30 * i), *at(i * 150.0, 400 * math.sin(i / 3)), 10.0)
        for i in range(86_400)  # 30 days at one fix per 30 s
    ]
    kept = simplify(rows)
    assert len(kept) <= MAX_POINTS
    assert kept[0] == rows[0] and kept[-1] == rows[-1]
    assert [p[0] for p in kept] == sorted(p[0] for p in kept)
    assert len(simplify(rows, max_points=100)) <= 100


def test_window_cleans_like_the_live_track_so_the_distance_ignores_swinging_and_jumps():
    anchor = swing(NOW, 20)
    leave = NOW + timedelta(hours=20)
    away = voyage(leave, 2, step_s=30, north0=200.0)
    jump = away[2] = row(away[2][0], 30_000, 30_000, 12.0)  # a single bad fix
    rows = [*anchor, *away]
    config = DriftConfig()

    summary = windowed_track(rows, config, 180, 80)

    raw_km = distance_km([r[:4] for r in thin(rows)])
    sailed_km = 2 * 12 * 1.852  # two hours at 12 knots
    assert raw_km > sailed_km + 60  # the jump and the swing on the raw track
    assert summary["distance_km"] == pytest.approx(
        distance_km(clean_track(thin(rows), config, 180, 80)), abs=1e-3
    )
    assert summary["distance_km"] == pytest.approx(sailed_km, abs=1.0)
    path = summary["cleaned_track"]
    assert jump[0] not in {p[0] for p in path}
    stay = [p for p in path if p[0] < leave]
    assert len({(round(p[1], 7), round(p[2], 7)) for p in stay}) == 1  # one place
    assert summary["positions"] == len(thin(rows))
    assert summary["first_ts"] == rows[0][0] and summary["last_ts"] == thin(rows)[-1][0]
    assert len(path) < 20  # a stay and a straight line need few points


def test_empty_window():
    assert windowed_track([], DriftConfig(), None, None) == {
        "positions": 0, "first_ts": None, "last_ts": None, "distance_km": 0, "cleaned_track": [],
    }


# The endpoint, on a temporary database with a local lake.


def stage(writer, rows):
    for ts, lat, lon, sog, nav in rows:
        writer.position(AISPosition(
            mmsi=MMSI, ts=ts, latitude=lat, longitude=lon, sog_knots=sog, nav_status=nav,
            source="digitraffic",
        ))  # fmt: skip
    asyncio.run(writer._flush())


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        _env_file=None,
        duckdb_path=tmp_path / "test.duckdb",
        hot_buffer_retention_hours=48,
        enable_digitraffic=False,
    )
    now = datetime.now(UTC).replace(microsecond=0)
    # Ten days of sailing: the older eight days end up only in the lake.
    # Fixes fall half a minute off the window edges, which move on with the clock.
    rows = voyage(now - timedelta(days=10, seconds=-30), 10 * 24 - 0.1, step_s=60, knots=1.0)
    writer = BatchWriter.open(settings)
    try:
        stage(writer, rows)
        LakeFlusher(writer, settings).flush(now)
        hot = writer.db.execute("SELECT min(ts) FROM ais_positions").fetchone()[0]
        assert hot.replace(tzinfo=UTC) > now - timedelta(hours=49)  # the rest was pruned
    finally:
        writer.db.close()
    with TestClient(create_app(settings)) as client:
        yield client, rows, now


def test_history_endpoint_reads_hot_buffer_and_lake_within_the_window(client):
    client, rows, now = client
    week = client.get(f"/api/vessels/{MMSI}/history", params={"hours": 168})
    assert week.status_code == 200
    body = week.json()
    in_week = [r for r in rows if r[0] >= now - timedelta(days=7)]
    assert body["positions"] == len(in_week) > 48 * 60  # reaches past the hot buffer
    assert body["first_ts"] == in_week[0][0].isoformat().replace("+00:00", "Z")
    assert body["distance_km"] == pytest.approx(distance_km([r[:4] for r in in_week]), rel=1e-6)
    assert len(body["cleaned_track"]) == 2  # a straight line: its two ends
    lon, lat, ts, sog = body["cleaned_track"][0]
    assert (lat, lon) == pytest.approx(in_week[0][1:3], abs=1e-6) and sog == 1.0

    start, end = now - timedelta(days=9), now - timedelta(days=8, hours=12)  # 720 fixes
    custom = client.get(f"/api/vessels/{MMSI}/history", params={
        "from": start.isoformat(), "to": end.isoformat(),
    }).json()  # fmt: skip
    inside = [r for r in rows if start <= r[0] < end]
    assert custom["positions"] == len(inside) == 12 * 60
    assert custom["from"] == start.isoformat().replace("+00:00", "Z")
    assert custom["last_ts"] == inside[-1][0].isoformat().replace("+00:00", "Z")

    default = client.get(f"/api/vessels/{MMSI}/history").json()
    assert default["positions"] == len([r for r in rows if r[0] >= now - timedelta(hours=24)])


def test_history_endpoint_refuses_windows_beyond_30_days(client):
    client, _, now = client
    url = f"/api/vessels/{MMSI}/history"
    assert client.get(url, params={"hours": 721}).status_code == 422
    old = client.get(url, params={"from": (now - timedelta(days=31)).isoformat()})
    assert old.status_code == 422 and "30 days" in old.json()["detail"]
    backwards = client.get(url, params={
        "from": (now - timedelta(days=2)).isoformat(), "to": (now - timedelta(days=3)).isoformat(),
    })  # fmt: skip
    assert backwards.status_code == 422 and "after" in backwards.json()["detail"]
    assert client.get(url, params={"hours": 24, "from": now.isoformat()}).status_code == 422
    assert client.get(url, params={"from": "yesterday"}).status_code == 422
