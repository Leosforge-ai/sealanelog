"""Kystverket raw NMEA stream: decoding, the privacy filter and cross-feed deduplication."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.ingestion import barentswatch, kystverket
from app.ingestion.source_licenses import COMMERCIAL_SAFE_SOURCES
from app.state.live_store import LiveStore

FIXTURE = Path(__file__).parent / "fixtures" / "kystverket" / "stream.nmea"
CARGO, SAIL, NAVY, CLASS_B, CLASS_B_EXT, CLASS_B_STATIC = (
    257011940, 257222000, 259333000, 257444000, 257555000, 257666000,
)
RECEIVED = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)


def lines() -> list[str]:
    return [line for line in FIXTURE.read_text().splitlines() if not line.startswith("#")]


@pytest.fixture
def env(tmp_path):
    writer = BatchWriter.open(Settings(_env_file=None, duckdb_path=tmp_path / "test.duckdb"))
    try:
        yield writer, LiveStore(writer)
    finally:
        writer.db.close()


def feed_all(store: LiveStore) -> kystverket.Decoder:
    decoder = kystverket.Decoder()
    for line in lines():
        kystverket.accept(decoder, line, RECEIVED, store)
    return decoder


def test_tag_block_gives_the_receive_time():
    stamp, sentence = kystverket.split_tag_block(lines()[2])
    assert stamp == datetime.fromtimestamp(1797800001, UTC)
    assert sentence.startswith("!BSVDM,1,1,,A,")
    # A corrupted tag block keeps the sentence but not the time.
    broken = lines()[2].replace("c:1797800001", "c:1797800002")
    assert kystverket.split_tag_block(broken)[0] is None
    assert kystverket.split_tag_block("!AIVDM,1,1,,A,x,0*00") == (None, "!AIVDM,1,1,,A,x,0*00")


def test_decoder_joins_multipart_static_reports():
    decoder = kystverket.Decoder()
    first, second = lines()[:2]
    assert decoder.feed(first, RECEIVED) is None
    message, ts = decoder.feed(second, RECEIVED)
    assert message["msg_type"] == 5 and message["mmsi"] == CARGO
    assert message["callsign"] == "LAXY7" and message["imo"] == 9811000
    assert ts == datetime.fromtimestamp(1797800000, UTC)
    assert not decoder.pending


def test_stream_feeds_the_store_through_the_privacy_filter(env):
    writer, store = env
    decoder = feed_all(store)
    assert decoder.invalid == 0
    # Only the cargo vessel passes: sailing (36), military (35) and Class B (18/19/24) are
    # dropped, the base station report (4) is ignored and the 91/181 sentinel is discarded.
    assert set(store.latest) == {CARGO} and set(store.vessels) == {CARGO}
    vessel = store.vessels[CARGO]
    assert (vessel.imo, vessel.callsign, vessel.name, vessel.ais_ship_type) == (
        9811000, "LAXY7", "FIXTURE CARGO", 70
    )
    assert (vessel.length_m, vessel.beam_m, vessel.draught_m) == (120, 20, 5.4)
    assert store.navigation[CARGO][0] == "TROMSO"
    latest = store.latest[CARGO]
    assert latest.source == "kystverket"
    assert latest.ts == datetime.fromtimestamp(1797800011, UTC)
    assert (latest.latitude, latest.longitude) == pytest.approx((69.6512, 18.9493), abs=1e-4)
    assert latest.heading_deg == 355
    metrics = store.privacy.metrics()
    assert metrics["leisure"] >= 1 and metrics["military"] >= 1 and metrics["class_b"] >= 3
    assert {CLASS_B, CLASS_B_EXT, CLASS_B_STATIC} <= store.privacy.class_b
    asyncio.run(writer._flush())
    stored = read_rows(writer.db, "SELECT mmsi, source FROM ais_positions")
    assert {row["mmsi"] for row in stored} == {CARGO}
    assert {row["source"] for row in stored} == {"kystverket"}
    assert len(stored) == 2


def test_blocklisted_mmsi_is_dropped(env):
    _, store = env
    store.apply_blocklist([CARGO])
    feed_all(store)
    assert CARGO not in store.latest and CARGO not in store.vessels
    assert store.privacy.metrics()["blocklist"] >= 1


def test_malformed_lines_are_dead_lettered(env, caplog):
    _, store = env
    decoder = kystverket.Decoder()
    good = lines()[2]
    bad_checksum = good[:-2] + ("00" if good[-2:] != "00" else "11")
    for line in (bad_checksum, "garbage", "\\s:1,c:2", "!BSVDM,1,1,,A,,0*00"):
        assert not kystverket.accept(decoder, line, RECEIVED, store)
    assert decoder.invalid == 4
    assert "Kystverket dead letter" in caplog.text


def bw_row(**overrides) -> dict:
    return {
        "mmsi": CARGO, "msgtime": "2026-12-20T21:00:00Z", "latitude": 69.65, "longitude": 18.95,
        "speedOverGround": 6.5, "courseOverGround": 356.7, "trueHeading": 511,
        "navigationalStatus": 0, "shipType": 70, "messageType": 1,
    } | overrides


def test_the_same_report_from_barentswatch_and_kystverket_is_stored_once(env):
    writer, store = env
    decoder = kystverket.Decoder()
    for line in lines()[:2]:  # static report first, so the ship type is known
        kystverket.accept(decoder, line, RECEIVED, store)
    # BarentsWatch relays the same report a few seconds after the raw stream.
    stamp = datetime.fromtimestamp(1797800001, UTC)
    kystverket.accept(decoder, lines()[2], RECEIVED, store)
    barentswatch.ingest(bw_row(msgtime=(stamp.replace(second=stamp.second + 3)).isoformat()),
                        store)
    # A new position 10 s later from BarentsWatch is not a duplicate.
    barentswatch.ingest(bw_row(msgtime="2026-12-20T22:00:00Z", latitude=69.70), store)
    asyncio.run(writer._flush())
    stored = read_rows(writer.db, "SELECT source, latitude FROM ais_positions ORDER BY ts")
    assert [row["source"] for row in stored] == ["kystverket", "barentswatch"]
    assert store.cross_feed_duplicates == {"barentswatch": 1}


def test_kystverket_is_a_commercial_safe_source():
    assert "kystverket" in COMMERCIAL_SAFE_SOURCES


def test_run_is_off_by_default_and_reconnects_to_the_stream(env, monkeypatch):
    _, store = env
    assert Settings(_env_file=None).kystverket_enable is False
    asyncio.run(kystverket.run(store, Settings(_env_file=None)))  # returns at once

    payload = ("\r\n".join(lines()) + "\r\n").encode()
    connections = []

    async def scenario():
        async def serve(reader, writer):
            connections.append(1)
            writer.write(payload)
            await writer.drain()
            writer.close()  # the stream ends; the feed must reconnect
            await writer.wait_closed()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        settings = Settings(
            _env_file=None, kystverket_enable=True, kystverket_host="127.0.0.1",
            kystverket_port=port,
        )
        sleep = asyncio.sleep
        monkeypatch.setattr(kystverket.asyncio, "sleep", lambda delay: sleep(0))
        task = asyncio.create_task(kystverket.run(store, settings))
        async with asyncio.timeout(5):
            while len(connections) < 2:
                await sleep(0.01)
        server.close()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await server.wait_closed()

    asyncio.run(scenario())
    assert CARGO in store.latest
    assert "kystverket" not in store.active_feeds
