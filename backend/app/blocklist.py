"""MMSI blocklist: removal requests, the purge job and the operator CLI.

``python -m app.blocklist add --mmsi N --reason TEXT --source TEXT`` and
``python -m app.blocklist purge`` (``make block-mmsi`` / ``make purge-blocklist``).
DuckDB allows one process, so while the API runs the CLI cannot open the database: it drops a
request file into ``BLOCKLIST_SPOOL_DIR`` and the service applies it within a minute through the
single writer. There is deliberately no HTTP endpoint for this.
"""

import argparse
import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime

import duckdb

from app.config import Settings
from app.db.lake_flusher import LakeFlusher
from app.db.writer import BatchWriter
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
PURGE_REQUEST = "purge.request"
SYNC_SECONDS = 30
MIN_MMSI, MAX_MMSI = 100_000_000, 999_999_999


def make_entry(mmsi: int, reason: str, source: str, requested_at: datetime | None = None) -> dict:
    if not MIN_MMSI <= mmsi <= MAX_MMSI:
        raise ValueError("MMSI must have nine digits")
    return {
        "mmsi": mmsi,
        "reason": reason,
        "source": source,
        "requested_at": (requested_at or datetime.now(UTC)).astimezone(UTC).replace(tzinfo=None),
    }


def _spool_write(settings: Settings, name: str, content: str) -> None:
    directory = settings.blocklist_spool
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f".{name}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(content)
    os.replace(temporary, directory / name)


def spool_entry(settings: Settings, entry: dict) -> None:
    payload = {**entry, "requested_at": entry["requested_at"].isoformat()}
    _spool_write(settings, f"{entry['mmsi']}-{uuid.uuid4().hex}.json", json.dumps(payload))


def spool_purge(settings: Settings) -> None:
    _spool_write(settings, PURGE_REQUEST, "")


def drain_spool(settings: Settings) -> tuple[list[dict], bool]:
    """Take every queued request; unreadable files are discarded rather than retried forever."""
    directory = settings.blocklist_spool
    entries, purge = [], False
    if not directory.is_dir():
        return entries, purge
    for path in sorted(directory.iterdir()):
        if path.name.startswith("."):
            continue
        try:
            if path.name == PURGE_REQUEST:
                purge = True
            elif path.suffix == ".json":
                raw = json.loads(path.read_text())
                entries.append(
                    make_entry(
                        int(raw["mmsi"]), raw.get("reason") or "", raw.get("source") or "",
                        datetime.fromisoformat(raw["requested_at"]).replace(tzinfo=UTC),
                    )
                )
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Blocklist spool: discarded an unreadable request file")
        path.unlink(missing_ok=True)
    return entries, purge


def run_purge(writer: BatchWriter, settings: Settings, *, lake: bool = True) -> dict:
    """Delete stored rows of every blocklisted MMSI; rewrite lake partitions that hold them."""
    blocked = writer.blocklisted()
    result = {"blocklisted": len(blocked), "deleted": writer.purge_blocklist()}
    if lake and blocked:
        result["lake_partitions_rewritten"] = LakeFlusher(writer, settings).purge_mmsis(blocked)
    return result


async def sync(store: LiveStore, settings: Settings, stop: asyncio.Event) -> None:
    """Apply requests queued by the CLI. Runs on the event loop, DB work in a thread."""
    writer = store.writer
    while not stop.is_set():
        try:
            entries, purge = await asyncio.to_thread(drain_spool, settings)
            if entries:
                await asyncio.to_thread(writer.add_blocklist, entries)
            if entries or purge:
                store.apply_blocklist(await asyncio.to_thread(writer.blocklisted))
                result = await asyncio.to_thread(
                    run_purge, writer, settings, lake=purge,
                )
                logger.warning("Blocklist applied: %s", result)
        except (duckdb.Error, OSError):
            logger.exception("Blocklist sync failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=SYNC_SECONDS)
        except TimeoutError:
            pass


def _add(settings: Settings, args) -> str:
    entry = make_entry(args.mmsi, args.reason, args.source)
    try:
        writer = BatchWriter.open(settings)
    except duckdb.IOException:
        spool_entry(settings, entry)
        return "The API service holds the database; request queued, applies within a minute."
    try:
        writer.add_blocklist([entry])
        return f"Blocked. Rows deleted: {writer.purge_blocklist()}"
    finally:
        writer.db.close()


def _purge(settings: Settings, _args) -> str:
    try:
        writer = BatchWriter.open(settings)
    except duckdb.IOException:
        spool_purge(settings)
        return "The API service holds the database; the purge is queued and runs within a minute."
    try:
        return json.dumps(run_purge(writer, settings))
    finally:
        writer.db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="block an MMSI and purge its stored data")
    add.add_argument("--mmsi", type=int, required=True)
    add.add_argument("--reason", required=True)
    add.add_argument("--source", default="operator")
    commands.add_parser("purge", help="delete stored rows of all blocklisted MMSIs")
    args = parser.parse_args()
    try:
        print((_add if args.command == "add" else _purge)(Settings(), args))
    except (ValueError, duckdb.Error, OSError) as error:
        parser.exit(1, f"Blocklist {args.command} failed: {error}\n")


if __name__ == "__main__":
    main()
