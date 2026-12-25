"""Track and history reads run on their own snapshot, not behind the lake flush's writer lock."""

import asyncio
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.config import Settings
from app.db import lake_flusher
from app.db.lake_flusher import LakeFlusher
from app.db.writer import BatchWriter
from app.schemas import AISPosition

MMSI = 209479000
NOW = datetime(2026, 12, 19, 12, 30, tzinfo=UTC)
# One fix a minute from 06:00 to 09:59: four completed hours older than the 2 h retention.
FIXES = [NOW.replace(hour=6, minute=0) + timedelta(minutes=m) for m in range(240)]


@pytest.fixture
def local(tmp_path):
    settings = Settings(
        _env_file=None,
        duckdb_path=tmp_path / "test.duckdb",
        hot_buffer_retention_hours=2,
        enable_digitraffic=False,
    )
    writer = BatchWriter.open(settings)
    for minute, ts in enumerate(FIXES):
        writer.position(AISPosition(
            mmsi=MMSI, ts=ts, latitude=55 + minute / 1000, longitude=12, sog_knots=10,
            source="digitraffic",
        ))  # fmt: skip
    asyncio.run(writer._flush())
    try:
        yield settings, writer, LakeFlusher(writer, settings)
    finally:
        writer.db.close()


def read_all(lake):
    start, end = FIXES[0] - timedelta(minutes=1), NOW
    history = lake.history(MMSI, start, end, include_lake=True)
    track = lake.track(MMSI, start, include_lake=True)
    return [row[0] for row in history], [row[2].replace(tzinfo=UTC) for row in track]


def test_history_and_track_answer_while_a_flush_holds_the_writer_lock(local, monkeypatch):
    settings, writer, lake = local
    copying, release = threading.Event(), threading.Event()
    real_copy = lake_flusher._copy

    def slow_copy(db, uri, *args, **kwargs):
        if "/ais/" in uri:  # a raw hour, written under the writer lock like a slow R2 upload
            copying.set()
            assert release.wait(30)
        return real_copy(db, uri, *args, **kwargs)

    monkeypatch.setattr(lake_flusher, "_copy", slow_copy)
    flush = threading.Thread(target=lake.flush, args=(NOW,), kwargs={"strict": True})
    flush.start()
    try:
        assert copying.wait(10)
        assert not writer._lock.acquire(blocking=False)  # the flush holds it
        began = time.monotonic()
        history, track = read_all(lake)
        assert time.monotonic() - began < 5  # behind the lock it would wait for the release
        assert history == track == FIXES  # nothing flushed yet: all of it from the hot buffer
    finally:
        release.set()
        flush.join(30)
    assert not flush.is_alive()

    assert writer.db.execute("SELECT count(*) FROM ais_positions").fetchone()[0] == 0
    assert len(list(Path(settings.lake_base_uri).glob("ais/dt=*/hour=*.parquet"))) == 4
    assert read_all(lake) == (FIXES, FIXES)  # now all of it from the lake


@pytest.mark.parametrize("method", ["history", "track"])
def test_an_hour_flushed_during_a_read_is_neither_lost_nor_doubled(local, monkeypatch, method):
    """The flush commits an hour's watermark and deletes its hot rows between the read's
    watermark query and its row query; the read's snapshot still sees the hour once."""
    settings, writer, lake = local
    real_read = lake._read

    def flush_between_queries(operation):
        def paused(reader):
            class Reader:
                calls = 0

                def execute(self, *args):
                    if Reader.calls == 1:  # after the watermarks, before the rows
                        flush = threading.Thread(target=lake.flush, args=(NOW,),
                                                 kwargs={"strict": True})  # fmt: skip
                        flush.start()
                        flush.join(30)
                        assert not flush.is_alive()
                    Reader.calls += 1
                    return reader.execute(*args)

            return operation(Reader())

        return real_read(paused)

    monkeypatch.setattr(lake, "_read", flush_between_queries)
    start = FIXES[0] - timedelta(minutes=1)
    if method == "history":
        rows = [row[0] for row in lake.history(MMSI, start, NOW, include_lake=True)]
    else:
        rows = [row[2].replace(tzinfo=UTC) for row in lake.track(MMSI, start, include_lake=True)]
    assert rows == FIXES

    # The flush really happened under the open read.
    assert writer.db.execute("SELECT count(*) FROM ais_positions").fetchone()[0] == 0
    monkeypatch.setattr(lake, "_read", real_read)
    assert read_all(lake) == (FIXES, FIXES)
