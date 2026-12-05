"""Historical simulation of the research strategy on OUT-OF-SAMPLE walk-forward predictions.

No historical quotes exist for these research contracts, so the hypothetical market price is modeled as the
driftless random-walk fair value (the statistical baseline) plus a half-spread. The strategy takes at most one
position per settlement window when the ensemble's conservative edge over that price exceeds a threshold.
Everything is labeled HYPOTHETICAL; it measures whether the model adds information beyond the baseline after
costs, not achievable profits."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.ml import registry
from app.ml.crypto_engine import family
from app.services.quant import kalshi_fee


def run(asset: str, threshold: float = 0.03, half_spread: float = 0.01, stake: float = 100.0,
        min_tau: float = 10.0, version: str | None = None) -> dict[str, Any]:
    if not 0 <= threshold <= 0.5 or not 0 <= half_spread <= 0.2 or not 1 <= stake <= 1e6:
        raise ValueError("invalid parameters")
    if version is None:
        act = registry.active(family(asset))
        if act is None:
            raise ValueError(f"no trained model for {asset}")
        version = act["version"]
    b = registry.load_bundle(version)
    o = b["oos"]
    if "p_stat" not in o:
        raise ValueError("model version predates backtest support; retrain")
    df = pd.DataFrame({"t": pd.to_datetime(o["decision_time"], utc=True), "y": o["y"], "p": o["p"],
                       "p_stat": o["p_stat"], "win": o["window_start"], "tau": o["tau_min"], "regime": o["regime"]})
    df = df[df["tau"] >= min_tau].sort_values("t")
    trades = []
    for _, g in df.groupby("win", sort=True):
        for r in g.itertuples():
            yes_px = float(np.clip(r.p_stat + half_spread, 0.01, 0.99))
            no_px = float(np.clip(1 - r.p_stat + half_spread, 0.01, 0.99))
            yes_edge = r.p - yes_px - kalshi_fee(yes_px)
            no_edge = (1 - r.p) - no_px - kalshi_fee(no_px)
            side = "yes" if yes_edge >= no_edge else "no"
            edge, px = (yes_edge, yes_px) if side == "yes" else (no_edge, no_px)
            if edge > threshold:
                n = stake / (px + kalshi_fee(px))
                fee = kalshi_fee(px, n)
                win = (r.y == 1) if side == "yes" else (r.y == 0)
                pnl = (n if win else 0.0) - n * px - fee
                trades.append({"t": r.t.isoformat(), "side": side, "price": px, "p_model": float(r.p),
                               "p_baseline": float(r.p_stat), "edge": float(edge), "contracts": n, "fee": fee,
                               "win": bool(win), "pnl": pnl, "regime": r.regime})
                break  # at most one position per window
    if not trades:
        return {"label": "HYPOTHETICAL", "version": version, "trades": 0,
                "note": "No windows met the edge threshold after costs."}
    t = pd.DataFrame(trades)
    eq = t["pnl"].cumsum()
    dd = (eq.cummax() - eq).max()
    by_reg = t.groupby("regime").agg(trades=("pnl", "size"), pnl=("pnl", "sum"), win_rate=("win", "mean")).reset_index()
    # Bootstrap CI of mean pnl per trade (resampling trades).
    rng = np.random.default_rng(0)
    boots = [rng.choice(t["pnl"].to_numpy(), len(t)).mean() for _ in range(2000)]
    return {
        "label": ("HYPOTHETICAL backtest on out-of-sample predictions; market prices are MODELED "
                  "(random-walk fair value + spread), not historical quotes"),
        "version": version, "params": {"threshold": threshold, "half_spread": half_spread, "stake": stake, "min_tau": min_tau},
        "trades": len(t), "win_rate": float(t["win"].mean()), "total_pnl": float(t["pnl"].sum()),
        "mean_pnl_per_trade": float(t["pnl"].mean()),
        "mean_pnl_ci95": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
        "max_drawdown": float(dd), "total_fees": float(t["fee"].sum()),
        "equity_curve": [{"t": a, "pnl": float(b)} for a, b in zip(t["t"], eq, strict=True)],
        "by_regime": by_reg.to_dict("records"),
        "recent_trades": trades[-50:],
    }
