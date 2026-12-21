"""Decision engine v2: quality gates for the paper-trading agent, and the historical test that justifies them.

Why this exists
---------------
The forensic review of the agent's real (simulated) trades showed that v1 bought any stock whose trend/momentum
score cleared 0.62: entries without volume confirmation, in a weak market (S&P 500 below its 50-day average, VIX
elevated), in trendless conditions (ADX < 20), and on stocks as cheap as $2. Exits were then triggered by a single
close below the 50-day average while the trade was slightly under water, which turned normal noise into realised
losses, and a break-even stop was set after only +1 ATR.

v2 keeps the v1 score but adds independent gates, each motivated by a documented failure, and changes the exits.
The gates were fixed BEFORE testing (no parameter search). They are tested on stored daily bars with costs, on a
design period and on a later hold-out period, and every configuration (v1, v1 + gates, v1 + new exits, v2) is
reported - including when the result is unfavourable.

Everything here is causal: features on bar t use bars <= t; entries fill at the next bar's open.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.services import indicators as ind

ENGINE_VERSION = "2.0"
COST_BPS_ONE_WAY = 7.0  # agent fee 2 bps + slippage 5 bps (same as the paper broker)
V1_MIN_SCORE = 0.62

# Gate key -> (label, why it exists). The keys are also stored as decision blockers.
GATES: dict[str, tuple[str, str]] = {
    "market_regime": ("Supportive market", "S&P 500 above its 50-day average and the 50-day above the 200-day. Losing "
                      "trades AAPL, AMZN, TM and WMT were all opened while the S&P 500 was below its 50-day average."),
    "liquidity": ("Liquid enough", "Price >= $5 and average daily dollar volume >= $20M. The largest loss (WIT, a ~$2 "
                  "stock) came from a thinly priced name where a few cents are a large percentage move."),
    "trend_strength": ("Real trend (ADX >= 20)", "Trend-following entries in trendless markets mostly get stopped out; "
                       "AAPL was bought with ADX 11."),
    "pullback_resume": ("Pullback, then recovery", "RSI dipped to 52 or lower within the last 5 sessions and today's "
                        "close is above yesterday's high: the stock pulled back and buyers are returning, instead of "
                        "buying after an extended run."),
    "volume_confirmation": ("Volume confirms", "Relative volume >= 1.0 on the entry day. 4 of 5 losing entries had "
                            "below-average volume."),
    "not_extended": ("Not overextended", "Close no more than 2 ATR above the 20-day average, so the stop is not "
                     "unreasonably far from fair support."),
}


@dataclass(frozen=True)
class ExitRules:
    name: str
    stop_atr: float = 2.0
    target_r: float = 2.0
    trail_trigger_atr: float = 1.0  # profit (in ATR) after which the trailing stop engages
    trail_atr: float = 2.5
    trend_exit: bool = True  # v1: exit on close < SMA50 with MACD < 0 while under water
    time_stop: int | None = None  # bars; exit if the trade has not reached +0.5R by then


EXITS_V1 = ExitRules("v1")
EXITS_V2 = ExitRules("v2", trail_trigger_atr=2.0, trend_exit=False, time_stop=30)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    h, lo, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -lo.diff()
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / n, adjust=False).mean()
    pdi = 100 * pd.Series(plus, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr
    mdi = 100 * pd.Series(minus, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


def features(df: pd.DataFrame) -> pd.DataFrame:
    c, v = df["close"], df["volume"]
    f = pd.DataFrame(index=df.index)
    f["open"], f["high"], f["low"], f["close"] = df["open"], df["high"], df["low"], c
    f["sma20"], f["sma50"], f["sma200"] = ind.sma(c, 20), ind.sma(c, 50), ind.sma(c, 200)
    f["rsi14"] = ind.rsi(c)
    f["macd_hist"] = ind.macd(c)["hist"]
    f["atr14"] = ind.atr(df)
    avg20 = v.shift(1).rolling(20, min_periods=20).mean()
    f["rvol"] = v / avg20
    f["ret1"], f["ret20"], f["ret60"] = c.pct_change(1), c.pct_change(20), c.pct_change(60)
    f["dv20"] = (c * v).rolling(20, min_periods=20).mean()
    f["high52"] = df["high"].rolling(252, min_periods=120).max()
    f["adx14"] = adx(df)
    f["rsi_min5"] = f["rsi14"].rolling(5, min_periods=5).min()
    f["prev_high"] = df["high"].shift(1)
    return f


def v1_score(f: pd.DataFrame) -> pd.Series:
    """Vectorised replica of signals.score (without news tone, which has no history)."""
    p, s50, s200 = f["close"], f["sma50"], f["sma200"]
    trend = 0.4 * (p > s50) + 0.4 * (s50 > s200) + 0.2 * (p > s200)
    mom = (0.5 + 0.5 * np.tanh(4 * (0.4 * f["ret20"] + 0.6 * f["ret60"]))).clip(0, 1)
    r = f["rsi14"]
    rsi = np.where((r >= 45) & (r <= 68), 1.0, np.where(((r > 68) & (r <= 75)) | ((r >= 38) & (r < 45)), 0.6, 0.2))
    macd = np.where(f["macd_hist"] > 0, 1.0, 0.2)
    vol = np.where((f["rvol"] >= 1.2) & (f["ret1"] > 0), 0.9, np.where((f["rvol"] >= 1.5) & (f["ret1"] < 0), 0.3, 0.6))
    ap = f["atr14"] / p
    volat = np.where(ap < 0.025, 1.0, np.where(ap < 0.04, 0.75, np.where(ap < 0.06, 0.4, 0.1)))
    dh = p / f["high52"] - 1
    prox = np.where(dh > -0.10, 1.0, np.where(dh > -0.25, 0.6, 0.3))
    s = 0.30 * trend + 0.25 * mom + 0.10 * rsi + 0.10 * macd + 0.10 * vol + 0.10 * volat + 0.05 * prox
    ok = f[["sma200", "ret60", "rsi14", "macd_hist", "rvol", "atr14", "high52"]].notna().all(axis=1)
    return pd.Series(np.where(ok, s, np.nan), index=f.index)


def spy_regime(spy: pd.DataFrame) -> pd.DataFrame:
    c = spy["close"]
    out = pd.DataFrame(index=spy.index)
    out["spy_close"], out["spy_sma50"], out["spy_sma200"] = c, ind.sma(c, 50), ind.sma(c, 200)
    out["spy_bull"] = (c > out["spy_sma50"]) & (out["spy_sma50"] > out["spy_sma200"])
    out["spy_risk_on"] = c > out["spy_sma200"]
    return out


def gate_frame(f: pd.DataFrame, spy: pd.DataFrame) -> pd.DataFrame:
    s = spy_regime(spy).reindex(f.index, method="ffill")
    g = pd.DataFrame(index=f.index)
    g["market_regime"] = s["spy_bull"].fillna(False).astype(bool)
    g["liquidity"] = (f["close"] >= 5) & (f["dv20"] >= 20e6)
    g["trend_strength"] = f["adx14"] >= 20
    g["pullback_resume"] = (f["rsi_min5"] <= 52) & (f["close"] > f["prev_high"])
    g["volume_confirmation"] = f["rvol"] >= 1.0
    g["not_extended"] = (f["close"] - f["sma20"]) <= 2 * f["atr14"]
    g["_spy_risk_on"] = s["spy_risk_on"].fillna(False).astype(bool)
    return g


def v1_entries(f: pd.DataFrame, g: pd.DataFrame) -> pd.Series:
    min_score = np.where(g["_spy_risk_on"], V1_MIN_SCORE, V1_MIN_SCORE + 0.05)
    return (v1_score(f) >= min_score) & (f["rsi14"] <= 78) & f["atr14"].notna()


def v2_entries(f: pd.DataFrame, g: pd.DataFrame) -> pd.Series:
    return v1_entries(f, g) & g[list(GATES)].all(axis=1)


# ------------------------------------------------------------------ live evaluation (used by the agent)
def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def live_gates(df: pd.DataFrame, spy: pd.DataFrame) -> dict[str, Any]:
    """Gate results on the last completed daily bar, with the measured values that decided them."""
    f = features(df)
    g = gate_frame(f, spy)
    last, gl = f.iloc[-1], g.iloc[-1]
    sp = spy_regime(spy).iloc[-1]
    values = {
        "market_regime": f"S&P 500 {_num(sp['spy_close']) or 0:.2f} vs 50-day {_num(sp['spy_sma50']) or 0:.2f} / 200-day "
                         f"{_num(sp['spy_sma200']) or 0:.2f}",
        "liquidity": f"price {_num(last['close']) or 0:.2f}, 20-day avg dollar volume ${(_num(last['dv20']) or 0) / 1e6:,.0f}M",
        "trend_strength": f"ADX {_num(last['adx14']) or 0:.0f}",
        "pullback_resume": f"lowest RSI in 5 sessions {_num(last['rsi_min5']) or 0:.0f}; close {_num(last['close']) or 0:.2f} "
                           f"vs previous high {_num(last['prev_high']) or 0:.2f}",
        "volume_confirmation": f"relative volume {_num(last['rvol']) or 0:.2f}x",
        "not_extended": f"{((_num(last['close']) or 0) - (_num(last['sma20']) or 0)) / (_num(last['atr14']) or 1):.1f} ATR "
                        "above the 20-day average",
    }
    checks = [{"key": k, "label": GATES[k][0], "passed": bool(gl[k]), "value": values[k], "why": GATES[k][1]}
              for k in GATES]
    failed = [c["key"] for c in checks if not c["passed"]]
    return {"engine_version": ENGINE_VERSION, "checks": checks, "failed": failed, "passed": not failed,
            "as_of": df.index[-1].isoformat()}


# ------------------------------------------------------------------ simulation
def simulate(f: pd.DataFrame, entries: pd.Series, rules: ExitRules, cost_bps: float = COST_BPS_ONE_WAY,
             max_hold: int = 120) -> list[dict[str, Any]]:
    o, h, lo, c = (f[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr, s50, mh = f["atr14"].to_numpy(float), f["sma50"].to_numpy(float), f["macd_hist"].to_numpy(float)
    sig = entries.fillna(False).to_numpy(bool)
    idx = f.index
    cost = cost_bps / 1e4
    trades: list[dict[str, Any]] = []
    i, n = 0, len(f)
    while i < n - 1:
        if not sig[i] or not np.isfinite(atr[i]) or atr[i] <= 0:
            i += 1
            continue
        e = i + 1
        entry = o[e] * (1 + cost)
        a = atr[i]
        stop0 = o[e] - rules.stop_atr * a
        target = o[e] + rules.target_r * rules.stop_atr * a
        risk = entry - stop0 * (1 - cost)
        stop, high_w = stop0, o[e]
        exit_px: float | None = None
        exit_i: int | None = None
        why = ""
        j = e
        while j < min(n, e + max_hold):
            if lo[j] <= stop:
                exit_px, exit_i, why = min(o[j], stop) if j > e else stop, j, "stop" if stop <= stop0 + 1e-12 else "trail"
                break
            if h[j] >= target:
                exit_px, exit_i, why = max(o[j], target) if j > e else target, j, "target"
                break
            high_w = max(high_w, h[j])
            if high_w >= o[e] + rules.trail_trigger_atr * a:
                stop = max(stop, o[e], high_w - rules.trail_atr * a)
            if j + 1 < n:
                if rules.trend_exit and c[j] < s50[j] and mh[j] < 0 and c[j] < o[e]:
                    exit_px, exit_i, why = o[j + 1], j + 1, "trend"
                    break
                if rules.time_stop and j - e + 1 >= rules.time_stop and c[j] < o[e] + 0.5 * (o[e] - stop0):
                    exit_px, exit_i, why = o[j + 1], j + 1, "time"
                    break
            j += 1
        if exit_px is None:
            exit_i = min(n - 1, e + max_hold - 1)
            exit_px, why = c[exit_i], "open_end" if exit_i == n - 1 else "max_hold"
            if exit_i == n - 1:
                break  # still open at the end of the data: not counted
        assert exit_px is not None and exit_i is not None
        net_exit = exit_px * (1 - cost)
        trades.append({"entry_date": idx[e], "exit_date": idx[exit_i], "r": (net_exit - entry) / risk if risk > 0 else 0.0,
                       "ret": net_exit / entry - 1, "bars": int(exit_i - e + 1), "exit": why,
                       "cost_r": (entry - o[e] + exit_px - net_exit) / risk if risk > 0 else 0.0})
        i = exit_i + 1  # one position per symbol at a time
    return trades


def stats(trades: list[dict[str, Any]], risk_per_trade: float = 0.005) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0, "reliability": "insufficient"}
    r = np.array([t["r"] for t in trades])
    wins, losses = r[r > 0], r[r <= 0]
    ordered = sorted(trades, key=lambda t: t["exit_date"])
    eq = np.cumprod([1 + risk_per_trade * t["r"] for t in ordered])
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
    dd = float((np.concatenate([[1.0], eq]) / peak - 1).min())
    monthly = pd.Series([t["r"] for t in ordered], index=pd.DatetimeIndex([t["exit_date"] for t in ordered])).resample("ME").sum()
    sharpe = float(monthly.mean() / monthly.std() * math.sqrt(12)) if len(monthly) > 2 and monthly.std() > 0 else None
    exits: dict[str, int] = {}
    for t in trades:
        exits[t["exit"]] = exits.get(t["exit"], 0) + 1
    gross_loss = float(-losses.sum())
    return {
        "n": n, "win_rate": float((r > 0).mean()),
        "expectancy_se": float(r.std(ddof=1) / math.sqrt(n)) if n > 1 else None, "avg_win_r": float(wins.mean()) if len(wins) else None,
        "avg_loss_r": float(losses.mean()) if len(losses) else None, "expectancy_r": float(r.mean()),
        "profit_factor": float(wins.sum() / gross_loss) if gross_loss > 0 else None,
        "max_drawdown": dd, "total_return_at_risk": float(eq[-1] - 1), "sharpe_monthly": sharpe,
        "avg_bars": float(np.mean([t["bars"] for t in trades])), "avg_cost_r": float(np.mean([t["cost_r"] for t in trades])),
        "exits": exits, "reliability": "insufficient" if n < 30 else "limited" if n < 100 else "adequate",
    }


CONFIGS: dict[str, tuple[str, str]] = {
    "v1": ("v1 (current rules)", "v1 entries + v1 exits"),
    "v1_gates": ("v1 entries + v2 gates", "only the new entry gates, old exits"),
    "v1_exits": ("v1 entries + v2 exits", "only the new exits, old entries"),
    "v2": ("v2 (gates + new exits)", "the full v2 engine"),
}


def run_backtest(frames: dict[str, pd.DataFrame], spy: pd.DataFrame, split: str = "2023-01-01") -> dict[str, Any]:
    """Every configuration on every symbol; trades split by ENTRY date into design (< split) and hold-out (>= split)."""
    split_ts = pd.Timestamp(split, tz="UTC")
    all_trades: dict[str, list[dict[str, Any]]] = {k: [] for k in CONFIGS}
    gate_pass: dict[str, list[float]] = {k: [] for k in GATES}
    regime_v1: dict[str, list[dict[str, Any]]] = {"bull": [], "not_bull": []}
    for sym, df in frames.items():
        if len(df) < 260:
            continue
        f = features(df)
        g = gate_frame(f, spy)
        e1, e2 = v1_entries(f, g), v2_entries(f, g)
        for k in GATES:
            sub = g.loc[e1, k]
            if len(sub):
                gate_pass[k].append(float(sub.mean()))
        bull = g["market_regime"]
        for key, ent, rules in (("v1", e1, EXITS_V1), ("v1_gates", e2, EXITS_V1), ("v1_exits", e1, EXITS_V2),
                                ("v2", e2, EXITS_V2)):
            ts = simulate(f, ent, rules)
            for t in ts:
                t["symbol"] = sym
                if key == "v1":
                    pos = f.index.searchsorted(t["entry_date"]) - 1
                    regime_v1["bull" if pos >= 0 and bool(bull.iloc[pos]) else "not_bull"].append(t)
            all_trades[key].extend(ts)
    out: dict[str, Any] = {"configs": {}, "split": split, "symbols": len(frames)}
    for key, (label, desc) in CONFIGS.items():
        ts = all_trades[key]
        design = [t for t in ts if t["entry_date"] < split_ts]
        hold = [t for t in ts if t["entry_date"] >= split_ts]
        out["configs"][key] = {"label": label, "description": desc, "all": stats(ts), "design": stats(design),
                               "holdout": stats(hold)}
    out["v1_by_market"] = {k: stats(v) for k, v in regime_v1.items()}
    out["gate_pass_rate_on_v1_signals"] = {k: float(np.mean(v)) if v else None for k, v in gate_pass.items()}
    out["verdict"] = verdict(out)
    return out


def verdict(bt: dict[str, Any]) -> dict[str, Any]:
    """Pre-registered rule: an alternative is accepted only if, on the HOLD-OUT period, it has at least 30 trades,
    higher expectancy AND a max drawdown no worse than v1. Each alternative is judged separately."""
    base = bt["configs"]["v1"]["holdout"]
    per: dict[str, Any] = {}
    for key in ("v1_gates", "v1_exits", "v2"):
        alt = bt["configs"][key]["holdout"]
        if alt.get("n", 0) < 30 or base.get("n", 0) < 30:
            per[key] = {"accepted": False, "reason": f"too few hold-out trades ({alt.get('n', 0)})"}
            continue
        d_exp = (alt["expectancy_r"] or 0) - (base["expectancy_r"] or 0)
        se = math.sqrt((alt.get("expectancy_se") or 0) ** 2 + (base.get("expectancy_se") or 0) ** 2)
        ok = d_exp > 0 and (alt["max_drawdown"] or 0) >= (base["max_drawdown"] or 0)
        per[key] = {
            "accepted": ok, "expectancy_diff_r": d_exp, "diff_se": se,
            "significant": bool(se and abs(d_exp) > 2 * se),
            "drawdown": alt["max_drawdown"], "v1_drawdown": base["max_drawdown"],
            "reason": (f"expectancy {alt['expectancy_r']:+.3f}R vs {base['expectancy_r']:+.3f}R (difference {d_exp:+.3f}R, "
                       f"standard error {se:.3f}R{' - within noise' if not (se and abs(d_exp) > 2 * se) else ''}); "
                       f"max drawdown {alt['max_drawdown']:.1%} vs {base['max_drawdown']:.1%}; {alt['n']} vs {base['n']} trades."),
        }
    return {"rule": "Hold-out only: >= 30 trades, higher expectancy and drawdown no worse than v1.", "per_config": per,
            "accepted": [k for k, v in per.items() if v["accepted"]]}
