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

    # Autonomous trading agent. Paper (simulated) mode only. LIVE execution is not implemented: the live broker
    # adapter is a disabled stub, and this flag alone can never enable it (see app/services/broker.py).
    trading_mode: str = Field("paper", description="paper only; 'live' is refused by the broker layer")
    live_trading_enabled: bool = False
    agent_enabled: bool = True
    agent_interval_seconds: int = 300
    agent_starting_balance: float = 100_000.0
    agent_cash_reserve_pct: float = 0.20  # never invest more than 80%
    agent_max_position_pct: float = 0.10  # per symbol, of equity
    agent_max_exposure_pct: float = 0.80
    agent_max_positions: int = 8
    agent_risk_per_trade_pct: float = 0.005  # equity at risk to the stop
    agent_min_score: float = 0.62
    agent_fee_bps: float = 2.0
    agent_slippage_bps: float = 5.0
    agent_max_sector_positions: int = 3
    agent_daily_loss_limit_pct: float = 0.03
    # Decision engine: "v2" (quality gates + revised exits, validated on hold-out data) or "v1" (original rules).
    agent_engine_version: str = "v2"
    agent_earnings_blackout_days: int = 5
    scanner_batch_size: int = 40
    scanner_interval_seconds: int = 900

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
