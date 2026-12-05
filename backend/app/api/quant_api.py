from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.common import asset_param, clean, guarded
from app.config import get_settings
from app.ml import crypto_engine, registry
from app.providers import kalshi
from app.reliability import health, utcnow
from app.services import market, montecarlo, quant, research

router = APIRouter(tags=["quant"])


class ScoreIn(BaseModel):
    p: float = Field(ge=0, le=1)
    price: float = Field(gt=0, lt=1)
    tau_hours: float = Field(gt=0, le=24 * 365)
    fee: float | None = Field(None, ge=0, le=0.5)
    slippage: float = Field(0.0, ge=0, le=0.5)
    uncertainty: float = Field(0.0, ge=0, le=0.5)


@router.post("/quant/score")
def score(body: ScoreIn) -> dict[str, Any]:
    try:
        r = quant.capital_turnover(body.p, body.price, body.tau_hours, fee=body.fee, slippage=body.slippage,
                                   uncertainty=body.uncertainty)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {**r.as_dict(), "label": "Theoretical research calculation (simulated entry cost)"}


@router.get("/quant/opportunities/{asset}")
async def opportunities(asset: str, slippage: float = 0.01, max_results: int = 40) -> dict[str, Any]:
    """Real Kalshi quotes (read-only) vs model probabilities. Observations only - nothing is traded."""
    a = asset_param(asset)
    if not get_settings().enable_kalshi:
        raise HTTPException(503, "Kalshi market data disabled (QTI_ENABLE_KALSHI=false)")

    async def go() -> dict[str, Any]:
        q = await market.crypto_quote(a)
        try:
            mkts = await kalshi.markets(a)
            health.success("feed:kalshi", kind="feed")
        except Exception as e:  # noqa: BLE001
            health.failure("feed:kalshi", e, kind="feed")
            raise market.NoDataError(f"Kalshi market data unavailable: {e}") from e
        act = registry.active(crypto_engine.family(a))
        ece = act["metrics"]["ensemble"]["ece"] if act else 0.05
        now = utcnow()
        rows = []
        # Focus on contracts near the money and expiring soonest (most informative for the hourly model).
        mkts = [m for m in mkts if m["yes_ask"] and 0 < m["yes_ask"] < 1]
        mkts.sort(key=lambda m: (m["close_time"], abs(m["strike"] - q["price"])))
        ctx = await asyncio.to_thread(crypto_engine.strike_context, a)
        for m in mkts[: max(1, min(max_results, 100))]:
            close = datetime.fromisoformat(m["close_time"])
            tau_h = (close - now).total_seconds() / 3600
            if tau_h <= 0:
                continue
            pr = crypto_engine.strike_probability(a, q["price"], m["strike"], close, ctx)
            unc = quant.uncertainty_haircut(pr["disagreement"], ece) if pr["method"] == "ensemble" else max(0.1, ece)
            yes = quant.capital_turnover(pr["p"], m["yes_ask"], tau_h, slippage=slippage, uncertainty=unc)
            no = None
            if m.get("no_ask") and 0 < m["no_ask"] < 1:
                no = quant.capital_turnover(1 - pr["p"], m["no_ask"], tau_h, slippage=slippage, uncertainty=unc)
            rows.append({**m, "tau_hours": tau_h, "probability": pr, "uncertainty": unc,
                         "yes": yes.as_dict(), "no": no.as_dict() if no else None})
        rows.sort(key=lambda r: -max(r["yes"]["score_conservative"] or -9, (r["no"] or {}).get("score_conservative") or -9))
        return clean({
            "asset": a, "spot": q["price"], "spot_quality": q["quality"], "spot_source": q["source"], "time": now.isoformat(),
            "model_version": act["version"] if act else None, "rows": rows,
            "formula": "Score = ($1 x p - C) / (C x tau)  with C = ask + Kalshi fee + slippage, tau in hours",
            "label": "Research observations only. Positive EV is theoretical, model-dependent and not a guarantee. "
                     "This application does not and cannot place orders.",
        })
    return await guarded(go)


class MCIn(BaseModel):
    p_est: float = Field(0.55, ge=0, le=1)
    price: float = Field(0.5, gt=0, lt=1)
    fee: float = Field(0.0175, ge=0, le=0.5)
    slippage: float = Field(0.005, ge=0, le=0.5)
    error_sd: float = Field(0.05, ge=0, le=0.5)
    bias: float = Field(0.0, ge=-0.5, le=0.5)
    fraction: float = Field(0.02, gt=0, le=1)
    n_trades: int = Field(200, ge=1, le=5000)
    n_paths: int = Field(5000, ge=100, le=50000)
    start_equity: float = Field(10000, gt=0, le=1e9)
    seed: int | None = 42


@router.post("/montecarlo")
async def mc(body: MCIn) -> dict[str, Any]:
    prm = montecarlo.MCParams(**body.model_dump())
    return clean(await guarded(lambda: asyncio.to_thread(montecarlo.simulate, prm)))


@router.post("/montecarlo/sensitivity")
async def mc_sens(body: MCIn) -> dict[str, Any]:
    prm = montecarlo.MCParams(**body.model_dump())
    return clean(await guarded(lambda: asyncio.to_thread(montecarlo.sensitivity, prm)))


@router.get("/research/event-study/{asset}")
async def event_study(asset: str, min_relevance: float = 0.4, days: int = 14, category: str | None = None,
                      pre: int = 12, post: int = 12) -> dict[str, Any]:
    a = asset_param(asset)
    if not (1 <= days <= 60 and 3 <= pre <= 48 and 3 <= post <= 48):
        raise HTTPException(400, "days 1-60, pre/post 3-48 bars")
    return clean(await guarded(lambda: asyncio.to_thread(research.event_study, a, min_relevance, days, category, pre, post)))


@router.get("/research/correlations")
async def correlations(window: int = 60) -> dict[str, Any]:
    if not 10 <= window <= 250:
        raise HTTPException(400, "window 10-250")
    return clean(await guarded(lambda: research.correlations(window)))
