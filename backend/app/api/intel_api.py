"""Tactics, market intelligence (Solana, Gold, Top 3 Hot Stocks, VIX risk) and learning endpoints. Read-only research:
nothing here places orders; all trades referenced are simulated."""

from __future__ import annotations

import asyncio
from typing import Any

import pandas as pd
from fastapi import APIRouter, Query

from app.api.common import clean, guarded
from app.db import session_scope
from app.models import AgentPosition
from app.reliability import as_utc
from app.services import learning, markets, tactics

router = APIRouter(tags=["intel"])


# ------------------------------------------------------------------ tactics
@router.get("/tactics/overview")
async def tactics_overview() -> dict[str, Any]:
    return clean(await guarded(lambda: asyncio.to_thread(tactics.overview)))


@router.get("/tactics/strategy/{key}")
async def tactics_strategy(key: str) -> dict[str, Any]:
    return clean(await guarded(lambda: asyncio.to_thread(tactics.strategy_detail, key)))


@router.get("/tactics/results")
async def tactics_results(run_id: int | None = None, strategy: str | None = None) -> dict[str, Any]:
    return clean({"run": tactics.run_info(run_id), "items": tactics.results(run_id, strategy)})


@router.get("/tactics/opportunities")
async def tactics_opportunities(include_none: bool = False) -> dict[str, Any]:
    return clean(tactics.opportunities(include_none))


@router.get("/tactics/signals")
async def tactics_signals(strategy: str | None = None, limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
    return clean({"items": tactics.forward_signals(strategy, limit), "simulated": True})


@router.post("/tactics/scan")
async def tactics_scan() -> dict[str, Any]:
    return clean(await guarded(tactics.scan_live))


@router.post("/tactics/research")
async def tactics_research(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: tactics.run_research(force=force)))


# ------------------------------------------------------------------ markets
@router.get("/intel/solana")
async def intel_solana() -> dict[str, Any]:
    return clean(await guarded(markets.solana))


@router.get("/intel/gold")
async def intel_gold() -> dict[str, Any]:
    return clean(await guarded(markets.gold))


@router.get("/intel/hot-stocks")
async def intel_hot(refresh: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: markets.hot_stocks(refresh)))


@router.get("/intel/hot-stocks/history")
async def intel_hot_history(limit: int = Query(20, ge=1, le=200)) -> dict[str, Any]:
    return clean({"items": markets.hot_history(limit)})


@router.get("/intel/vix-risk")
async def intel_vix_risk() -> dict[str, Any]:
    return clean(await guarded(markets.vix_risk))


# ------------------------------------------------------------------ learning
@router.get("/learning/summary")
async def learning_summary() -> dict[str, Any]:
    return clean(await guarded(lambda: asyncio.to_thread(learning.summary)))


@router.get("/learning/reviews")
async def learning_reviews() -> dict[str, Any]:
    return clean({"items": {str(k): v for k, v in learning.reviews().items()}, "simulated": True})


@router.get("/learning/versions")
async def learning_versions(strategy: str | None = None) -> dict[str, Any]:
    return clean({"items": tactics.versions(strategy)})


@router.post("/learning/review")
async def learning_review_now() -> dict[str, Any]:
    return clean(await guarded(learning.review_closed))


@router.get("/learning/trade/{position_id}")
async def learning_trade(position_id: int) -> dict[str, Any]:
    """A closed or open simulated trade with its review and the daily bars around it (for the replay chart)."""

    async def go() -> dict[str, Any]:
        with session_scope() as s:
            p = s.get(AgentPosition, position_id)
            if p is None:
                raise KeyError(position_id)
            pos = {c.name: getattr(p, c.name) for c in AgentPosition.__table__.columns}
        for k in ("opened_at", "closed_at"):
            if pos.get(k) is not None:
                pos[k] = as_utc(pos[k]).isoformat()  # type: ignore[union-attr]
        df = await learning._bars(pos["symbol"])
        t0 = pd.Timestamp(pos["opened_at"]).tz_convert("UTC").normalize()
        t1 = pd.Timestamp(pos["closed_at"]).tz_convert("UTC").normalize() if pos.get("closed_at") else df.index[-1]
        i0 = max(0, int(df.index.searchsorted(t0)) - 120)
        i1 = min(len(df), int(df.index.searchsorted(t1)) + 15)
        sub = df.iloc[i0:i1]
        bars = [{"t": int(ix.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume}
                for ix, r in sub.iterrows()]
        review = learning.reviews().get(position_id)
        if review is None and pos.get("status") == "closed":
            a = await learning.review_position(position_id)
            review = {"analysis": a} if a else None
        return {"position": pos, "review": review, "bars": bars, "entry_t": int(t0.timestamp()), "exit_t": int(t1.timestamp()) if pos.get("closed_at") else None,
                "simulated": True, "note": "Simulated paper trade. The trade record is never modified by later learning."}

    return clean(await guarded(go))
