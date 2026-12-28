"""Daily compaction of Bronze AIS: one sorted file per completed day, read exactly once."""

import asyncio
import os
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.db import connection, lake_flusher
from app.db.bronze import lake_files, lake_hours
from app.db.connection import connect_compaction, read_rows
from app.db.lake_flusher import RETIRE_GRACE, LakeFlusher
from app.db.writer import BatchWriter
from app.ingestion import replay
from app.schemas import AISPosition

BUSY, SPARSE = 209479000, 319459000
NOW = datetime(2026, 12, 19, 12, 30, tzinfo=UTC)
DAYS = (date(2026, 12, 17), date(2026, 12, 18))
SOURCES = ("digitraffic", "barentswatch")


def fixes():
    """Two days of positions (both sources at some instants) and a morning of today."""
    rows = []
    for day in (*DAYS, NOW.date()):
        start = datetime.combine(day, datetime.min.time(), UTC).replace(hour=6)
        for step in range(36 if day < NOW.date() else 34):
            ts = start + timedelta(minutes=10 * step)
            rows.append((BUSY, ts, SOURCES[step % 2], 55 + step / 100))
            if step % 3 == 0:
                rows.append((BUSY, ts, SOURCES[(step + 1) % 2], 55 + step / 100))
            if step % 12 == 0:
                rows.append((SPARSE, ts, "digitraffic", 60 + step / 100))
    return rows


def stage(writer, rows):
    for mmsi, ts, source, latitude in rows:
        writer.position(AISPosition(
            mmsi=mmsi, ts=ts, latitude=latitude, longitude=12.5, sog_knots=9.5, cog_deg=90,
            nav_status=0, destination="RIGA", source=source,
        ))  # fmt: skip
    asyncio.run(writer._flush())


@pytest.fixture
def local(tmp_path):
    settings = Settings(
        _env_file=None,
        duckdb_path=tmp_path / "test.duckdb",
        hot_buffer_retention_hours=2,
        enable_digitraffic=False,
        lake_compaction_min_available_gb=0,
    )
    writer = BatchWriter.open(settings)
    stage(writer, fixes())
    lake = LakeFlusher(writer, settings)
    lake.flush(NOW, strict=True)
    try:
        yield settings, writer, lake, Path(settings.lake_base_uri)
    finally:
        writer.db.close()


def bronze(writer, files):
    """Every row of these files, as stored (no hive column), in a stable order."""
    return writer.db.execute(
        "SELECT * FROM read_parquet(?, hive_partitioning = false) "
        "ORDER BY ALL", [[str(f) for f in files]]
    ).fetchall()


def hourly(base, day):
    return sorted((base / f"ais/dt={day}").glob("hour=*.parquet"))


def watermarks(writer, prefix):
    return [row[0] for row in writer.db.execute(
        "SELECT dataset FROM lake_watermarks WHERE starts_with(dataset, ?) ORDER BY 1", [prefix]
    ).fetchall()]  # fmt: skip


def reads(lake, mmsi=BUSY):
    start = datetime(2026, 12, 17, tzinfo=UTC)
    history = lake.history(mmsi, start, NOW, include_lake=True)
    track = lake.track(mmsi, start, include_lake=True)
    return history, track


def test_a_completed_day_becomes_one_sorted_daily_file_with_the_same_rows(local):
    _, writer, lake, base = local
    before = {day: bronze(writer, hourly(base, day)) for day in DAYS}
    reads_before = reads(lake), reads(lake, SPARSE)

    assert lake.compact(NOW) == 2

    for day in DAYS:
        daily = base / f"ais/dt={day}/day.parquet"
        assert bronze(writer, [daily]) == before[day]  # verbatim, no row lost or added
        stored = writer.db.execute(
            "SELECT mmsi, ts, source FROM read_parquet(?)", [str(daily)]
        ).fetchall()
        assert stored == sorted(stored)  # sorted by mmsi, then ts (then source)
        assert read_rows(writer.db, "SELECT DISTINCT compression FROM parquet_metadata(?)",
                         [str(daily)]) == [{"compression": "ZSTD"}]  # fmt: skip
        recorded = writer.db.execute(
            "SELECT last_flushed_ts, last_flush_uri, row_count FROM lake_watermarks "
            "WHERE dataset = ?", [f"ais_daily/dt={day}"],
        ).fetchone()
        end = datetime.combine(day + timedelta(days=1), datetime.min.time())
        assert recorded == (end, str(daily), len(before[day]))
    assert watermarks(writer, "ais_positions/dt=2026-12-1") == [
        f"ais_positions/dt=2026-12-19/hour={hour:02d}" for hour in range(6, 12)
    ]  # today stays hourly
    assert (reads(lake), reads(lake, SPARSE)) == reads_before

    # Hourly files outlive the swap by the grace period, then go with their markers.
    assert all(hourly(base, day) for day in DAYS)
    assert lake.compact(NOW + RETIRE_GRACE - timedelta(minutes=1)) == 0
    assert all(hourly(base, day) for day in DAYS)
    assert lake.compact(NOW + RETIRE_GRACE) == 0
    assert not any(hourly(base, day) for day in DAYS)
    assert watermarks(writer, "ais_retired/") == []
    assert (reads(lake), reads(lake, SPARSE)) == reads_before


def test_daily_files_use_the_configured_row_groups(local, monkeypatch):
    _, writer, lake, base = local
    many = datetime(2026, 12, 17, 7, tzinfo=UTC)
    stage(writer, [(200000000 + i, many, "digitraffic", 50) for i in range(5000)])
    lake.flush(NOW, strict=True)
    monkeypatch.setattr(lake_flusher, "ROW_GROUP_SIZE", 2048)
    assert lake.compact(NOW) == 2
    groups = writer.db.execute(
        "SELECT DISTINCT row_group_id, row_group_num_rows FROM parquet_metadata(?) ORDER BY 1",
        [str(base / f"ais/dt={DAYS[0]}/day.parquet")],
    ).fetchall()
    assert [rows for _, rows in groups] == [2048, 2048, 5000 + 51 - 4096]


def test_readers_see_each_day_once_before_during_and_after_the_switch(local, monkeypatch):
    _, writer, lake, _ = local
    expected = reads(lake)
    seen = []
    real_fingerprint = lake_flusher._fingerprint

    def read_while_the_daily_file_is_unrecorded(db, files):
        seen.append(reads(lake))  # daily file written, not yet switched in
        return real_fingerprint(db, files)

    monkeypatch.setattr(lake_flusher, "_fingerprint", read_while_the_daily_file_is_unrecorded)
    assert lake.compact(NOW) == 2
    assert seen and all(result == expected for result in seen)
    assert reads(lake) == expected


@pytest.mark.parametrize("method", ["history", "track"])
def test_a_read_that_listed_hourly_files_before_the_switch_still_reads_them(local, monkeypatch,
                                                                             method):
    """The compaction swaps the watermarks between the read's file list and its row query:
    the read's snapshot still names the hourly files, which the grace period keeps."""
    _, writer, lake, base = local
    expected = reads(lake)
    real_read = lake._read
    state = {"armed": True}

    def compact_between_queries(operation):
        def paused(reader):
            class Reader:
                calls = 0

                def execute(self, *args):
                    if Reader.calls == 1 and state["armed"]:
                        state["armed"] = False
                        worker = threading.Thread(target=lake.compact, args=(NOW,))
                        worker.start()
                        worker.join(60)
                        assert not worker.is_alive()
                    Reader.calls += 1
                    return reader.execute(*args)

            return operation(Reader())

        if state["armed"]:
            return real_read(paused)
        return real_read(operation)

    monkeypatch.setattr(lake, "_read", compact_between_queries)
    start = datetime(2026, 12, 17, tzinfo=UTC)
    if method == "history":
        rows = lake.history(BUSY, start, NOW, include_lake=True)
        assert rows == expected[0]
    else:
        assert lake.track(BUSY, start, include_lake=True) == expected[1]
    assert watermarks(writer, "ais_daily/") == [f"ais_daily/dt={day}" for day in DAYS]
    monkeypatch.setattr(lake, "_read", real_read)
    assert reads(lake) == expected


def test_a_crash_at_any_step_leaves_the_hourly_files_in_use_and_a_rerun_finishes(local,
                                                                                 monkeypatch):
    _, writer, lake, base = local
    expected = reads(lake)
    before = {day: bronze(writer, hourly(base, day)) for day in DAYS}

    # 1. Crash after the daily file is written, before it is verified.
    def crash(*_):
        raise OSError("process died")

    monkeypatch.setattr(lake_flusher, "_fingerprint", crash)
    assert lake.compact(NOW) == 0
    assert (base / f"ais/dt={DAYS[0]}/day.parquet").exists()  # left over, unrecorded
    assert watermarks(writer, "ais_daily/") == []
    assert reads(lake) == expected
    monkeypatch.undo()

    # 2. Crash inside the watermark switch: the transaction rolls back whole.
    real_watermark = lake_flusher._watermark

    def die_on_retire(db, dataset, *args):
        if dataset.startswith("ais_retired/"):
            raise duckdb.IOException("disk full")
        return real_watermark(db, dataset, *args)

    monkeypatch.setattr(lake_flusher, "_watermark", die_on_retire)
    assert lake.compact(NOW) == 0
    assert watermarks(writer, "ais_daily/") == watermarks(writer, "ais_retired/") == []
    assert len(watermarks(writer, "ais_positions/dt=2026-12-17")) == 6
    assert reads(lake) == expected
    monkeypatch.undo()

    # 3. The rerun compacts both days from the hourly files, which were never touched.
    assert lake.compact(NOW) == 2
    for day in DAYS:
        assert bronze(writer, [base / f"ais/dt={day}/day.parquet"]) == before[day]
    assert reads(lake) == expected


def test_reruns_change_nothing(local):
    _, writer, lake, base = local
    assert lake.compact(NOW) == 2
    state = writer.db.execute("SELECT * FROM lake_watermarks ORDER BY dataset").fetchall()
    files = {path: path.stat().st_mtime_ns for path in base.glob("ais/dt=*/*.parquet")}
    assert lake.compact(NOW) == 0
    assert lake.compact(NOW + timedelta(minutes=30)) == 0
    assert writer.db.execute("SELECT * FROM lake_watermarks ORDER BY dataset").fetchall() == state
    assert {p: p.stat().st_mtime_ns for p in base.glob("ais/dt=*/*.parquet")} == files


def test_a_daily_file_that_does_not_match_is_dropped_and_the_day_stays_hourly(local,
                                                                              monkeypatch):
    _, writer, lake, base = local
    expected = reads(lake)
    real_copy = lake_flusher._copy

    def lossy(db, uri, query, params, **kwargs):
        if uri.endswith("day.parquet"):
            query = f"SELECT * FROM ({query}) LIMIT 5"
        return real_copy(db, uri, query, params, **kwargs)

    monkeypatch.setattr(lake_flusher, "_copy", lossy)
    assert lake.compact(NOW) == 0
    assert not list(base.glob("ais/dt=*/day.parquet"))
    assert watermarks(writer, "ais_daily/") == []
    assert all(len(hourly(base, day)) == 6 for day in DAYS)
    assert reads(lake) == expected


def test_days_still_in_the_hot_buffer_today_or_with_unrecorded_files_wait(local):
    settings, writer, lake, base = local
    # A day with rows left in the hot buffer is not compacted, nor today.
    stage(writer, [(BUSY, datetime(2026, 12, 18, 23, 0, tzinfo=UTC), "digitraffic", 56)])
    assert lake.compact(NOW) == 1
    assert watermarks(writer, "ais_daily/") == ["ais_daily/dt=2026-12-17"]
    assert not (base / "ais/dt=2026-12-19/day.parquet").exists()
    writer.db.execute("DELETE FROM ais_positions WHERE ts < '2026-12-19'")

    # An hourly file the watermarks do not know about blocks its day.
    stray = base / "ais/dt=2026-12-18/hour=23.parquet"
    stray.write_bytes((base / "ais/dt=2026-12-18/hour=06.parquet").read_bytes())
    assert lake.compact(NOW) == 0
    stray.unlink()
    assert lake.compact(NOW) == 1


def test_late_positions_for_a_compacted_day_join_its_daily_file(local):
    _, writer, lake, base = local
    lake.compact(NOW)
    daily = base / f"ais/dt={DAYS[0]}/day.parquet"
    before = bronze(writer, [daily])
    late = datetime(2026, 12, 17, 23, 15, tzinfo=UTC)
    stage(writer, [(SPARSE, late, "digitraffic", 61.0), (BUSY, datetime(
        2026, 12, 17, 6, 0, tzinfo=UTC), "digitraffic", 55.0)])  # the second is already stored
    lake.flush(NOW, strict=True)
    after = bronze(writer, [daily])
    assert len(after) == len(before) + 1
    assert not (base / "ais/dt=2026-12-17/hour=23.parquet").exists()
    assert watermarks(writer, "ais_positions/dt=2026-12-17") == []
    assert writer.db.execute(
        "SELECT row_count FROM lake_watermarks WHERE dataset = 'ais_daily/dt=2026-12-17'"
    ).fetchone() == (len(after),)
    sparse = [row[0] for row in lake.history(SPARSE, late - timedelta(hours=1), NOW,
                                             include_lake=True)]  # fmt: skip
    assert sparse.count(late) == 1
    assert writer.db.execute("SELECT count(*) FROM ais_positions WHERE ts < '2026-12-19'"
                             ).fetchone() == (0,)  # fmt: skip


def test_retention_deletes_daily_files_and_their_watermarks(local):
    _, writer, lake, base = local
    lake.compact(NOW)
    lake.compact(NOW + RETIRE_GRACE)
    lake.lake_retention = timedelta(days=1)  # Dec 17 is now past retention, Dec 18 is not
    assert lake.prune(NOW) == 1
    assert not (base / "ais/dt=2026-12-17").exists() or not list(
        (base / "ais/dt=2026-12-17").glob("*.parquet"))
    assert (base / "ais/dt=2026-12-18/day.parquet").exists()
    assert watermarks(writer, "ais_daily/") == ["ais_daily/dt=2026-12-18"]


def test_retention_also_drops_retired_hourly_files_and_markers(local):
    _, writer, lake, base = local
    lake.compact(NOW)  # hourly files retired, still in their grace period
    lake.lake_retention = timedelta(days=1)
    assert lake.prune(NOW) == 7  # the daily file and six retired hourly files of Dec 17
    assert watermarks(writer, "ais_retired/dt=2026-12-17") == []
    assert len(watermarks(writer, "ais_retired/dt=2026-12-18")) == 6


def test_the_blocklist_purge_rewrites_daily_files(local, monkeypatch):
    _, writer, lake, base = local
    lake.compact(NOW)
    lake.compact(NOW + RETIRE_GRACE)
    busy = reads(lake)
    assert lake.purge_mmsis([SPARSE]) == 5  # two daily files and three hourly files of today
    assert reads(lake) == busy
    start = datetime(2026, 12, 17, tzinfo=UTC)
    assert lake.history(SPARSE, start, NOW, include_lake=True) == []
    daily = str(base / f"ais/dt={DAYS[0]}/day.parquet")
    stored = writer.db.execute("SELECT mmsi, ts, source FROM read_parquet(?)", [daily]).fetchall()
    assert stored == sorted(stored) and {row[0] for row in stored} == {BUSY}
    assert writer.db.execute(
        "SELECT count(*) FROM lake_watermarks WHERE starts_with(dataset, 'ais_daily/')"
    ).fetchone() == (2,)


def test_file_lists_take_each_day_from_one_kind(local):
    _, writer, lake, base = local
    lake.compact(NOW)
    files = lake_files(writer.db, str(base), datetime(2026, 12, 17), datetime(2026, 12, 19, 8))
    assert files == [
        str(base / "ais/dt=2026-12-17/day.parquet"),
        str(base / "ais/dt=2026-12-18/day.parquet"),
        *(str(base / f"ais/dt=2026-12-19/hour={h:02d}.parquet") for h in (6, 7, 8)),
    ]
    hours = lake_hours(writer.db)
    assert hours[datetime(2026, 12, 18, 3)] == str(base / "ais/dt=2026-12-18/day.parquet")
    assert hours[datetime(2026, 12, 19, 7)] == str(base / "ais/dt=2026-12-19/hour=07.parquet")
    assert datetime(2026, 12, 19, 13) not in hours


def test_compaction_pauses_when_memory_is_short(local, monkeypatch):
    settings, writer, lake, _ = local
    lake.settings = settings.model_copy(update={"lake_compaction_min_available_gb": 1e9})
    assert lake.compact(NOW) == 0
    assert watermarks(writer, "ais_daily/") == []


def test_the_periodic_job_runs_on_its_own_niced_thread(local, monkeypatch):
    _, writer, lake, _ = local
    seen = {}

    def compact():
        seen["nice"] = os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
        seen["thread"] = threading.current_thread().name
        return lake_flusher.LakeFlusher.compact(lake, NOW)

    monkeypatch.setattr(lake, "compact", compact)
    caller = os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
    assert lake.compact_niced() == 2
    assert seen == {"nice": max(caller, 10), "thread": "lake-compaction"}
    assert os.getpriority(os.PRIO_PROCESS, threading.get_native_id()) == caller


def test_duckdb_threads_and_memory_limit_come_from_settings(tmp_path, monkeypatch):
    defaults = Settings(_env_file=None, duckdb_path=tmp_path / "a.duckdb")
    assert (defaults.duckdb_threads, defaults.duckdb_memory_limit) == (4, "2GB")
    settings = Settings(
        _env_file=None, duckdb_path=tmp_path / "b.duckdb", duckdb_threads=3,
        duckdb_memory_limit="2GiB", lake_compaction_threads=1,
        lake_compaction_memory_limit="512MiB",
    )
    writer = BatchWriter.open(settings)
    try:
        assert writer.db.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit')"
        ).fetchone() == (3, "2.0 GiB")
    finally:
        writer.db.close()
    lake = connect_compaction(settings)
    try:
        assert lake.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit')"
        ).fetchone() == (1, "512.0 MiB")
    finally:
        lake.close()
    with pytest.raises(ValidationError):
        Settings(_env_file=None, duckdb_memory_limit="lots")

    # Tools without settings (replay, backfills) get the same defaults.
    opened = []
    real_connect = duckdb.connect

    def spy(*args, **kwargs):
        opened.append(kwargs.get("config"))
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", spy)
    csv = tmp_path / "dma.csv"
    csv.write_text("Timestamp,MMSI,Latitude,Longitude,SOG\n")
    for configured in (None, settings):
        with pytest.raises(ValueError):
            next(replay.positions(csv, configured))
    assert opened[0]["threads"] == 4 and opened[0]["memory_limit"] == "2GB"
    assert opened[1]["threads"] == 3 and opened[1]["memory_limit"] == "2GiB"
    assert connection.duckdb_config()["threads"] == 4


def test_duckdb_spills_to_a_capped_temp_directory(tmp_path):
    settings = Settings(
        _env_file=None, duckdb_path=tmp_path / "a.duckdb", duckdb_temp_directory=tmp_path / "spill",
    )
    assert (settings.duckdb_max_temp_directory_size, settings.lake_compaction_memory_limit) == (
        "5GB", "1GB",
    )
    writer = BatchWriter.open(settings)
    try:
        assert writer.db.execute(
            "SELECT current_setting('temp_directory'), current_setting('max_temp_directory_size')"
        ).fetchone() == (str(tmp_path / "spill" / "hot"), "4.6 GiB")
    finally:
        writer.db.close()
    lake = connect_compaction(settings)
    try:
        assert lake.execute(
            "SELECT current_setting('temp_directory'), current_setting('max_temp_directory_size')"
        ).fetchone() == (str(tmp_path / "spill" / "compaction"), "1.8 GiB")
    finally:
        lake.close()
    # Unset: next to the hot buffer.
    default = Settings(_env_file=None, duckdb_path=tmp_path / "b.duckdb")
    assert default.temp_directory == tmp_path / "duckdb_tmp"


def test_compaction_and_silver_gold_never_run_together(tmp_path, monkeypatch):
    from app.db import gold

    settings = Settings(_env_file=None, duckdb_path=tmp_path / "t.duckdb")
    writer = BatchWriter.open(settings)
    running, overlaps = [], []

    def work(name):
        overlaps.append(bool(running))
        running.append(name)
        time.sleep(0.2)
        running.remove(name)

    def stay_rules(_writer):
        work("silver_gold")
        raise RuntimeError("stop after the first step")

    monkeypatch.setattr(gold, "apply_stay_rules", stay_rules)
    monkeypatch.setattr(gold, "DriftPipeline", lambda _w: (_ for _ in ()).throw(ValueError("x")))
    lake = LakeFlusher(writer, settings)
    monkeypatch.setattr(lake, "_compact", lambda now: work("compaction") or 0)
    job = gold.make_silver_gold_job(writer, settings)
    try:
        threads = [threading.Thread(target=job), threading.Thread(target=lake.compact)]
        for thread in threads:
            thread.start()
            time.sleep(0.05)
        for thread in threads:
            thread.join()
    finally:
        writer.db.close()
    assert overlaps == [False, False]
