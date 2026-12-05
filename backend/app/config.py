"""Application configuration. All secrets come from environment variables, never from source."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="QTI_", extra="ignore", protected_namespaces=("settings_",))

    env: str = Field("development", description="development | staging | production")
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'qti.db').as_posix()}"
    model_dir: Path = BASE_DIR / "data" / "models"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    rate_limit_per_minute: int = 240

    # Background jobs
    scheduler_enabled: bool = True
    market_refresh_seconds: int = 30
    news_refresh_seconds: int = 300
    calendar_refresh_seconds: int = 6 * 3600
    stock_refresh_seconds: int = 120
    snapshot_refresh_seconds: int = 60
    settle_refresh_seconds: int = 60

    # Data providers
    crypto_assets: str = "BTC,ETH,SOL,XRP,DOGE,ADA,AVAX,LINK"
    enable_yahoo: bool = Field(
        True,
        description="Yahoo Finance chart endpoint: keyless but unofficial/undocumented; delayed quotes.",
    )
    enable_kalshi: bool = True
    finnhub_api_key: str = ""
    sec_user_agent: str = Field(
        "",
        description="SEC EDGAR requires a descriptive User-Agent with contact info, e.g. 'MyApp admin@example.org'.",
    )
    anthropic_api_key: str = Field("", alias="ANTHROPIC_API_KEY")
    anthropic_model: str = "claude-opus-5-5"
    llm_max_summaries_per_cycle: int = 10

    http_timeout_seconds: float = 12.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def crypto_asset_list(self) -> list[str]:
        return [a.strip().upper() for a in self.crypto_assets.split(",") if a.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
