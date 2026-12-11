"""Opt-in live connectivity check. Output contains statuses only."""

import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
import websockets

from app.config import Settings
from app.db.lake_flusher import _copy
from app.db.writer import BatchWriter
from app.ingestion import barentswatch, openwaters


async def check_openwaters(settings: Settings) -> str:
    try:
        request = openwaters.subscription(settings)
    except ValueError:
        return "FAIL (bbox exceeds personal limit or has invalid bounds; check OPENWATERS_BBOX)"
    async with (
        asyncio.timeout(10),
        websockets.connect(
            settings.openwaters_ws_url,
            additional_headers={
                "Authorization": f"Bearer {settings.openwaters_api_key.get_secret_value()}"
            },
            user_agent_header=openwaters.USER_AGENT,
            open_timeout=5,
            close_timeout=2,
        ) as socket,
    ):
        await socket.send(json.dumps(request))
        async for message in socket:
            kind = json.loads(message).get("type")
            if kind in {"ack", "event"}:
                return "OK"
            if kind == "error":
                return "FAIL (subscription rejected)"
    return "FAIL (no subscription acknowledgement)"


async def check_barentswatch(settings: Settings) -> str:
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        await barentswatch.TokenCache(client, settings).headers()
    return "OK"


def delete_r2_probe(settings: Settings, key: str) -> None:
    # DuckDB httpfs writes to R2 but has no S3 DeleteObject API.
    endpoint = urlsplit(
        str(settings.r2_endpoint_url)
        if settings.r2_endpoint_url
        else f"https://{settings.r2_account_id}.r2.cloudflarestorage.com"
    )
    path = "/" + quote(f"{settings.r2_bucket}/{key}", safe="/")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    scope = f"{day}/auto/s3/aws4_request"
    payload_hash = hashlib.sha256(b"").hexdigest()
    signed = "host;x-amz-content-sha256;x-amz-date"
    canonical = (
        f"DELETE\n{path}\n\nhost:{endpoint.netloc}\nx-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{stamp}\n\n{signed}\n{payload_hash}"
    )
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    signing_key = ("AWS4" + settings.r2_secret_access_key.get_secret_value()).encode()
    for part in (day, "auto", "s3", "aws4_request"):
        signing_key = hmac.digest(signing_key, part.encode(), "sha256")
    signature = hmac.new(
        signing_key, f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{digest}".encode(), "sha256"
    ).hexdigest()
    authorization = (
        f"AWS4-HMAC-SHA256 Credential={settings.r2_access_key_id.get_secret_value()}/{scope}, "
        f"SignedHeaders={signed}, Signature={signature}"
    )
    with httpx.Client(timeout=10, trust_env=False) as client:
        response = client.delete(
            f"{endpoint.scheme}://{endpoint.netloc}{path}",
            headers={
                "Authorization": authorization,
                "x-amz-content-sha256": payload_hash,
                "x-amz-date": stamp,
            },
        )
        response.raise_for_status()


def _r2_probe(settings: Settings) -> str:
    key = f"_healthcheck/{uuid4().hex}/_healthcheck.parquet"
    uri = f"{settings.lake_base_uri}/{key}"
    with TemporaryDirectory() as folder:
        writer = BatchWriter.open(
            settings.model_copy(update={"duckdb_path": Path(folder) / "probe.duckdb"})
        )
        def roundtrip(db):
            db.execute("SET http_timeout = 10")
            db.execute("SET http_retries = 1")
            _copy(db, uri, "SELECT 1 AS probe", [])
            return db.execute("SELECT probe FROM read_parquet(?)", [uri]).fetchone()

        try:
            try:
                row = writer.serialized(roundtrip)
                result = "OK" if row == (1,) else "FAIL (unexpected Parquet result)"
            except Exception:
                result = "FAIL (R2 write or read failed)"
            finally:
                try:
                    delete_r2_probe(settings, key)
                except Exception:
                    result = "FAIL (R2 probe cleanup failed; inspect the _healthcheck/ prefix)"
            return result
        finally:
            writer.db.close()


async def check_r2(settings: Settings) -> str:
    return await asyncio.to_thread(_r2_probe, settings)


async def smoke(settings: Settings) -> int:
    services = (
        ("Open Waters", bool(settings.openwaters_api_key.get_secret_value()), check_openwaters),
        ("BarentsWatch", barentswatch.configured(settings), check_barentswatch),
        ("R2", settings.r2_enabled, check_r2),
    )
    failed = False
    for name, present, check in services:
        print(f"{name}: {'CONFIGURED' if present else 'UNSET'}")
        if not present:
            continue
        if name == "BarentsWatch" and not settings.barentswatch_enable:
            print("BarentsWatch check: SKIPPED (disabled)")
            continue
        try:
            result = await check(settings)
        except Exception:
            result = "FAIL (connectivity or authentication check failed)"
        print(f"{name} check: {result}")
        failed |= result != "OK"
    return int(failed)


def main() -> None:
    logging.disable(logging.CRITICAL)
    try:
        settings = Settings()
    except Exception:
        raise SystemExit("Configuration check: FAIL (invalid settings)") from None
    raise SystemExit(asyncio.run(smoke(settings)))


if __name__ == "__main__":
    main()
