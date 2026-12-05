from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.common import asset_param, clean, guarded
from app.providers.stocks import normalize_symbol
from app.services import paper

router = APIRouter(tags=["paper-trading"])


@router.get("/paper")
async def portfolio() -> dict[str, Any]:
    return clean(await guarded(lambda: paper.portfolio()))


class SpotIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)
    asset_class: Literal["crypto", "equity"]
    side: Literal["long", "short"]
    notional: float = Field(gt=0, le=1e8)


@router.post("/paper/spot")
async def open_spot(body: SpotIn) -> dict[str, Any]:
    sym = asset_param(body.symbol) if body.asset_class == "crypto" else normalize_symbol(body.symbol)
    return clean(await guarded(lambda: paper.open_spot(sym, body.asset_class, body.side, body.notional)))


class BinaryIn(BaseModel):
    asset: str
    strike: float = Field(gt=0)
    settle_at: datetime
    side: Literal["yes", "no"]
    price: float = Field(gt=0, lt=1)
    contracts: float = Field(gt=0, le=1e6)
    slippage: float = Field(0.0, ge=0, le=0.2)


@router.post("/paper/binary")
async def open_binary(body: BinaryIn) -> dict[str, Any]:
    a = asset_param(body.asset)
    return clean(await guarded(lambda: paper.open_binary(a, body.strike, body.settle_at, body.side, body.price,
                                                         body.contracts, body.slippage)))


@router.post("/paper/close/{position_id}")
async def close(position_id: int) -> dict[str, Any]:
    return clean(await guarded(lambda: paper.close_spot(position_id)))


class ConfigIn(BaseModel):
    fee_bps: float = Field(ge=0, le=500)
    slippage_bps: float = Field(ge=0, le=500)


@router.put("/paper/config")
async def configure(body: ConfigIn) -> dict[str, Any]:
    return await guarded(lambda: _sync(paper.configure, body.fee_bps, body.slippage_bps))


class ResetIn(BaseModel):
    starting_balance: float = Field(ge=100, le=1e9)


@router.post("/paper/reset")
async def reset(body: ResetIn) -> dict[str, Any]:
    return await guarded(lambda: _sync(paper.reset, body.starting_balance))


async def _sync(fn: Any, *args: Any) -> Any:
    return fn(*args)
