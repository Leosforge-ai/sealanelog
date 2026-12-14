"""Open AIS from BarentsWatch and the Norwegian Coastal Administration (NLOD)."""

import asyncio
import json
import logging
from time import monotonic

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.config import Settings
from app.privacy import CLASS_B_MESSAGES
from app.schemas import AISPosition, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
SOURCE = "barentswatch"
MODEL = {"modelType": "Full", "modelFormat": "Json"}


def configured(settings: Settings) -> bool:
    return bool(settings.barentswatch_client_id and settings.barentswatch_secret.get_secret_value())


class TokenResponse(BaseModel):
    access_token: SecretStr = Field(min_length=1)
    expires_in: float = Field(gt=0, allow_inf_nan=False)


class TokenCache:
    def __init__(self, client: httpx.AsyncClient, settings: Settings):
        self.client = client
        self.settings = settings
        self.refresh_at = 0.0
        self.token = ""

    async def headers(self) -> dict[str, str]:
        now = monotonic()
        if now >= self.refresh_at:
            response = await self.client.post(
                self.settings.barentswatch_token_url,
                data={
                    "client_id": self.settings.barentswatch_client_id,
                    "client_secret": self.settings.barentswatch_secret.get_secret_value(),
                    "grant_type": "client_credentials",
                    "scope": "ais",
                },
            )
            response.raise_for_status()
            try:
                token = TokenResponse.model_validate_json(response.content)
            except ValidationError:
                # Pydantic errors echo the input, which here may contain the access token.
                raise ValueError("Invalid BarentsWatch token response") from None
            self.token = token.access_token.get_secret_value()
            self.refresh_at = now + token.expires_in - min(60, token.expires_in / 5)
        return {"Authorization": f"Bearer {self.token}"}


def ingest(row: dict, store: LiveStore) -> None:
    if not isinstance(row, dict):
        raise ValueError("Expected an object")
    heading = row.get("trueHeading")
    speed = row.get("speedOverGround")
    course = row.get("courseOverGround")
    destination = row.get("destination")
    position = AISPosition(
        mmsi=row["mmsi"],
        ts=row["msgtime"],
        latitude=row.get("latitude"),
        longitude=row.get("longitude"),
        sog_knots=None if speed == 102.3 else speed,
        cog_deg=None if course == 360 else course,
        heading_deg=None if heading == 511 else heading,
        nav_status=row.get("navigationalStatus"),
        destination=destination,
        source=SOURCE,
    )
    draught = row.get("draught")
    vessel = VesselStatic(
        mmsi=position.mmsi,
        imo=row.get("imoNumber") or None,
        callsign=row.get("callSign"),
        name=row.get("name"),
        ais_ship_type=row.get("shipType"),
        length_m=row.get("shipLength") or None,
        beam_m=row.get("shipWidth") or None,
        draught_m=draught / 10 if draught else None,
        data_sources=SOURCE,
        first_seen_at=position.ts,
        last_updated_at=row.get("msgtimeStatic") or position.ts,
    )
    class_b = row.get("messageType") in CLASS_B_MESSAGES
    store.vessel(vessel, destination, None, class_b=class_b)
    store.position(position, class_b=class_b)


def _accept(store: LiveStore, row: dict) -> bool:
    try:
        ingest(row, store)
    except (KeyError, TypeError, ValueError):
        logger.warning("BarentsWatch dead letter: invalid AIS record")
        return False
    store.active_feeds.add(SOURCE)
    return True


async def run(store: LiveStore, settings: Settings) -> None:
    if not settings.barentswatch_enable or not configured(settings):
        return

    base = settings.barentswatch_api_base.rstrip("/")
    bootstrap = True
    backoff = 1
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=90), trust_env=False) as client:
            auth = TokenCache(client, settings)
            while True:
                try:
                    if bootstrap:
                        response = await client.get(
                            f"{base}/v1/latest/combined", params=MODEL, headers=await auth.headers()
                        )
                        response.raise_for_status()
                        rows = response.json()
                        if not isinstance(rows, list):
                            raise ValueError("Expected a snapshot array")
                        for row in rows:
                            _accept(store, row)
                        bootstrap = False

                    headers = await auth.headers()
                    refresh = asyncio.timeout(max(0, auth.refresh_at - monotonic()))
                    try:
                        async with refresh, client.stream(
                            "GET", f"{base}/v1/combined", params=MODEL, headers=headers
                        ) as stream:
                            stream.raise_for_status()
                            async for line in stream.aiter_lines():
                                if not line.strip():
                                    continue
                                try:
                                    row = json.loads(line)
                                except ValueError:
                                    logger.warning("BarentsWatch dead letter: invalid JSON")
                                    continue
                                if _accept(store, row):
                                    backoff = 1
                    except TimeoutError:
                        if refresh.expired():
                            continue
                        raise
                    logger.warning("BarentsWatch stream ended, retrying")
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 401:
                        auth.refresh_at = 0
                    logger.warning(
                        "BarentsWatch HTTP %d, retrying in %ds",
                        exc.response.status_code, backoff, exc_info=True,
                    )
                except Exception as exc:  # noqa: BLE001 - CancelledError is a BaseException
                    logger.warning(
                        "BarentsWatch failed (%s), retrying in %ds",
                        type(exc).__name__, backoff, exc_info=True,
                    )
                store.active_feeds.discard(SOURCE)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
    finally:
        store.active_feeds.discard(SOURCE)
