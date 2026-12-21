"""Market regime detection: BULL, BEAR, SIDEWAYS, HIGH VOLATILITY, LOW VOLATILITY or MARKET TRANSITION.

Inputs (all real): S&P 500 (SPY) and Nasdaq-100 (QQQ) daily bars, VIX and VIX3M, breadth (equal-weight vs
cap-weight S&P 500 and the share of scanned stocks above their 50/200-day averages), 11 SPDR sector ETFs, the 10-year
Treasury yield, and the official macro calendar. Every rule is written out in the response.

Strategy suitability is DATA-DRIVEN where possible: the tactics research stores out-of-sample trade results by the
VIX bucket and trend condition at entry, so we can show how each strategy family actually did in conditions like
today's - and say "not enough evidence" when the sample is small. It never assumes a strategy works everywhere."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select

from app.db import session_scope
from app.models import StrategyResult, StrategyRun
from app.reliability import health
from app.services import events, indicators, intel_store, market, vix
from app.services import strategies as st

SECTORS = {"XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Health Care", "XLY": "Consumer Discretionary",
           "XLP": "Consumer Staples", "XLI": "Industrials", "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real Estate",
           "XLC": "Communication Services"}
REGIMES = {
    "bull": ("BULL MARKET", "The broader market is trending upward."),
    "bear": ("BEAR MARKET", "The broader market is trending downward."),
    "sideways": ("SIDEWAYS MARKET", "The market is moving without a clear direction."),
    "high_vol": ("HIGH VOLATILITY MARKET", "Unusually large and rapid price movements."),
    "low_vol": ("LOW VOLATILITY MARKET", "Limited price movement and weaker trading opportunities."),
    "transition": ("MARKET TRANSITION", "The market may be changing from one regime to another."),
}
ADAPT = {
    "bull": "Prioritise confirmed trend-continuation setups (pullbacks that resume); keep normal position sizes.",
    "bear": "Be much more selective with bullish trades: require stronger confirmation, smaller size, or wait.",
    "sideways": "Prioritise well-defined support/resistance setups; breakouts fail more often.",
    "high_vol": "Increase caution: wider stops mean smaller positions; slippage and gaps are larger.",
    "low_vol": "Avoid forcing trades: small ranges leave little room between stop and target after costs.",
    "transition": "Reduce size and wait for the new direction to confirm; signals conflict more often.",
}


def _n(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(v) or np.isinf(v) else v


def trend_state(c: pd.Series) -> dict[str, Any]:
    s50, s200 = indicators.sma(c, 50), indicators.sma(c, 200)
    last, a50, a200 = float(c.iloc[-1]), float(s50.iloc[-1]), float(s200.iloc[-1])
    slope50 = float(s50.iloc[-1] / s50.iloc[-21] - 1) if len(s50.dropna()) > 21 else 0.0
    above200 = (c > s200)
    cross200_recent = bool((above200.iloc[-10:] != above200.iloc[-11:-1].to_numpy()).any())
    golden = (s50 > s200)
    cross50_200_recent = bool((golden.iloc[-20:] != golden.iloc[-21:-1].to_numpy()).any())
    if last > a50 > a200 and slope50 > 0:
        label = "bull"
    elif last < a50 < a200 and slope50 < 0:
        label = "bear"
    else:
        label = "mixed"
    return {"close": last, "sma50": a50, "sma200": a200, "sma50_slope_20d": slope50, "label": label,
            "above_sma200": last > a200, "recent_sma200_cross": cross200_recent,
            "recent_golden_death_cross": cross50_200_recent, "ret_20d": float(c.iloc[-1] / c.iloc[-21] - 1),
            "ret_60d": float(c.iloc[-1] / c.iloc[-61] - 1)}


def classify(spy: dict[str, Any], qqq: dict[str, Any] | None, vix_now: float | None, rv_pct: float | None,
             breadth50: float | None) -> dict[str, Any]:
    reasons: list[str] = []
    high = (vix_now is not None and vix_now >= 25) or (rv_pct is not None and rv_pct >= 0.85)
    low = (vix_now is not None and vix_now <= 14) and (rv_pct is None or rv_pct <= 0.30)
    transition = spy["recent_sma200_cross"] or spy["recent_golden_death_cross"] or (
        qqq is not None and qqq["label"] != spy["label"] and "mixed" not in (qqq["label"], spy["label"]))
    trend = spy["label"]
    if qqq is not None and trend != "mixed" and qqq["label"] == "mixed":
        reasons.append(f"Nasdaq-100 does not confirm the S&P 500 {trend} trend.")
    if high:
        primary = "high_vol"
        reasons.append(f"VIX {vix_now:.1f}" + (f", S&P 500 20-day realised volatility in the {rv_pct:.0%} percentile of "
                                               "the last 5 years" if rv_pct is not None else "") + ".")
    elif transition:
        primary = "transition"
        if spy["recent_sma200_cross"]:
            reasons.append("The S&P 500 crossed its 200-day average within the last 10 sessions.")
        if spy["recent_golden_death_cross"]:
            reasons.append("The 50-day average crossed the 200-day average within the last 20 sessions.")
        if qqq is not None and qqq["label"] != spy["label"]:
            reasons.append(f"S&P 500 reads '{spy['label']}' while the Nasdaq-100 reads '{qqq['label']}'.")
    elif trend == "bull":
        primary = "bull"
        reasons.append(f"S&P 500 {spy['close']:.2f} above its rising 50-day ({spy['sma50']:.2f}), which is above the "
                       f"200-day ({spy['sma200']:.2f}).")
    elif trend == "bear":
        primary = "bear"
        reasons.append(f"S&P 500 {spy['close']:.2f} below its falling 50-day ({spy['sma50']:.2f}), which is below the "
                       f"200-day ({spy['sma200']:.2f}).")
    elif low:
        primary = "low_vol"
        reasons.append(f"VIX {vix_now:.1f} and low realised volatility with no clear trend.")
    else:
        primary = "sideways"
        reasons.append(f"Moving averages do not line up (price {spy['close']:.2f}, 50-day {spy['sma50']:.2f}, 200-day "
                       f"{spy['sma200']:.2f}).")
    if breadth50 is not None:
        reasons.append(f"{breadth50:.0%} of scanned stocks are above their 50-day average"
                       + (" (weak participation)." if breadth50 < 0.4 else " (broad participation)." if breadth50 > 0.6 else "."))
    secondary = {"trend": trend, "volatility": "high" if high else "low" if low else "normal"}
    return {"key": primary, "label": REGIMES[primary][0], "description": REGIMES[primary][1], "reasons": reasons,
            "secondary": secondary, "adaptation": ADAPT[primary],
            "long_bias": "favourable" if primary == "bull" else "unfavourable" if primary in ("bear", "high_vol") else "neutral"}


def strategy_suitability(vix_bucket: str | None, direction: str, intraday: bool = False) -> list[dict[str, Any]]:
    """Expectancy of each strategy family's LONG setups (daily, stocks/ETFs) in the current VIX bucket and direction."""
    with session_scope() as s:
        rid = s.scalar(select(func.max(StrategyRun.id)).where(StrategyRun.status == "done"))
        if rid is None:
            return []
        rows = s.scalars(select(StrategyResult).where(StrategyResult.run_id == rid, StrategyResult.asset_class != "crypto",
                                                      StrategyResult.timeframe.in_(("15m", "1h") if intraday else ("1d",)),
                                                      StrategyResult.side == "long")).all()
        data = [(r.strategy, r.payload) for r in rows]
    fam: dict[str, dict[str, list[tuple[float, int]]]] = defaultdict(lambda: defaultdict(list))
    for key, p in data:
        strat = st.BY_KEY.get(key)
        if not strat:
            continue
        cond = (p or {}).get("conditions") or {}
        for dim, want in (("vix", vix_bucket), ("direction", direction)):
            for v in cond.get(dim, []):
                if want and v.get("value") == want and v.get("expectancy") is not None and v.get("n", 0) > 0:
                    fam[strat.category][dim].append((float(v["expectancy"]), int(v["n"])))
        o = (p or {}).get("oos") or {}
        if o.get("expectancy") is not None and o.get("n"):
            fam[strat.category]["all"].append((float(o["expectancy"]), int(o["n"])))
    out = []
    for cat, dims in fam.items():
        def w(xs: list[tuple[float, int]]) -> tuple[float | None, int]:
            n = sum(k for _, k in xs)
            return ((sum(e * k for e, k in xs) / n) if n else None, n)
        e_vix, n_vix = w(dims.get("vix", []))
        e_dir, n_dir = w(dims.get("direction", []))
        e_all, n_all = w(dims.get("all", []))
        evid = [(e, n) for e, n in ((e_vix, n_vix), (e_dir, n_dir)) if e is not None and n >= 30]
        if not evid or e_all is None:
            verdict, why = "insufficient evidence", "Fewer than 30 tested trades in conditions like today's."
        else:
            avg = sum(e * n for e, n in evid) / sum(n for _, n in evid)
            if avg <= 0:
                verdict = "unfavourable"
            elif e_all > 0 and avg >= e_all:
                verdict = "favourable"
            elif e_all > 0 and avg < 0.5 * e_all:
                verdict = "unfavourable"
            else:
                verdict = "neutral"
            why = (f"Average net return per trade {avg:+.2%} in today's conditions ({sum(n for _, n in evid)} trades) "
                   f"vs {e_all:+.2%} across all conditions.")
        out.append({"family": cat, "verdict": verdict, "why": why,
                    "in_vix_bucket": {"bucket": vix_bucket, "expectancy": e_vix, "trades": n_vix},
                    "in_direction": {"direction": direction, "expectancy": e_dir, "trades": n_dir},
                    "overall": {"expectancy": e_all, "trades": n_all}})
    return sorted(out, key=lambda r: r["family"])


async def _sectors() -> list[dict[str, Any]]:
    out = []
    for sym, name in SECTORS.items():
        try:
            df = await vix._series(sym, "1d", "1y", 3600)
        except Exception as e:  # noqa: BLE001
            health.failure("feed:sector_etf", e, kind="feed", symbol=sym)
            continue
        c = df["close"]
        if len(c) < 60:
            continue
        s50 = indicators.sma(c, 50)
        out.append({"symbol": sym, "sector": name, "ret_20d": _n(c.iloc[-1] / c.iloc[-21] - 1),
                    "ret_60d": _n(c.iloc[-1] / c.iloc[-61] - 1), "above_sma50": bool(c.iloc[-1] > s50.iloc[-1])})
    return sorted(out, key=lambda r: -(r["ret_20d"] or 0))


async def detect(force: bool = False) -> dict[str, Any]:
    if not force:
        hit = intel_store.latest("market_regime", max_age_s=3600)
        if hit:
            return hit
    spy_df = market.load_candles("SPY", "1d")
    if len(spy_df) < 260:
        await market.sync_equity_candles("SPY", "1d")
        spy_df = market.load_candles("SPY", "1d")
    qqq_df = market.load_candles("QQQ", "1d")
    spy = trend_state(spy_df["close"])
    qqq = trend_state(qqq_df["close"]) if len(qqq_df) >= 260 else None
    vix_now = vix3m = None
    try:
        vq = await market.equity_quote("^VIX")
        vix_now = float(vq["price"])
    except market.NoDataError:
        vdf = market.load_candles("^VIX", "1d")
        vix_now = float(vdf["close"].iloc[-1]) if len(vdf) else None
    try:
        v3 = await vix._series("^VIX3M", "1d", "3mo", 1800)
        vix3m = float(v3["close"].iloc[-1])
    except Exception:  # noqa: BLE001
        vix3m = None
    r = np.log(spy_df["close"]).diff()
    rv20 = r.rolling(20).std() * np.sqrt(252)
    rv_pct = _n((rv20.tail(1260) < rv20.iloc[-1]).mean())
    try:
        rsp = await vix._series("RSP", "1d", "6mo", 3600)
        br = vix.breadth(rsp["close"], spy_df["close"].tail(130))
    except Exception:  # noqa: BLE001
        br = vix.breadth(None, None)
    try:
        tnx = await vix._series("^TNX", "1d", "6mo", 3600)
        rates = {"ten_year": _n(tnx["close"].iloc[-1]), "change_20d_pts": _n(tnx["close"].iloc[-1] - tnx["close"].iloc[-21]),
                 "note": "Rising long yields pressure growth-stock valuations; falling yields usually ease them."}
    except Exception:  # noqa: BLE001
        rates = None
    sectors = await _sectors()
    reg = classify(spy, qqq, vix_now, rv_pct, br.get("pct_above_sma50"))
    vb = None if vix_now is None else ("VIX < 16" if vix_now < 16 else "VIX 16-20" if vix_now < 20 else "VIX 20-25" if vix_now < 25 else "VIX > 25")
    direction = "bullish" if spy["above_sma200"] else "bearish"
    suit = await asyncio.to_thread(strategy_suitability, vb, direction)
    suit_intraday = await asyncio.to_thread(strategy_suitability, vb, direction, True)
    macro = [e for e in events.macro_events(7) if e.get("importance") == "high"]
    out = {
        "regime": reg, "spy": spy, "qqq": qqq,
        "volatility": {"vix": vix_now, "vix3m": vix3m, "term_ratio": (vix_now / vix3m) if vix_now and vix3m else None,
                       "spy_realized_vol_20d": _n(rv20.iloc[-1]), "realized_vol_percentile_5y": rv_pct,
                       "vix_bucket": vb},
        "breadth": br, "rates": rates, "sectors": sectors,
        "sector_summary": {"leaders": [s["sector"] for s in sectors[:3]], "laggards": [s["sector"] for s in sectors[-3:]],
                           "pct_above_sma50": (sum(s["above_sma50"] for s in sectors) / len(sectors)) if sectors else None},
        "macro_next_7d": macro,
        "strategy_suitability": suit, "strategy_suitability_intraday": suit_intraday,
        "suitability_note": ("Long setups only, from the tactics research (stocks and ETFs). Daily results include the "
                             "general upward drift of stocks over 2016-2026, so 'favourable' means better than the "
                             "family's own average, not guaranteed profit. Condition breakdowns use all tested trades."),
        "data_quality": "Daily bars (delayed); VIX quote delayed; breadth from the scanner sample.",
        "method": "Trend: S&P 500 vs its 50/200-day averages and the 20-day slope of the 50-day, confirmed by the "
                  "Nasdaq-100. High volatility: VIX >= 25 or realised volatility >= 85th percentile of 5 years. Low "
                  "volatility: VIX <= 14 and realised volatility <= 30th percentile. Transition: a 200-day cross in the "
                  "last 10 sessions, a 50/200-day cross in the last 20, or the two indices disagreeing.",
    }
    intel_store.save("market_regime", out)
    return intel_store.latest("market_regime") or out
