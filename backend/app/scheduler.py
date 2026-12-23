"""Background jobs with cross-process leases (no duplicate jobs when running several API replicas or a separate
worker), per-job health, bounded failure handling and graceful cancellation."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.db import session_scope
from app.ml import crypto_engine, registry
from app.models import JobLease, Watchlist
from app.news.service import refresh_news
from app.reliability import health, utcnow
from app.services import agent, calendar, learning, market, paper, research_jobs, scanner, tactics, valuation

log = logging.getLogger("qti.scheduler")
OWNER = f"{socket.gethostname()}:{os.getpid()}"
CORE_ASSETS = ["BTC", "ETH", "SOL"]
DEFAULT_WATCHLIST = ["NVDA", "AAPL", "MSFT", "TSLA", "AMD", "AMZN", "META", "GOOGL", "PLTR", "COIN", "MSTR", "HOOD",
                     "^GSPC", "^NDX", "^DJI", "^RUT", "SPY", "QQQ", "IWM", "^VIX"]
job_state: dict[str, dict[str, Any]] = {}


def acquire(name: str, ttl: float) -> bool:
    now = utcnow()
    exp = now + timedelta(seconds=ttl)
    with session_scope() as s:
        res = s.execute(update(JobLease).where(JobLease.name == name, (JobLease.expires_at < now) | (JobLease.owner == OWNER))
                        .values(owner=OWNER, expires_at=exp))
        if res.rowcount:  # type: ignore[attr-defined]
            return True
        if s.scalar(select(JobLease.name).where(JobLease.name == name)):
            return False
    try:
        with session_scope() as s:
            s.add(JobLease(name=name, owner=OWNER, expires_at=exp))
        return True
    except IntegrityError:
        return False


def release(name: str, success: bool) -> None:
    with session_scope() as s:
        lease = s.get(JobLease, name)
        if lease and lease.owner == OWNER:
            lease.expires_at = utcnow()
            if success:
                lease.last_success = utcnow()


async def run_job(name: str, fn: Callable[[], Awaitable[Any]], timeout: float) -> None:
    if not acquire(name, timeout + 30):
        job_state[name] = {**job_state.get(name, {}), "skipped": "lease held by another worker"}
        return
    t0 = time.monotonic()
    ok = False
    try:
        result = await asyncio.wait_for(fn(), timeout=timeout)
        ok = True
        dur = time.monotonic() - t0
        job_state[name] = {"last_run": utcnow().isoformat(), "ok": True, "duration_s": round(dur, 2),
                           "result": result if isinstance(result, dict | int | str | None) else str(result)}
        health.success(f"job:{name}", kind="job", duration_s=round(dur, 2))
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        job_state[name] = {"last_run": utcnow().isoformat(), "ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
        health.failure(f"job:{name}", e, kind="job")
    finally:
        try:
            release(name, ok)
        except Exception:  # noqa: BLE001
            log.exception("lease release failed")


async def loop(name: str, fn: Callable[[], Awaitable[Any]], every: float, timeout: float, initial_delay: float = 0) -> None:
    await asyncio.sleep(initial_delay)
    while True:
        await run_job(name, fn, timeout)
        # Back off after repeated failures (bounded) so a dead provider isn't hammered.
        fails = health.get(f"job:{name}", "job").consecutive_failures
        await asyncio.sleep(every * min(8, 2 ** max(0, fails - 1)) if fails else every)


# ---------------------------------------------------------------- jobs
async def job_market() -> dict[str, Any]:
    ok, failed = 0, []
    for a in market.assets():
        try:
            await market.crypto_quote(a, max_age=0)
            ok += 1
        except market.NoDataError:
            failed.append(a)
    for a in CORE_ASSETS:
        try:
            market.record_book_snapshot(await market.crypto_book(a, max_age=0))
        except market.NoDataError:
            failed.append(f"{a}:book")
    if ok == 0:
        raise RuntimeError(f"no crypto quotes available ({failed})")
    return {"quotes_ok": ok, "failed": failed}


async def job_candles() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for a in CORE_ASSETS:
        out[a] = await market.sync_crypto_candles(a, "5m", target_bars=60 * 288)
        out[a]["resolved_predictions"] = crypto_engine.resolve_predictions(a)
        if registry.active(crypto_engine.family(a)):
            try:
                crypto_engine.predict(a, log=True)
            except crypto_engine.InsufficientData as e:
                out[a]["predict"] = str(e)
    out["settled_binaries"] = paper.settle_binaries()
    await paper.portfolio(snapshot=True)
    return out


async def job_train_bootstrap() -> dict[str, Any]:
    """Train the first model per asset once data exists; weekly, train a *candidate* (never auto-promoted)."""
    out: dict[str, Any] = {}
    for a in CORE_ASSETS:
        act = registry.active(crypto_engine.family(a))
        versions = registry.list_versions(crypto_engine.family(a))
        newest = versions[0]["created_at"] if versions else None
        due = act is None or (newest and utcnow().isoformat() > _plus_days(newest, 7))
        if not due:
            continue
        try:
            info = await crypto_engine.train_async(a)
            out[a] = {"version": info["version"], "status": info["status"]}
        except crypto_engine.InsufficientData as e:
            out[a] = {"skipped": str(e)}
    return out


def _plus_days(iso: str, d: int) -> str:
    from datetime import datetime

    return (datetime.fromisoformat(iso) + timedelta(days=d)).isoformat()


async def job_stocks() -> dict[str, Any]:
    with session_scope() as s:
        syms = [w.symbol for w in s.scalars(select(Watchlist)).all()]
    ok, failed = 0, {}
    for sym in syms:
        try:
            await market.equity_quote(sym, max_age=0)
            ok += 1
        except market.NoDataError as e:
            failed[sym] = str(e)[:120]
    if syms and ok == 0:
        raise RuntimeError(f"no equity quotes available: {list(failed.items())[:2]}")
    return {"ok": ok, "failed": failed}


async def job_stock_history() -> dict[str, Any]:
    with session_scope() as s:
        syms = [w.symbol for w in s.scalars(select(Watchlist)).all()]
    out = {}
    for sym in syms:
        try:
            out[sym] = (await market.sync_equity_candles(sym, "1d"))["added"]
        except Exception as e:  # noqa: BLE001
            out[sym] = f"error: {e}"[:120]
    return out


async def job_tactics_research() -> dict[str, Any]:
    """Re-run the walk-forward research when the last run is older than ~20h (checked hourly)."""
    return await tactics.run_research()


async def job_learning() -> dict[str, Any]:
    """Review newly closed simulated trades; propose (never apply) rule changes after each new research run."""
    out = await learning.review_closed()
    out["proposals"] = (await learning.propose())["proposals"]
    return out


def seed_watchlist() -> None:
    with session_scope() as s:
        if s.scalar(select(Watchlist.symbol).limit(1)) is None:
            for sym in DEFAULT_WATCHLIST:
                kind = "index" if sym.startswith("^") else "etf" if sym in ("SPY", "QQQ", "IWM") else "equity"
                s.add(Watchlist(symbol=sym, kind=kind))


def start() -> list[asyncio.Task[None]]:
    cfg = get_settings()
    specs: list[tuple[str, Callable[[], Awaitable[Any]], float, float, float]] = [
        ("market", job_market, cfg.market_refresh_seconds, 60, 1),
        ("candles", job_candles, 300, 600, 5),
        ("news", refresh_news, cfg.news_refresh_seconds, 240, 10),
        ("calendar", calendar.refresh_calendar, cfg.calendar_refresh_seconds, 180, 15),
        ("stocks", job_stocks, cfg.stock_refresh_seconds, 120, 20),
        ("stock_history", job_stock_history, 6 * 3600, 600, 30),
        ("train", job_train_bootstrap, 1800, 1800, 90),
        ("agent", agent.run_cycle, cfg.agent_interval_seconds, 600, 45),
        ("universe", scanner.refresh_universe_if_due, 12 * 3600, 600, 60),
        ("scanner", scanner.scan_batch, cfg.scanner_interval_seconds, 900, 120),
        ("valuation", valuation.value_batch, 1800, 900, 300),
        ("tactics_research", job_tactics_research, 3600, 1800, 400),
        ("tactics_live", tactics.scan_live, 900, 600, 600),
        ("learning", job_learning, 3600, 900, 700),
        ("regime", research_jobs.job_regime, 1800, 300, 150),
        ("daytrading", research_jobs.job_daytrading, 300, 280, 200),
        ("reversal", research_jobs.job_reversal, 6 * 3600, 1800, 900),
        ("conviction", research_jobs.job_conviction, 6 * 3600, 1800, 1000),
        ("research_daily", research_jobs.job_research_daily, 24 * 3600, 1800, 1200),
        ("skills11", research_jobs.job_skills11, 2 * 3600, 2400, 1500),
        ("skills11_daily", research_jobs.job_skills11_daily, 24 * 3600, 3000, 2400),
    ]
    tasks = []
    for name, fn, every, timeout, delay in specs:
        tasks.append(asyncio.create_task(loop(name, fn, every, timeout, delay), name=f"job:{name}"))
        health.get(f"job:{name}", "job").detail["interval_s"] = every
    return tasks
