"""Historical lows and possible bottom reversals: "IS THIS A POSSIBLE BOTTOM REVERSAL?"

A stock near its lows is NOT automatically an opportunity. We look for technical evidence that selling is ending
and for evidence that the business itself is improving, and we separate EARLY signs (divergences, exhaustion,
accumulation, failed breakdowns) from CONFIRMATION (higher lows, reclaimed averages, a bullish change of structure,
confirmed reversal patterns). A cheap-looking stock with deteriorating fundamentals and no confirmation is labelled a
potential value trap. We never claim to identify the exact bottom.

All technical inputs are causal (confirmed swing points need k bars after them)."""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import ScanSnapshot
from app.reliability import health, utcnow
from app.services import chart_analysis, intel_store, market
from app.services import indicators as ind

CLASSES = {
    "forming": "Possible reversal forming",
    "early": "Early reversal confirmation",
    "confirmed": "Confirmed technical recovery setup",
    "none": "No convincing reversal evidence",
    "value_trap": "Potential value trap",
}
BULL_PATTERNS = ("double_bottom", "inverse_head_and_shoulders", "inverse_head_shoulders", "falling_wedge", "triple_bottom",
                 "bullish_engulfing", "hammer", "morning_star", "false_breakdown")


def _n(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(v) or np.isinf(v) else v


def _pivots_low(lo: np.ndarray, k: int = 3) -> list[int]:
    return [i for i in range(k, len(lo) - k) if lo[i] == lo[i - k:i + k + 1].min()]


def lows_context(df: pd.DataFrame) -> dict[str, Any]:
    c, lo = df["close"], df["low"]
    price = float(c.iloc[-1])
    years = len(df) / 252
    out: dict[str, Any] = {"price": price, "history_years": round(years, 1)}
    for label, n in (("52w", 252), ("3y", 756), ("5y", 1260)):
        if len(df) >= min(n, 200):
            low = float(lo.tail(n).min())
            out[f"low_{label}"] = low
            out[f"dist_{label}"] = price / low - 1 if low > 0 else None
    low_all = float(lo.min())
    out["low_available_history"] = low_all
    out["dist_available_history"] = price / low_all - 1 if low_all > 0 else None
    out["available_history_note"] = (f"Lowest price in the {years:.1f} years of stored history (not necessarily the "
                                     "all-time low).")
    out["drawdown_from_52w_high"] = price / float(df["high"].tail(252).max()) - 1
    return out


def technical_evidence(df: pd.DataFrame) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    d = df.tail(400)
    c, h, lo, v = d["close"], d["high"], d["low"], d["volume"]
    rsi = ind.rsi(c)
    macd = ind.macd(c)
    sma20, sma50 = ind.sma(c, 20), ind.sma(c, 50)
    atr = ind.atr(d)
    early: list[dict[str, str]] = []
    confirm: list[dict[str, str]] = []
    bearish: list[str] = []
    required: list[str] = []
    piv = _pivots_low(lo.to_numpy(float))
    recent = [i for i in piv if i >= len(d) - 80]
    if len(recent) >= 2:
        a, b = recent[-2], recent[-1]
        if lo.iloc[b] < lo.iloc[a] and rsi.iloc[b] > rsi.iloc[a] + 2:
            early.append({"key": "rsi_divergence", "label": "Bullish RSI divergence",
                          "text": f"Price made a lower low ({lo.iloc[b]:.2f} < {lo.iloc[a]:.2f}) but RSI made a higher low "
                                  f"({rsi.iloc[b]:.0f} > {rsi.iloc[a]:.0f}): selling momentum is weakening."})
        if lo.iloc[b] < lo.iloc[a] and macd["hist"].iloc[b] > macd["hist"].iloc[a]:
            early.append({"key": "macd_divergence", "label": "Bullish MACD divergence",
                          "text": "Lower price low with a higher MACD histogram low: downside momentum is fading."})
    if len(recent) >= 3 and lo.iloc[recent[-1]] > lo.iloc[recent[-2]] > lo.iloc[recent[-3]]:
        confirm.append({"key": "higher_lows", "label": "Higher lows",
                        "text": f"Three rising swing lows ({lo.iloc[recent[-3]]:.2f} -> {lo.iloc[recent[-2]]:.2f} -> "
                                f"{lo.iloc[recent[-1]]:.2f}): buyers step in at higher prices."})
    elif len(recent) >= 2 and lo.iloc[recent[-1]] > lo.iloc[recent[-2]]:
        early.append({"key": "higher_low", "label": "First higher low",
                      "text": f"The latest swing low {lo.iloc[recent[-1]]:.2f} is above the previous {lo.iloc[recent[-2]]:.2f}."})
    avg_v = v.rolling(20).mean()
    decline60 = float(c.iloc[-1] / c.iloc[-61] - 1) if len(c) > 61 else 0.0
    for i in range(len(d) - 15, len(d)):
        rng = h.iloc[i] - lo.iloc[i]
        if avg_v.iloc[i - 1] and v.iloc[i] >= 2.5 * avg_v.iloc[i - 1] and rng > 0 and (c.iloc[i] - lo.iloc[i]) / rng >= 0.5 \
                and float(c.iloc[i] / c.iloc[max(0, i - 60)] - 1) <= -0.15:
            early.append({"key": "selling_exhaustion", "label": "Possible selling exhaustion",
                          "text": f"On {d.index[i].date()} volume was {v.iloc[i] / avg_v.iloc[i - 1]:.1f}x average after a "
                                  "large decline, yet the close was in the upper half of the day's range (capitulation)."})
            break
    obv = (np.sign(c.diff().fillna(0)) * v).cumsum()
    obv_ch = float(obv.iloc[-1] - obv.iloc[-21]) if len(obv) > 21 else 0.0
    px_ch20 = float(c.iloc[-1] / c.iloc[-21] - 1) if len(c) > 21 else 0.0
    upv = float(v.tail(20)[c.diff().tail(20) > 0].sum())
    dnv = float(v.tail(20)[c.diff().tail(20) < 0].sum())
    if obv_ch > 0 and px_ch20 <= 0.02 and dnv > 0 and upv / dnv > 1.2:
        early.append({"key": "accumulation", "label": "Volume accumulation",
                      "text": f"Up-day volume is {upv / dnv:.1f}x down-day volume over 20 sessions while price is flat or "
                              "lower: someone is absorbing the selling."})
    elif dnv > 0 and upv / dnv < 0.7:
        bearish.append(f"Down-day volume is {dnv / max(upv, 1):.1f}x up-day volume (distribution continues).")
    if len(d) > 75:
        prior_low = float(lo.iloc[-70:-10].min())
        recent_low = float(lo.iloc[-10:].min())
        if recent_low < prior_low and c.iloc[-1] > prior_low:
            early.append({"key": "failed_breakdown", "label": "Failed breakdown",
                          "text": f"Price broke below the prior low {prior_low:.2f} but closed back above it: sellers "
                                  "could not hold the breakdown."})
    s50 = _n(sma50.iloc[-1])
    if s50 and c.iloc[-1] > s50 and (c.iloc[-41:-1] < sma50.iloc[-41:-1]).sum() >= 20:
        confirm.append({"key": "reclaimed_sma50", "label": "Reclaimed the 50-day average",
                        "text": f"Close {c.iloc[-1]:.2f} back above the 50-day average {s50:.2f} after a long period below it."})
    elif s50 and c.iloc[-1] < s50:
        required.append(f"A close above the 50-day average ({s50:.2f}).")
    s20 = _n(sma20.iloc[-1])
    if s20 and c.iloc[-1] > s20 and sma20.iloc[-1] > sma20.iloc[-6]:
        early.append({"key": "sma20_turn", "label": "Short-term trend turning up",
                      "text": f"Price above a rising 20-day average ({s20:.2f})."})
    try:
        ca = chart_analysis.analyze(d, "1d")
    except Exception as e:  # noqa: BLE001
        health.failure("reversal:chart", e, kind="job")
        ca = {}
    recent_t = int(d.index[-30].timestamp()) if len(d) > 30 else 0
    brks = [b for b in ((ca.get("structure") or {}).get("breaks") or []) if (b.get("t") or 0) >= recent_t]
    if brks and str(brks[-1].get("type")).upper() == "CHOCH" and brks[-1].get("direction") == "bullish":
        confirm.append({"key": "choch", "label": "Bullish change of character",
                        "text": brks[-1].get("explanation") or "Price broke above the last lower high."})
    pats = []
    seen: set[str] = set()
    for p in ca.get("patterns") or []:
        typ = str(p.get("type") or "").lower()
        if (p.get("bars_ago") if p.get("bars_ago") is not None else 999) > 30 or typ in seen:
            continue
        if p.get("bias") == "bullish" and any(k in typ for k in BULL_PATTERNS):
            seen.add(typ)
            pats.append({"type": p.get("name") or typ, "status": p.get("status"), "bars_ago": p.get("bars_ago"),
                         "category": p.get("category"), "explanation": p.get("explanation")})
            item = {"key": typ, "label": p.get("name") or typ, "text": p.get("explanation") or p.get("confirmation") or ""}
            if p.get("status") == "confirmed" and p.get("category") == "chart":
                confirm.append(item)
            elif p.get("status") not in ("failed", "invalidated"):
                early.append(item)  # candlestick patterns and unconfirmed chart patterns are early signs only
        elif p.get("bias") == "bearish" and p.get("status") == "confirmed" and typ not in seen:
            seen.add(typ)
            bearish.append(f"Confirmed bearish pattern: {p.get('name') or typ} ({p.get('bars_ago')} bars ago).")
    if decline60 < -0.2:
        bearish.append(f"Price fell {decline60:.0%} over 60 sessions: the downtrend is still strong.")
    if (ca.get("structure") or {}).get("trend") in ("downtrend", "bearish"):
        bearish.append("Swing structure still shows lower highs and lower lows.")
    last_hi_piv = [i for i in range(3, len(d) - 3) if h.iloc[i] == h.iloc[i - 3:i + 4].max()]
    if last_hi_piv:
        lh = float(h.iloc[last_hi_piv[-1]])
        if c.iloc[-1] < lh:
            required.append(f"A break above the last swing high ({lh:.2f}) to confirm a change in structure.")
    if not any(x["key"] in ("higher_lows",) for x in confirm):
        required.append("A higher low that holds above the recent low.")
    if not any(x["key"] in ("accumulation",) for x in early):
        required.append("Volume expanding on up days (accumulation).")
    vol = chart_analysis.volume_analysis(d, "1d") if len(d) > 30 else {}
    return {"early": early, "confirmations": confirm, "bearish": bearish, "confirmation_required": required,
            "patterns": pats, "volume": {"up_down_volume_ratio_20d": upv / dnv if dnv else None, "obv_change_20d": obv_ch,
                                         "rvol": _n(v.iloc[-1] / avg_v.iloc[-2]) if avg_v.iloc[-2] else None,
                                         "profile": {k: vol.get(k) for k in ("poc", "value_area_low", "value_area_high")}
                                         if isinstance(vol, dict) else None},
            "rsi": _n(rsi.iloc[-1]), "atr": _n(atr.iloc[-1]), "sma50": s50, "sma20": s20}


def classify(lows: dict[str, Any], tech: dict[str, Any], fundamentals: dict[str, Any] | None) -> dict[str, Any]:
    near = min((x for x in (lows.get("dist_52w"), lows.get("dist_3y"), lows.get("dist_5y")) if x is not None), default=None)
    near_low = near is not None and near <= 0.15
    fcls: str = (fundamentals or {}).get("classification") or ""
    weak = fcls in ("structurally_weak", "financially_distressed", "deteriorating")
    good = fcls in ("improving", "stable", "temporarily_struggling")
    n_early, n_conf = len(tech["early"]), len(tech["confirmations"])
    if weak and n_conf < 2:
        key = "value_trap"
        why = (f"The business is {fcls.replace('_', ' ')} and the technical recovery is not confirmed: a low price may "
               "simply reflect a weaker company.")
    elif n_conf >= 2 and not weak and any(x["key"] in ("higher_lows", "reclaimed_sma50", "choch") for x in tech["confirmations"]):
        key = "confirmed"
        why = f"{n_conf} confirmation signals agree and the fundamentals do not contradict a recovery."
    elif n_conf >= 1 or n_early >= 2:
        key = "early"
        why = f"{n_conf} confirmation and {n_early} early signal(s): a recovery may be starting but is not confirmed."
    elif n_early == 1:
        key = "forming"
        why = "One early sign of selling pressure fading; nothing confirms it yet."
    else:
        key = "none"
        why = "No technical evidence that the decline is ending."
    if fundamentals is None:
        why += " Company fundamentals were not available, so the value-trap check could not be completed."
    elif good and key in ("early", "confirmed"):
        why += f" Fundamentals: {fcls.replace('_', ' ')}."
    return {"key": key, "label": CLASSES[key], "why": why, "near_historical_low": near_low,
            "closest_low_distance": near,
            "disclaimer": "This is not a claim that the bottom is in. Reversal signals frequently fail; wait for the "
                          "listed confirmations and size any simulated trade for the stop."}


def evaluate(df: pd.DataFrame, fundamentals: dict[str, Any] | None = None,
             developments: dict[str, Any] | None = None) -> dict[str, Any]:
    lows = lows_context(df)
    tech = technical_evidence(df)
    cls = classify(lows, tech, fundamentals)
    bull = [x["text"] for x in tech["early"] + tech["confirmations"]]
    bear = list(tech["bearish"])
    if fundamentals and fundamentals.get("available"):
        for s in fundamentals.get("signals", []):
            if s["status"] == "positive":
                bull.append(f"Fundamentals - {s['name']}: {s['text']}")
            elif s["status"] == "negative":
                bear.append(f"Fundamentals - {s['name']}: {s['text']}")
    if developments:
        for f in (developments.get("filed") or [])[:3]:
            if f.get("item") in ("1.01", "2.01"):
                bull.append(f"Company development: {f['title']} ({f['date']}, SEC filing).")
    return {"lows": lows, "technical": tech, "conclusion": cls, "bullish_evidence": bull, "bearish_evidence": bear,
            "horizon": "swing", "data": "Daily bars (delayed); fundamentals from SEC filings."}


async def analyze(symbol: str, with_fundamentals: bool = True) -> dict[str, Any]:
    df = market.load_candles(symbol, "1d")
    if len(df) < 250:
        await market.sync_equity_candles(symbol, "1d")
        df = market.load_candles(symbol, "1d")
    if len(df) < 120:
        return {"symbol": symbol, "available": False, "reason": f"Only {len(df)} daily bars available."}
    fund = dev = val = None
    if with_fundamentals:
        from app.services import company_research

        try:
            r = await company_research.research(symbol)
            fund, dev, val = r.get("financial_health"), r.get("developments"), r.get("valuation")
        except Exception as e:  # noqa: BLE001
            health.failure("reversal:research", e, kind="job", symbol=symbol)
    out = await asyncio.to_thread(evaluate, df, fund, dev)
    out.update(symbol=symbol, available=True, valuation={k: (val or {}).get(k) for k in ("label", "label_text", "score")}
               if val else None, financial_condition={k: (fund or {}).get(k) for k in ("classification", "why", "score")}
               if fund else None)
    return out


def _candidates(limit: int) -> list[tuple[str, float]]:
    with session_scope() as s:
        rows = s.scalars(select(ScanSnapshot).where(ScanSnapshot.error.is_(None))).all()
        out = []
        for r in rows:
            m = r.metrics or {}
            lo, px, dv = m.get("low_52w"), m.get("price"), m.get("avg_dollar_volume_20") or 0
            if lo and px and lo > 0 and px >= 3 and dv >= 5e6:
                d = px / lo - 1
                if d <= 0.15:
                    out.append((r.symbol, d))
    return sorted(out, key=lambda x: x[1])[:limit]


async def scan(limit: int = 30, research_top: int = 6, force: bool = False) -> dict[str, Any]:
    if not force:
        hit = intel_store.latest("reversal_scan", max_age_s=6 * 3600)
        if hit:
            return hit
    cands = _candidates(limit)
    results = []
    for sym, _d in cands:
        try:
            df = market.load_candles(sym, "1d")
            if len(df) < 120:
                continue
            r = await asyncio.to_thread(evaluate, df)
            r["symbol"] = sym
            results.append(r)
        except Exception as e:  # noqa: BLE001
            health.failure("reversal:scan", e, kind="job", symbol=sym)
    rank = {"confirmed": 4, "early": 3, "forming": 2, "none": 1, "value_trap": 0}
    results.sort(key=lambda r: (rank[r["conclusion"]["key"]], len(r["technical"]["confirmations"]),
                                len(r["technical"]["early"])), reverse=True)
    for r in results[:research_top]:
        try:
            full = await analyze(r["symbol"])
            if full.get("available"):
                r.update(full)
        except Exception as e:  # noqa: BLE001
            health.failure("reversal:scan", e, kind="job", symbol=r["symbol"])
    results.sort(key=lambda r: (rank[r["conclusion"]["key"]], len(r["technical"]["confirmations"])), reverse=True)
    out = {"generated_at": utcnow().isoformat(), "candidates_checked": len(cands), "results": results,
           "method": "Stocks from the scanner within 15% of their 52-week low (price >= $3, >= $5M average daily "
                     "dollar volume), ranked by reversal evidence. The top names also get the company research check "
                     "(financial health, developments) so value traps can be identified.",
           "counts": {k: sum(1 for r in results if r["conclusion"]["key"] == k) for k in CLASSES}}
    intel_store.save("reversal_scan", out)
    return intel_store.latest("reversal_scan") or out
