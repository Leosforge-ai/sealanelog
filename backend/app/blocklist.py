"""MMSI blocklist: removal requests, the purge job and the operator CLI.

``python -m app.blocklist add --mmsi N --reason TEXT --source TEXT`` and
``python -m app.blocklist purge`` (``make block-mmsi`` / ``make purge-blocklist``).
A justified removal adds a justification category, ``--imo`` and a period (``--since``,
``--until``); it erases the vessel's data in that period (see ``app/db/removal.py``).
``python -m app.blocklist retry`` finishes requests whose snapshot rewrite failed.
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
from app.db.gold import ensure_gold_schema, refresh_blocked_aggregates
from app.db.lake_flusher import LakeFlusher
from app.db.removal import (
    JUSTIFICATION_CATEGORIES,
    apply_removal,
    complete_pending_removals,
    prepare_removal,
    purge_request,
    release_expired_blocks,
    validate_removal,
)
from app.db.removal import blocklist_rows as removal_blocklist_rows
from app.db.writer import BatchWriter, removal_windows, table_exists
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
PURGE_REQUEST = "purge.request"
SYNC_SECONDS = 30
MIN_MMSI, MAX_MMSI = 100_000_000, 999_999_999


def make_entry(
    mmsi: int | None, reason: str, source: str, requested_at: datetime | None = None,
    removal: dict | None = None,
) -> dict:
    if mmsi is None and not (removal and removal.get("imo")):
        raise ValueError("A request needs an MMSI or an IMO")
    if mmsi is not None and not MIN_MMSI <= mmsi <= MAX_MMSI:
        raise ValueError("MMSI must have nine digits")
    entry = {
        "mmsi": mmsi,
        "reason": reason,
        "source": source,
        "requested_at": (requested_at or datetime.now(UTC)).astimezone(UTC).replace(tzinfo=None),
    }
    if removal:  # a justified removal also goes into the register and the Gold handling
        entry["removal"] = validate_removal(removal)
    return entry


def blocklist_rows(entries: list[dict]) -> list[dict]:
    """The columns of ``mmsi_blocklist`` only; the removal details go to the register."""
    return [{key: entry[key] for key in ("mmsi", "reason", "source", "requested_at")}
            for entry in entries]


def _spool_write(settings: Settings, name: str, content: str) -> None:
    directory = settings.blocklist_spool
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f".{name}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(content)
    os.replace(temporary, directory / name)


def spool_entry(settings: Settings, entry: dict) -> None:
    payload = {**entry, "requested_at": entry["requested_at"].isoformat()}
    if "removal" in payload:
        payload["removal"] = {
            key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in payload["removal"].items()
        }
    name = entry["mmsi"] or f"imo{entry['removal']['imo']}"
    _spool_write(settings, f"{name}-{uuid.uuid4().hex}.json", json.dumps(payload))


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
                        int(raw["mmsi"]) if raw.get("mmsi") else None,
                        raw.get("reason") or "", raw.get("source") or "",
                        datetime.fromisoformat(raw["requested_at"]).replace(tzinfo=UTC),
                        raw.get("removal"),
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
    if blocked:
        try:
            writer.serialized(lambda db: refresh_blocked_aggregates(db, settings.lake_base_uri))
        except (duckdb.Error, OSError):
            logger.exception("Weekly aggregate correction failed; Gold will retry")
    if lake and blocked:
        windows = writer.serialized(lambda db: removal_windows(db, blocked)) or None
        result["lake_partitions_rewritten"] = LakeFlusher(writer, settings).purge_mmsis(
            blocked, windows
        )
    return result


def purge_removal(writer: BatchWriter, settings: Settings, prep: dict) -> dict:
    """Purge one granted request inside its period: database rows and raw lake partitions."""
    window = (prep["since"], prep["until"])
    result = {"deleted": writer.serialized(lambda db: purge_request(db, prep))}
    result["lake_partitions_rewritten"] = LakeFlusher(writer, settings).purge_mmsis(
        prep["mmsis"], {mmsi: [window] for mmsi in prep["mmsis"]}
    )
    return result


async def sync(store: LiveStore, settings: Settings, stop: asyncio.Event) -> None:
    """Apply requests queued by the CLI. Runs on the event loop, DB work in a thread."""
    writer = store.writer
    while not stop.is_set():
        try:
            entries, purge = await asyncio.to_thread(drain_spool, settings)
            plain = [entry for entry in entries if "removal" not in entry]
            preps = []
            for entry in entries:
                if "removal" in entry:
                    prep = await asyncio.to_thread(
                        writer.serialized, lambda db, e=entry: prepare_removal(db, e)
                    )
                    preps.append((entry, prep))
            rows = blocklist_rows(plain) + [
                row for entry, prep in preps for row in removal_blocklist_rows(entry, prep)
            ]
            if rows:
                await asyncio.to_thread(writer.add_blocklist, rows)
            if rows or purge:
                store.apply_blocklist(await asyncio.to_thread(writer.blocklisted))
                result = await asyncio.to_thread(
                    run_purge, writer, settings, lake=purge or bool(rows),
                )
                logger.warning("Blocklist applied: %s", result)
            for entry, prep in preps:
                purged = await asyncio.to_thread(purge_removal, writer, settings, prep)
                done = await asyncio.to_thread(
                    writer.serialized,
                    lambda db, p=prep: apply_removal(db, settings.lake_base_uri, p),
                )
                logger.warning("Removal request recorded: %s %s", done, purged)
            await asyncio.to_thread(writer.serialized, lambda db: _maintain(db, settings))
            store.apply_blocklist(await asyncio.to_thread(writer.blocklisted))
        except (duckdb.Error, OSError):
            logger.exception("Blocklist sync failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=SYNC_SECONDS)
        except TimeoutError:
            pass


def _maintain(db: duckdb.DuckDBPyConnection, settings: Settings) -> dict:
    """Finish incomplete removals and lift blocks whose requested periods have ended.

    Does nothing before the first justified removal created the register.
    """
    if not table_exists(db, "removal_requests"):
        return {"retried": [], "released": 0}
    ensure_gold_schema(db)
    retried = complete_pending_removals(db, settings.lake_base_uri)
    released = release_expired_blocks(db)
    if retried or released:
        logger.warning("Removal maintenance: %d retried, %d blocks released", len(retried),
                       released)
    return {"retried": retried, "released": released}


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(value)
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def _removal(args) -> dict | None:
    if not args.justification_category:
        if args.imo or args.since or args.until:
            raise ValueError(
                "--imo, --since and --until need --justification-category (a justified removal)"
            )
        return None
    return {
        "justification_category": args.justification_category,
        "justification_text": args.justification, "verification_method": args.verification,
        "requester_contact": args.requester_contact, "imo": args.imo,
        "since": _when(args.since), "until": _when(args.until),
    }


def _add(settings: Settings, args) -> str:
    if args.mmsi is None and not args.imo:
        raise ValueError("Give --mmsi or --imo")
    entry = make_entry(args.mmsi, args.reason, args.source, removal=_removal(args))
    try:
        writer = BatchWriter.open(settings)
    except duckdb.IOException:
        spool_entry(settings, entry)
        return "The API service holds the database; request queued, applies within a minute."
    try:
        if "removal" not in entry:
            writer.add_blocklist(blocklist_rows([entry]))
            deleted = run_purge(writer, settings, lake=False)["deleted"]
            return f"Blocked. Rows deleted: {deleted}"
        prep = writer.serialized(lambda db: prepare_removal(db, entry))
        rows = removal_blocklist_rows(entry, prep)
        if rows:
            writer.add_blocklist(rows)
        purged = purge_removal(writer, settings, prep)
        done = writer.serialized(lambda db: apply_removal(db, settings.lake_base_uri, prep))
        covered = "until further notice" if rows else "period closed, no ingestion block"
        return (f"Removal recorded ({covered}): {json.dumps(done, default=str)} "
                f"Rows deleted: {purged['deleted']}")
    finally:
        writer.db.close()


def _retry(settings: Settings, _args) -> str:
    try:
        writer = BatchWriter.open(settings)
    except duckdb.IOException:
        return "The API service holds the database; it retries incomplete removals by itself."
    try:
        return json.dumps(writer.serialized(lambda db: _maintain(db, settings)), default=str)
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
    add.add_argument("--mmsi", type=int, help="nine digits; give this or --imo")
    add.add_argument("--reason", required=True)
    add.add_argument("--source", default="operator")
    add.add_argument("--justification-category", choices=JUSTIFICATION_CATEGORIES,
                     help="makes it a justified removal: recorded in the register and erased")
    add.add_argument("--justification", help="free text; cleared after three years")
    add.add_argument("--verification", help="how ownership was verified, no document copies")
    add.add_argument("--requester-contact", help="cleared after three years")
    add.add_argument("--imo", type=int, help="IMO number of the vessel; give this or --mmsi")
    add.add_argument("--since", help="UTC date or time the request starts; default: from the start")
    add.add_argument("--until", help="UTC date or time it ends; default: ongoing")
    commands.add_parser("purge", help="delete stored rows of all blocklisted MMSIs")
    commands.add_parser("retry", help="finish incomplete removals, lift ended blocks")
    args = parser.parse_args()
    actions = {"add": _add, "purge": _purge, "retry": _retry}
    try:
        print(actions[args.command](Settings(), args))
    except (ValueError, duckdb.Error, OSError) as error:
        parser.exit(1, f"Blocklist {args.command} failed: {error}\n")


if __name__ == "__main__":
    main()
