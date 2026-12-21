"""ORM tables."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Candle(Base):
    """Historical OHLCV bars from real providers (never synthesized)."""

    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "ts", name="uq_candle"),
        Index("ix_candle_lookup", "symbol", "interval", "ts"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    interval: Mapped[str] = mapped_column(String(8))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32))


class BookSnapshot(Base):
    """Live order book microstructure, recorded so it can later become a model feature."""

    __tablename__ = "book_snapshots"
    __table_args__ = (Index("ix_book_symbol_ts", "symbol", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    mid: Mapped[float] = mapped_column(Float)
    spread_bps: Mapped[float] = mapped_column(Float)
    imbalance: Mapped[float] = mapped_column(Float)
    bid_depth: Mapped[float] = mapped_column(Float)
    ask_depth: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32))


class NewsItem(Base):
    __tablename__ = "news_items"
    __table_args__ = (Index("ix_news_published", "published_at"), Index("ix_news_cluster", "cluster_id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(String(1024), unique=True)
    headline: Mapped[str] = mapped_column(String(1024))
    source: Mapped[str] = mapped_column(String(128))
    feed: Mapped[str] = mapped_column(String(128))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    region: Mapped[str] = mapped_column(String(64))
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    assets: Mapped[list[str]] = mapped_column(JSON, default=list)
    tickers: Mapped[list[str]] = mapped_column(JSON, default=list)
    raw_summary: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    summary_method: Mapped[str] = mapped_column(String(32), default="extractive")
    ai_analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    story_type: Mapped[str] = mapped_column(String(32), default="report")
    event_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    sentiment: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    relevance: Mapped[float] = mapped_column(Float, default=0.0)
    volatility_relevance: Mapped[float] = mapped_column(Float, default=0.0)
    time_sensitivity: Mapped[str] = mapped_column(String(16), default="low")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    is_breaking: Mapped[bool] = mapped_column(Boolean, default=False)
    cluster_id: Mapped[str] = mapped_column(String(64), default="")
    duplicate_count: Mapped[int] = mapped_column(Integer, default=1)


class EconEvent(Base):
    __tablename__ = "econ_events"
    __table_args__ = (UniqueConstraint("uid", name="uq_econ_uid"), Index("ix_econ_time", "scheduled_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(256))
    name: Mapped[str] = mapped_column(String(256))
    country: Mapped[str] = mapped_column(String(32))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    time_known: Mapped[bool] = mapped_column(Boolean, default=True)
    importance: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(String(512))
    series_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expected_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64))  # e.g. crypto_BTC_1h, stock_NVDA_5d
    version: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(16), default="candidate")  # candidate|active|retired|rejected
    path: Mapped[str] = mapped_column(String(512))
    n_samples: Mapped[int] = mapped_column(Integer)
    data_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON)
    weights: Mapped[dict[str, Any]] = mapped_column(JSON)
    features: Mapped[list[str]] = mapped_column(JSON)
    notes: Mapped[str] = mapped_column(Text, default="")


class PredictionLog(Base):
    """Every live prediction, later resolved against the realized outcome to monitor quality."""

    __tablename__ = "prediction_log"
    __table_args__ = (Index("ix_pred_family_ts", "family", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    settle_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reference_price: Mapped[float] = mapped_column(Float)
    p_up: Mapped[float] = mapped_column(Float)
    regime: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PaperAccount(Base):
    __tablename__ = "paper_accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    starting_balance: Mapped[float] = mapped_column(Float)
    cash: Mapped[float] = mapped_column(Float)
    fee_bps: Mapped[float] = mapped_column(Float, default=10.0)
    slippage_bps: Mapped[float] = mapped_column(Float, default=5.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaperPosition(Base):
    __tablename__ = "paper_positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))  # spot | binary
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(8))  # long | short | yes | no
    quantity: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    entry_fee: Mapped[float] = mapped_column(Float)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    strike: Mapped[float | None] = mapped_column(Float, nullable=True)
    settle_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str] = mapped_column(String(256), default="")
    simulated: Mapped[bool] = mapped_column(Boolean, default=True)


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"
    __table_args__ = (Index("ix_equity_acct_ts", "account_id", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("paper_accounts.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    equity: Mapped[float] = mapped_column(Float)
    cash: Mapped[float] = mapped_column(Float)


class ErrorEvent(Base):
    __tablename__ = "error_events"
    __table_args__ = (Index("ix_error_ts", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    component: Mapped[str] = mapped_column(String(64))
    error_type: Mapped[str] = mapped_column(String(128))
    message: Mapped[str] = mapped_column(Text)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    recovered: Mapped[bool] = mapped_column(Boolean, default=False)


class JobLease(Base):
    """Cross-process lock so only one worker runs a given background job at a time."""

    __tablename__ = "job_leases"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Watchlist(Base):
    __tablename__ = "watchlist"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(16), default="equity")  # equity|etf|index


class UserSetting(Base):
    __tablename__ = "user_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class Bookmark(Base):
    __tablename__ = "bookmarks"
    news_id: Mapped[int] = mapped_column(ForeignKey("news_items.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ------------------------------------------------------------------ autonomous agent (paper mode)
class AgentPosition(Base):
    """A position opened by the trading agent. Only created from a broker-confirmed fill."""

    __tablename__ = "agent_positions"
    __table_args__ = (Index("ix_agentpos_status", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account: Mapped[str] = mapped_column(String(32), default="agent")
    mode: Mapped[str] = mapped_column(String(8), default="paper")  # paper | live
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(128), default="")
    sector: Mapped[str | None] = mapped_column(String(64), nullable=True)
    side: Mapped[str] = mapped_column(String(8), default="long")
    quantity: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    entry_fee: Mapped[float] = mapped_column(Float, default=0.0)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    stop_loss: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    initial_stop: Mapped[float] = mapped_column(Float)
    atr_at_entry: Mapped[float] = mapped_column(Float)
    highest_price: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    entry_reason: Mapped[str] = mapped_column(Text, default="")
    sizing: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_marked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TradeOrder(Base):
    """Order lifecycle: pending -> submitted -> filled | rejected | cancelled. Never 'filled' without a broker
    confirmation (the simulated paper broker in paper mode)."""

    __tablename__ = "trade_orders"
    __table_args__ = (UniqueConstraint("client_order_id", name="uq_client_order_id"), Index("ix_order_ts", "created_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64))
    account: Mapped[str] = mapped_column(String(32), default="agent")
    mode: Mapped[str] = mapped_column(String(8), default="paper")
    broker: Mapped[str] = mapped_column(String(32), default="paper-sim")
    symbol: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(8))  # buy | sell
    intent: Mapped[str] = mapped_column(String(16))  # open | close | reduce
    quantity: Mapped[float] = mapped_column(Float)
    order_type: Mapped[str] = mapped_column(String(16), default="market")
    reference_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    broker_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_source: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AgentDecision(Base):
    __tablename__ = "agent_decisions"
    __table_args__ = (Index("ix_decision_ts", "ts"), Index("ix_decision_symbol", "symbol"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(128), default="")
    action: Mapped[str] = mapped_column(String(12))  # BUY | SELL | REDUCE | HOLD | SKIP
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    factors: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sizing: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    blockers: Mapped[list[str]] = mapped_column(JSON, default=list)
    outcome: Mapped[str] = mapped_column(String(24), default="no_order")  # no_order | order_filled | order_rejected
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agentrun_ts", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    mode: Mapped[str] = mapped_column(String(8), default="paper")
    market_state: Mapped[str] = mapped_column(String(16))
    analysis_only: Mapped[bool] = mapped_column(Boolean, default=False)
    evaluated: Mapped[int] = mapped_column(Integer, default=0)
    actions: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    summary: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSON, default=list)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notif_ts", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(32))  # trade | watchlist | agent | system
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(256), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class WatchlistInfo(Base):
    """Why a watchlist symbol is there (kept separate from the original watchlist table, which stays unchanged)."""

    __tablename__ = "watchlist_info"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # default | manual | ai_discovery
    reason: Mapped[str] = mapped_column(Text, default="")
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    added_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(24), default="watching")  # watching | strengthening | weakening | invalidated
    status_note: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_score: Mapped[float | None] = mapped_column(Float, nullable=True)


class UniverseSymbol(Base):
    """Searchable universe of US-listed companies (SEC company_tickers_exchange) enriched over time."""

    __tablename__ = "universe"
    __table_args__ = (Index("ix_universe_name", "name"),)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    exchange: Mapped[str] = mapped_column(String(32))
    cik: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sic: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sic_description: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shares_outstanding: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares_as_of: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScanSnapshot(Base):
    """Latest computed scan metrics per symbol, from real daily bars."""

    __tablename__ = "scan_snapshots"
    __table_args__ = (Index("ix_scan_score", "score"),)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    price: Mapped[float] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    instrument_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(String(256), nullable=True)


class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (Index("ix_opp_status", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    score: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | invalidated | expired
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ValuationSnapshot(Base):
    """Latest point-in-time valuation multiples per company (feeds sector-median comparisons)."""

    __tablename__ = "valuation_snapshots"
    __table_args__ = (Index("ix_val_sector", "sector"),)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    sector: Mapped[str | None] = mapped_column(String(64), nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    current: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    label: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AnalysisSnapshot(Base):
    """Every full opportunity assessment that was computed, kept for comparison over time."""

    __tablename__ = "analysis_snapshots"
    __table_args__ = (Index("ix_asnap_symbol_time", "symbol", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # opportunity score 0-100
    recommendation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    valuation_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


# ---------------------------------------------------------------- strategy research, tactics and learning (new tables)
class StrategyRun(Base):
    """One research run over all datasets. Runs are kept so performance can be compared over time."""

    __tablename__ = "strategy_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | done | failed
    engine_version: Mapped[str] = mapped_column(String(16), default="1.0")
    notes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class StrategyResult(Base):
    __tablename__ = "strategy_results"
    __table_args__ = (Index("ix_stratres_run", "run_id"), Index("ix_stratres_key", "strategy", "asset", "timeframe"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer)
    strategy: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(16))
    asset: Mapped[str] = mapped_column(String(24))
    asset_class: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(8))
    side: Mapped[str] = mapped_column(String(8))
    n_trades: Mapped[int] = mapped_column(Integer, default=0)
    reliability: Mapped[str] = mapped_column(String(16), default="insufficient")
    rank_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    period_start: Mapped[str] = mapped_column(String(40))
    period_end: Mapped[str] = mapped_column(String(40))
    data_source: Mapped[str] = mapped_column(String(80), default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StrategyVersion(Base):
    """Every rule/parameter set ever used or proposed. Rules are never changed in place: a change is a new version."""

    __tablename__ = "strategy_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | candidate | rejected | retired
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    parent: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TacticState(Base):
    """Current state of one strategy setup on one asset/timeframe/side (live tactics finder)."""

    __tablename__ = "tactic_states"
    __table_args__ = (UniqueConstraint("key", name="uq_tactic_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120))
    strategy: Mapped[str] = mapped_column(String(48))
    asset: Mapped[str] = mapped_column(String(24))
    timeframe: Mapped[str] = mapped_column(String(8))
    side: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(24))  # none | forming | waiting | confirmed | invalidated
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class TacticSignal(Base):
    """A confirmed setup, tracked forward on new bars with the strategy's tested exits (simulated, no order)."""

    __tablename__ = "tactic_signals"
    __table_args__ = (UniqueConstraint("key", "signal_t", name="uq_tactic_signal"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120))
    strategy: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(16))
    asset: Mapped[str] = mapped_column(String(24))
    asset_class: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(8))
    side: Mapped[str] = mapped_column(String(8))
    signal_t: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reference_price: Mapped[float] = mapped_column(Float)
    atr: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | win | loss | flat | expired
    outcome: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TradeReview(Base):
    """Post-trade analysis of a closed simulated position. The position itself is never modified."""

    __tablename__ = "trade_reviews"
    __table_args__ = (UniqueConstraint("position_id", name="uq_review_position"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(Integer)
    symbol: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(8))  # win | loss | flat
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    analysis: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    engine_version: Mapped[str] = mapped_column(String(16), default="1.0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class HotPick(Base):
    """One ranking run of the Top 3 Hot Stocks (kept for history)."""

    __tablename__ = "hot_picks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


# ---------------------------------------------------------------- research, alerts and prediction tracking (new tables)
class IntelSnapshot(Base):
    """A stored result of a research computation (forensics, backtest, regime, research report, ranking...).
    Rows are appended, never rewritten, so earlier analyses stay available."""

    __tablename__ = "intel_snapshots"
    __table_args__ = (Index("ix_intel_kind_key_time", "kind", "key", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    engine_version: Mapped[str] = mapped_column(String(16), default="1.0")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Alert(Base):
    """One developing opportunity (grouped by key). Level changes are appended to `history`; repeats only bump
    `seen_count`, so the user is notified about meaningful changes only."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("key", name="uq_alert_key"), Index("ix_alert_updated", "updated_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120))
    symbol: Mapped[str] = mapped_column(String(24))
    horizon: Mapped[str] = mapped_column(String(16))  # day_trading | swing | long_term
    source: Mapped[str] = mapped_column(String(24))
    level: Mapped[str] = mapped_column(String(24))  # watchlist | potential | confirmed | expired
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    seen_count: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class AiPrediction(Base):
    """A directional call the system made (opportunity, setup, alert), resolved later against real prices."""

    __tablename__ = "ai_predictions"
    __table_args__ = (UniqueConstraint("source", "symbol", "made_on", "horizon_days", name="uq_prediction"),
                      Index("ix_pred_status", "status"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str] = mapped_column(String(24))
    made_on: Mapped[str] = mapped_column(String(10))  # trading date (YYYY-MM-DD) of the reference close
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    direction: Mapped[str] = mapped_column(String(8))  # bullish | bearish | neutral (neutral = WAIT)
    horizon_days: Mapped[int] = mapped_column(Integer)
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")
    strategy: Mapped[str] = mapped_column(String(48), default="")
    regime: Mapped[str] = mapped_column(String(24), default="")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_price: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | resolved
    outcome: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TradeLesson(Base):
    """Structured learning record for one closed simulated trade. The trade itself is never modified; a new engine
    version adds a new row instead of rewriting an old one."""

    __tablename__ = "trade_lessons"
    __table_args__ = (UniqueConstraint("position_id", "engine_version", name="uq_lesson_pos_ver"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(Integer)
    symbol: Mapped[str] = mapped_column(String(16))
    engine_version: Mapped[str] = mapped_column(String(16))
    strategy_version: Mapped[str] = mapped_column(String(32))
    category: Mapped[str] = mapped_column(String(32))
    result_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    record: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
