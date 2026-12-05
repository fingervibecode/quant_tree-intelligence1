from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.common import asset_param, clean, guarded
from app.ml import crypto_engine, registry
from app.services import backtest

router = APIRouter(tags=["models"])


@router.get("/models/{asset}/prediction")
async def prediction(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    return clean(await guarded(lambda: asyncio.to_thread(crypto_engine.predict, a, True)))


@router.get("/models/{asset}/health")
async def model_health(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    return clean(await guarded(lambda: asyncio.to_thread(crypto_engine.model_health, a)))


@router.get("/models/{asset}/versions")
def versions(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    fam = crypto_engine.family(a)
    return clean({"family": fam, "versions": registry.list_versions(fam), "promotion_rules": registry.PROMOTION_RULES})


@router.post("/models/{asset}/train")
async def train(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    try:
        return clean(await guarded(lambda: crypto_engine.train_async(a)))
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/models/{asset}/promotion-check/{version}")
async def promotion_check(asset: str, version: str) -> dict[str, Any]:
    a = asset_param(asset)
    return clean(await guarded(lambda: asyncio.to_thread(crypto_engine.promotion_check, a, version)))


@router.post("/models/{asset}/promote/{version}")
async def promote(asset: str, version: str, force: bool = False) -> dict[str, Any]:
    """Explicit human approval step. Without force, the validation-based promotion rules must pass."""
    a = asset_param(asset)
    chk = await guarded(lambda: asyncio.to_thread(crypto_engine.promotion_check, a, version))
    if not chk.get("eligible") and not force:
        raise HTTPException(409, {"detail": "promotion rules not met", "check": clean(chk)})
    return clean(registry.set_active(crypto_engine.family(a), version,
                                     reason=f"approved{' (override)' if force else ''}: {chk.get('reason')}"))


@router.post("/models/{asset}/rollback/{version}")
def rollback(asset: str, version: str) -> dict[str, Any]:
    a = asset_param(asset)
    fam = crypto_engine.family(a)
    vs = {v["version"]: v for v in registry.list_versions(fam)}
    if version not in vs:
        raise HTTPException(404, "unknown version")
    if vs[version]["status"] == "rejected":
        raise HTTPException(409, "cannot roll back to a rejected version")
    return clean(registry.set_active(fam, version, reason="manual rollback"))


@router.post("/models/{asset}/reject/{version}")
def reject(asset: str, version: str) -> dict[str, Any]:
    asset_param(asset)
    registry.reject(version, "rejected by user")
    return {"ok": True}


@router.get("/backtest/{asset}")
async def run_backtest(asset: str, threshold: float = Query(0.03, ge=0, le=0.5),
                       half_spread: float = Query(0.01, ge=0, le=0.2), stake: float = Query(100, ge=1, le=1e6),
                       min_tau: float = Query(10, ge=0, le=55)) -> dict[str, Any]:
    a = asset_param(asset)
    return clean(await guarded(lambda: asyncio.to_thread(backtest.run, a, threshold, half_spread, stake, min_tau)))
