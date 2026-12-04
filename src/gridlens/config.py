from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MARKETS = {
    "DE-LU": {"country": "de", "name": "Germany", "timezone": "Europe/Berlin"},
    "NL": {"country": "nl", "name": "Netherlands", "timezone": "Europe/Amsterdam"},
    "FR": {"country": "fr", "name": "France", "timezone": "Europe/Paris"},
    "BE": {"country": "be", "name": "Belgium", "timezone": "Europe/Brussels"},
    "AT": {"country": "at", "name": "Austria", "timezone": "Europe/Vienna"},
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GRIDLENS_", env_file=".env", extra="ignore")
    data_dir: Path = Path("data")
    data_mode: Literal["synthetic", "live"] = "synthetic"
    api_base_url: str = "https://api.energy-charts.info"
    markets: list[str] = list(MARKETS)
    countries: list[str] = ["de", "nl", "fr", "be", "at"]
    sync_frequency_seconds: int = Field(21600, ge=300)
    backfill_days: int = Field(90, ge=1, le=3660)
    refresh_days: int = Field(7, ge=1, le=90)
    token: str = ""
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_hosts: list[str] = ["localhost", "127.0.0.1", "testserver"]
    allowed_origins: list[str] = ["http://localhost:8000", "http://127.0.0.1:8000"]
    query_timeout: float = Field(10, gt=0, le=120)
    max_rows: int = Field(5000, ge=1, le=20000)
    memory_limit: str = "256MB"
    log_level: str = "INFO"
