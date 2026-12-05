"""Capital-turnover research engine for binary ($1 payout) research contracts.

    Score_s = ($1 * p_s - C_s) / (C_s * tau_s)

p_s   estimated probability the contract pays $1
C_s   simulated all-in entry cost per contract (price + fee + slippage)
tau_s expected time (hours) until simulated capital is released

Expected value is evaluated at the point estimate AND at a conservative probability (p minus an uncertainty
haircut from model disagreement and calibration error). Results are research observations, not opportunities.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any


def kalshi_fee(price: float, contracts: float = 1.0, rate: float = 0.07) -> float:
    """Kalshi's published taker fee: ceil_to_cent(rate * C * P * (1 - P)) for C contracts."""
    raw = rate * contracts * price * (1 - price)
    return math.ceil(round(raw * 100, 6)) / 100


@dataclass
class TurnoverResult:
    p: float
    p_conservative: float
    price: float
    fee: float
    slippage: float
    cost: float
    tau_hours: float
    expected_value: float
    expected_value_conservative: float
    roi: float
    score: float | None
    score_conservative: float | None
    break_even_probability: float
    max_contracts_by_liquidity: float | None
    observation: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def capital_turnover(
    p: float, price: float, tau_hours: float, *, fee: float | None = None, slippage: float = 0.0,
    uncertainty: float = 0.0, available_liquidity: float | None = None, contracts: float = 1.0,
) -> TurnoverResult:
    if not 0 <= p <= 1:
        raise ValueError("p must be in [0, 1]")
    if not 0 < price < 1:
        raise ValueError("price must be in (0, 1) for a $1-payout contract")
    if tau_hours <= 0:
        raise ValueError("tau must be positive")
    if uncertainty < 0:
        raise ValueError("uncertainty must be >= 0")
    fee_per = (kalshi_fee(price, contracts) / contracts) if fee is None else fee
    cost = price + fee_per + slippage
    p_cons = max(0.0, p - uncertainty)
    ev = 1.0 * p - cost
    ev_c = 1.0 * p_cons - cost
    score = (1.0 * p - cost) / (cost * tau_hours) if cost > 0 else None
    score_c = (1.0 * p_cons - cost) / (cost * tau_hours) if cost > 0 else None
    if ev_c > 0:
        obs = "Positive theoretical EV even after the uncertainty haircut (research observation only)."
    elif ev > 0:
        obs = "Positive EV at the point estimate only; not robust to model uncertainty."
    else:
        obs = "No positive theoretical expected value after costs."
    return TurnoverResult(
        p=p, p_conservative=p_cons, price=price, fee=fee_per, slippage=slippage, cost=cost, tau_hours=tau_hours,
        expected_value=ev, expected_value_conservative=ev_c, roi=ev / cost, score=score, score_conservative=score_c,
        break_even_probability=cost, max_contracts_by_liquidity=available_liquidity, observation=obs,
    )


def uncertainty_haircut(disagreement: float | None, ece: float | None, z: float = 1.0) -> float:
    """Combined probability uncertainty: model disagreement and validation calibration error, in quadrature."""
    d = disagreement or 0.0
    e = ece or 0.0
    return z * math.sqrt(d * d + e * e)
