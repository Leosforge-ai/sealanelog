import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.schemas import MMSI, Latitude, Longitude

ROOT = Path(__file__).resolve().parents[2]
OpenWatersCorners = tuple[tuple[Latitude, Longitude], tuple[Latitude, Longitude]]
OpenWatersBox = tuple[Latitude, Longitude, Latitude, Longitude]

# Cloudflare Pages project and R2 bucket names.
PAGES_PROJECT = "sealanelog"
R2_BUCKET_NAME = "sealanelog-data"

# A DuckDB memory size such as 3GB, 1536MB or 1.5GiB.
MEMORY_SIZE = r"^\d+(\.\d+)?\s*(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8007, ge=1, le=65535)
    cors_origins: str = f"http://localhost:5173,https://{PAGES_PROJECT}.pages.dev"
    # The project's own Pages host (and its preview deployments) plus the production domain.
    cors_origin_regex: str | None = (
        r"https://([a-z0-9-]+\.)?sealanelog\.pages\.dev|https://sealanelog\.leosforge\.xyz"
    )
    sealanelog_public_origin: str | None = None

    duckdb_path: Path = Path("data/hot_buffer.duckdb")
    # Sized next to the live API on a 30 GB host (benchmarks/README.md): 4 threads read 1.4-1.8x
    # faster than 2; without a limit DuckDB may take 80% of RAM.
    duckdb_threads: int = Field(default=4, ge=1, le=64)
    duckdb_memory_limit: str = Field(default="2GB", pattern=MEMORY_SIZE)
    # Where DuckDB spills what does not fit in the memory limit (a sub-folder per instance), and
    # the most it may keep there. Unset: next to the hot buffer. Point it at a large disk.
    duckdb_temp_directory: Path | None = None
    duckdb_max_temp_directory_size: str = Field(default="5GB", pattern=MEMORY_SIZE)
    log_file: Path | None = Path("data/logs/sealanelog.log")
    lake_path: Path | None = None
    hot_buffer_retention_hours: int = Field(default=48, gt=0)
    lake_retention_days: int = Field(default=30, gt=0)  # raw ais_positions partitions in the lake
    # Silver and Gold: off by default, on in production via the unit (docs/SILVER_GOLD_RUNBOOK.md).
    silver_gold_enabled: bool = False
    # Silver positions; at most 90 days, the privacy notice promises it. Gold has no fixed end.
    silver_retention_days: int = Field(default=90, gt=0, le=90)
    gold_snapshot_interval_days: int = Field(default=7, gt=0)
    silver_gold_interval_min: float = Field(default=360, gt=0, allow_inf_nan=False)
    # Load the land mask, coastline and sea-lane graph of the route repair (about 1.5 GB) at
    # startup, before the writer runs, so no write ever waits for the first load.
    route_repair_preload: bool = True
    # Free the land mask, coastline and graph (1.5 GB) after this many minutes without a repair,
    # and the 0.3 GB raster copy of the mask likewise; 0 keeps them for the life of the process.
    route_repair_idle_release_min: float = Field(default=10, ge=0, allow_inf_nan=False)
    # Analysis pages: the source variant shown first, and whether the variant with every source
    # (Open Waters personal-tier data included, not cleared for commercial use) is offered.
    analysis_default_variant: Literal["cleared", "all"] = "cleared"
    analysis_all_sources: bool = False
    blocklist_spool_dir: Path = Path("data/blocklist_spool")
    lake_flush_interval_min: float = Field(default=15, gt=0, allow_inf_nan=False)
    # Daily compaction of Bronze hourly files; a pass is a no-op until a day leaves the hot
    # buffer, so the first pass after UTC midnight does the work. Its own niced DuckDB instance.
    lake_compaction_enabled: bool = True
    lake_compaction_interval_min: float = Field(default=30, gt=0, allow_inf_nan=False)
    lake_compaction_threads: int = Field(default=2, ge=1, le=64)
    lake_compaction_memory_limit: str = Field(default="1GB", pattern=MEMORY_SIZE)
    lake_compaction_max_temp_directory_size: str = Field(default="2GB", pattern=MEMORY_SIZE)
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

    @field_validator("sealanelog_public_origin", mode="before")
    @classmethod
    def empty_public_origin(cls, value):
        return value or None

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
    def temp_directory(self) -> Path:
        return ROOT / self.duckdb_temp_directory if self.duckdb_temp_directory else (
            self.database.parent / "duckdb_tmp"
        )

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
