"""Monte Carlo simulation of a repeated binary-contract research strategy. Output is SIMULATED, never history.

Each simulated trade buys contracts at all-in cost C = price + fee + slippage with a fixed fraction of equity.
The *true* win probability is the model estimate perturbed by prediction error:
    p_true ~ clip(p_est - bias + N(0, error_sd), 0, 1)   (drawn per trade)
so a mis-calibrated model is explicitly part of the risk analysis.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class MCParams:
    p_est: float = 0.55
    price: float = 0.50
    fee: float = 0.0175
    slippage: float = 0.005
    error_sd: float = 0.05
    bias: float = 0.0
    fraction: float = 0.02
    n_trades: int = 200
    n_paths: int = 5000
    start_equity: float = 10_000.0
    seed: int | None = 42

    def validate(self) -> None:
        if not 0 < self.price < 1:
            raise ValueError("price must be in (0,1)")
        if not 0 <= self.p_est <= 1:
            raise ValueError("p_est must be in [0,1]")
        if not 0 < self.fraction <= 1:
            raise ValueError("fraction must be in (0,1]")
        if not 1 <= self.n_trades <= 5000 or not 100 <= self.n_paths <= 50_000:
            raise ValueError("n_trades in [1,5000], n_paths in [100,50000]")
        if self.n_trades * self.n_paths > 20_000_000:
            raise ValueError("n_trades * n_paths too large (max 20M)")
        if min(self.fee, self.slippage, self.error_sd) < 0 or self.start_equity <= 0:
            raise ValueError("fees, slippage, error_sd must be >= 0 and start_equity > 0")


def simulate(prm: MCParams) -> dict[str, Any]:
    prm.validate()
    rng = np.random.default_rng(prm.seed)
    cost = prm.price + prm.fee + prm.slippage
    if cost >= 1:
        raise ValueError("all-in cost >= $1 payout: every trade loses")
    p_true = np.clip(prm.p_est - prm.bias + rng.normal(0, prm.error_sd, (prm.n_paths, prm.n_trades)), 0, 1)
    wins = rng.random((prm.n_paths, prm.n_trades)) < p_true
    # Per-trade return on staked capital: win -> (1 - cost)/cost, loss -> -1
    r = np.where(wins, (1 - cost) / cost, -1.0)
    growth = 1 + prm.fraction * r
    eq = prm.start_equity * np.cumprod(growth, axis=1)
    eq = np.concatenate([np.full((prm.n_paths, 1), prm.start_equity), eq], axis=1)
    peak = np.maximum.accumulate(eq, axis=1)
    dd = 1 - eq / peak
    max_dd = dd.max(axis=1)
    final = eq[:, -1]
    ret = final / prm.start_equity - 1
    pcts = [5, 25, 50, 75, 95]
    band = np.percentile(eq, pcts, axis=0)
    step = max(1, prm.n_trades // 100)
    idx = list(range(0, prm.n_trades + 1, step))
    if idx[-1] != prm.n_trades:
        idx.append(prm.n_trades)
    hist_r, edges_r = np.histogram(ret, bins=40)
    hist_d, edges_d = np.histogram(max_dd, bins=30)
    sample_paths = eq[rng.choice(prm.n_paths, size=min(20, prm.n_paths), replace=False)][:, idx]
    theo_ev = prm.p_est * 1 - cost
    return {
        "label": "SIMULATED - hypothetical Monte Carlo scenarios, not historical or expected performance",
        "params": prm.__dict__,
        "all_in_cost": cost,
        "theoretical_ev_per_contract": theo_ev,
        "break_even_p": cost,
        "stats": {
            "mean_return": float(ret.mean()), "median_return": float(np.median(ret)),
            "p_loss": float((ret < 0).mean()), "p_drawdown_gt_20pct": float((max_dd > 0.2).mean()),
            "p_ruin_50pct": float((final < 0.5 * prm.start_equity).mean()),
            "return_ci90": [float(np.percentile(ret, 5)), float(np.percentile(ret, 95))],
            "max_drawdown_median": float(np.median(max_dd)), "max_drawdown_p95": float(np.percentile(max_dd, 95)),
            "volatility_per_trade": float(np.log(growth).std()),
            "var95_return": float(np.percentile(ret, 5)), "cvar95_return": float(ret[ret <= np.percentile(ret, 5)].mean()),
        },
        "fan": {"x": idx, **{f"p{p}": band[i][idx].tolist() for i, p in enumerate(pcts)}},
        "sample_paths": sample_paths.tolist(),
        "return_hist": {"counts": hist_r.tolist(), "edges": edges_r.tolist()},
        "drawdown_hist": {"counts": hist_d.tolist(), "edges": edges_d.tolist()},
    }


def sensitivity(base: MCParams) -> dict[str, Any]:
    """Re-run with one parameter varied at a time (smaller path count) - fees, slippage, prediction error."""
    out: dict[str, Any] = {}
    grids = {
        "fee": [0.0, 0.01, 0.02, 0.03, 0.05],
        "slippage": [0.0, 0.005, 0.01, 0.02, 0.04],
        "error_sd": [0.0, 0.03, 0.06, 0.1, 0.15],
        "bias": [-0.02, 0.0, 0.02, 0.05, 0.08],
    }
    for k, vals in grids.items():
        rows = []
        for v in vals:
            p = MCParams(**{**base.__dict__, k: v, "n_paths": min(base.n_paths, 2000)})
            try:
                s = simulate(p)["stats"]
                rows.append({"value": v, "median_return": s["median_return"], "p_loss": s["p_loss"],
                             "max_drawdown_median": s["max_drawdown_median"]})
            except ValueError as e:
                rows.append({"value": v, "error": str(e)})
        out[k] = rows
    return {"label": "SIMULATED sensitivity analysis", "grids": out}
