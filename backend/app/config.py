from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = "http://localhost:5173"
    cors_origin_regex: str | None = None

    duckdb_path: Path = Path("data/hot_buffer.duckdb")
    lake_path: Path = Path("data/lake")
    hot_buffer_retention_hours: int = Field(default=48, gt=0)
    r2_account_id: str = ""
    r2_access_key_id: SecretStr = SecretStr("")
    r2_secret_access_key: SecretStr = SecretStr("")
    r2_bucket: str = ""
    enable_digitraffic: bool = True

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
        return f"r2://{self.r2_bucket}" if self.r2_enabled else str(ROOT / self.lake_path)
