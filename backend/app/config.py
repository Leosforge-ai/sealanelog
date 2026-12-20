import json
import logging
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.schemas import MMSI, Latitude, Longitude

ROOT = Path(__file__).resolve().parents[2]
OpenWatersCorners = tuple[tuple[Latitude, Longitude], tuple[Latitude, Longitude]]
OpenWatersBox = tuple[Latitude, Longitude, Latitude, Longitude]

# Cloudflare Pages project and R2 bucket names; phase B of the Sealanelog rename changes these.
PAGES_PROJECT = "sealanelog"
R2_BUCKET_NAME = "sealanelog-data"

# A DuckDB memory size such as 3GB, 1536MB or 1.5GiB.
MEMORY_SIZE = r"^\d+(\.\d+)?\s*(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$"

# Pre-rename environment names, still read when the SEALANELOG_ name is unset.
LEGACY_ENV_NAMES = {"OPENSEAWATCH_PUBLIC_ORIGIN": "SEALANELOG_PUBLIC_ORIGIN"}
_warned_legacy: set[str] = set()


def warn_legacy_env(names) -> None:
    """Log a one-time deprecation warning per legacy env name; never logs values."""
    for legacy in sorted({str(n).upper() for n in names} & LEGACY_ENV_NAMES.keys()):
        if legacy not in _warned_legacy:
            _warned_legacy.add(legacy)
            logging.getLogger(__name__).warning(
                "Environment variable %s is deprecated; rename it to %s",
                legacy, LEGACY_ENV_NAMES[legacy],
            )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8007, ge=1, le=65535)
    cors_origins: str = f"http://localhost:5173,https://{PAGES_PROJECT}.pages.dev"
    # The project's own Pages host (and its preview deployments) plus the production domain.
    cors_origin_regex: str | None = (
        r"https://([a-z0-9-]+\.)?(openseawatch|sealanelog)\.pages\.dev|https://(openseawatch|sealanelog)\.leosforge\.xyz"
    )
    sealanelog_public_origin: str | None = None
    openseawatch_public_origin: str | None = None  # deprecated fallback, see LEGACY_ENV_NAMES

    duckdb_path: Path = Path("data/hot_buffer.duckdb")
    # Sized next to the live API on a 30 GB host (benchmarks/README.md): 4 threads read 1.4-1.8x
    # faster than 2; without a limit DuckDB may take 80% of RAM.
    duckdb_threads: int = Field(default=4, ge=1, le=64)
    duckdb_memory_limit: str = Field(default="3GB", pattern=MEMORY_SIZE)
    log_file: Path | None = Path("data/logs/sealanelog.log")
    lake_path: Path | None = None
    hot_buffer_retention_hours: int = Field(default=48, gt=0)
    lake_retention_days: int = Field(default=30, gt=0)  # raw ais_positions partitions in the lake
    # Silver and Gold stay off until the owner enables them (docs/SILVER_GOLD_RUNBOOK.md).
    silver_gold_enabled: bool = False
    # Silver positions; at most 90 days, the privacy notice promises it. Gold has no fixed end.
    silver_retention_days: int = Field(default=90, gt=0, le=90)
    gold_snapshot_interval_days: int = Field(default=7, gt=0)
    silver_gold_interval_min: float = Field(default=360, gt=0, allow_inf_nan=False)
    blocklist_spool_dir: Path = Path("data/blocklist_spool")
    lake_flush_interval_min: float = Field(default=15, gt=0, allow_inf_nan=False)
    # Daily compaction of Bronze hourly files; a pass is a no-op until a day leaves the hot
    # buffer, so the first pass after UTC midnight does the work. Its own niced DuckDB instance.
    lake_compaction_enabled: bool = True
    lake_compaction_interval_min: float = Field(default=30, gt=0, allow_inf_nan=False)
    lake_compaction_threads: int = Field(default=2, ge=1, le=64)
    lake_compaction_memory_limit: str = Field(default="1536MB", pattern=MEMORY_SIZE)
    lake_compaction_min_available_gb: float = Field(default=4, ge=0, allow_inf_nan=False)
    snapshot_interval_min: float = Field(default=5, gt=0, allow_inf_nan=False)
    r2_account_id: str = ""
    r2_access_key_id: SecretStr = SecretStr("")
    r2_secret_access_key: SecretStr = SecretStr("")
    r2_bucket: str = R2_BUCKET_NAME
    r2_endpoint_url: AnyHttpUrl | None = None
    enable_digitraffic: bool = True
    barentswatch_enable: bool = True
    barentswatch_client_id: str = ""
    barentswatch_secret: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("barentswatch_client_secret", "barentswatch_secret"),
    )
    barentswatch_secret_id: str | None = None
    barentswatch_token_url: str = "https://id.barentswatch.no/connect/token"
    barentswatch_api_base: str = "https://live.ais.barentswatch.no"
    # Raw NMEA stream of the Norwegian Coastal Administration (NLOD 2.0, no sign-up). Off by
    # default: it repeats what BarentsWatch delivers (see README, "Kystverket raw AIS").
    kystverket_enable: bool = False
    kystverket_host: str = "153.44.253.27"
    kystverket_port: int = Field(default=5631, ge=1, le=65535)
    # Hong Kong Marine Department arrivals and departures via DATA.GOV.HK, polled as port calls.
    hk_mardep_enable: bool = True
    hk_mardep_interval_min: float = Field(default=20, gt=0, allow_inf_nan=False)
    openwaters_api_key: SecretStr = SecretStr("")
    openwaters_tier: Literal["personal", "commercial"] = "personal"
    openwaters_ws_url: str = "wss://ais.openwaters.io/v1/stream"
    openwaters_preset: Literal["global_ports_non_nordic", "global_ports_wide"] = (
        "global_ports_non_nordic"
    )
    # Open Waters connections sharing the boxes; at most the token's welcome-frame conns.
    openwaters_streams: int = Field(default=1, ge=1, le=5)
    openwaters_bbox: Annotated[
        OpenWatersCorners | list[OpenWatersCorners | OpenWatersBox] | None, NoDecode
    ] = None
    openwaters_watchlist: list[MMSI] = Field(default_factory=list)
    opensanctions_csv_url: str = (
        "https://data.opensanctions.org/datasets/latest/maritime/maritime.csv"
    )
    replay_file: Path | None = None

    @field_validator("sealanelog_public_origin", "openseawatch_public_origin", mode="before")
    @classmethod
    def empty_public_origin(cls, value):
        return value or None

    @model_validator(mode="after")
    def use_legacy_public_origin(self):
        if self.openseawatch_public_origin and not self.sealanelog_public_origin:
            warn_legacy_env(["OPENSEAWATCH_PUBLIC_ORIGIN"])
            self.sealanelog_public_origin = self.openseawatch_public_origin
        return self

    @property
    def public_origin(self) -> str | None:
        return self.sealanelog_public_origin

    @field_validator("r2_endpoint_url", mode="before")
    @classmethod
    def empty_endpoint(cls, value):
        return value or None

    @field_validator("openwaters_bbox", mode="before")
    @classmethod
    def decode_openwaters_bbox(cls, value):
        if isinstance(value, str):
            return json.loads(value) if value.strip() else None
        return value

    @field_validator("log_file", mode="before")
    @classmethod
    def empty_log_file(cls, value):
        return value or None

    @field_validator("barentswatch_secret_id", mode="before")
    @classmethod
    def empty_secret_id(cls, value):
        return value or None

    @property
    def log_path(self) -> Path | None:
        return ROOT / self.log_file if self.log_file else None

    @property
    def blocklist_spool(self) -> Path:
        return ROOT / self.blocklist_spool_dir

    @property
    def database(self) -> Path:
        return ROOT / self.duckdb_path

    @property
    def r2_enabled(self) -> bool:
        return all(
            (
                self.r2_account_id,
                self.r2_access_key_id.get_secret_value(),
                self.r2_secret_access_key.get_secret_value(),
                self.r2_bucket,
            )
        )

    @property
    def lake_base_uri(self) -> str:
        if self.r2_enabled:
            return f"r2://{self.r2_bucket}"
        return str(ROOT / self.lake_path if self.lake_path else self.database.parent / "lake")
