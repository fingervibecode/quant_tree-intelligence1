"""AI Opportunity Score (0-100), recommendation class, "Why buy this stock right now?" and the final
"Is this a smart opportunity right now?" assessment.

The score is a transparent weighted blend of component scores (each 0-100) computed from real data:
technical setup (patterns + structure + averages), momentum, relative valuation (SEC-based, vs the company's own
history), fundamentals, volume confirmation, news & catalysts, risk/reward and overall market conditions (VIX
buy-environment). Missing components are dropped and the remaining weights are renormalized; completeness is reported.

It is a rules-based ranking of how attractive the setup looks now - NOT a probability of profit. A rising price alone
does not raise the score: extended moves (RSI > 75, far above the 20-day average, +25% in a month) are penalized, and a
stock that is expensive versus its own history is labeled 'potentially overvalued' however strong its trend."""

from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import AnalysisSnapshot, ScanSnapshot, UniverseSymbol
from app.reliability import as_utc, health, utcnow

WEIGHTS = {"technical": 18, "momentum": 10, "valuation": 15, "fundamentals": 10, "volume": 7, "news": 8,
           "risk_reward": 15, "market": 12}
LABELS = {
    "technical": "Technical setup", "momentum": "Momentum", "valuation": "Relative valuation",
    "fundamentals": "Fundamentals", "volume": "Volume confirmation", "news": "News & catalysts",
    "risk_reward": "Risk / reward", "market": "Market conditions (VIX environment)",
}
CLASSES = {
    "strong": "Strong buying opportunity", "moderate": "Moderate opportunity", "neutral": "Neutral",
    "overvalued": "Potentially overvalued", "high_risk": "High-risk opportunity", "avoid": "Avoid for now",
}
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
CACHE_S = 900.0


def _clip(x: float) -> float:
    return float(max(0.0, min(100.0, x)))


def _factor(sc: dict[str, Any], name: str) -> float | None:
    f = next((f for f in sc.get("factors", []) if f["name"] == name), None)
    return None if f is None or f.get("sub_score") is None else float(f["sub_score"])


def components(x: dict[str, Any]) -> dict[str, dict[str, Any]]:
    m, sc, chart = x["metrics"], x["score"], x.get("chart") or {}
    price, s20, s50, s200 = m["price"], m.get("sma20"), m.get("sma50"), m.get("sma200")
    out: dict[str, dict[str, Any]] = {}

    # Technical setup: pattern interpretation + moving-average structure (not raw price change)
    interp = ((chart.get("pattern_analysis") or {}).get("interpretation") or {})
    pat = 50 + 50 * float(interp.get("net", 0.0))
    if s50 and s200:
        ma = 100 if price > s50 > s200 else 70 if price > s200 else 40 if price > s50 else 15
        ma_txt = ("above rising 50- and 200-day averages" if ma == 100 else "above the 200-day but not in full alignment"
                  if ma == 70 else "above the 50-day but below the 200-day average" if ma == 40
                  else "below both the 50- and 200-day averages")
    else:
        ma, ma_txt = 50, "not enough history for the 200-day average"
    tech = 0.5 * pat + 0.5 * ma
    pulled_back = bool(s20 and m.get("atr14") and s50 and price > s50 and abs(price - s20) <= 1.0 * m["atr14"])
    if pulled_back and ma >= 70:
        tech += 8
    out["technical"] = {"value": _clip(tech), "detail": f"Chart reading '{interp.get('label', 'n/a').replace('_', ' ')}' "
                        f"(pattern sub-score {pat:.0f}); price is {ma_txt}"
                        + ("; price is near its 20-day average in an uptrend (a pullback entry, not a chase)."
                           if pulled_back and ma >= 70 else ".")}
    mo = _factor(sc, "momentum")
    if mo is not None:
        out["momentum"] = {"value": _clip(mo * 100), "detail": f"20-day return {m.get('ret_20d', 0):+.1%}, 60-day "
                                                               f"{(m.get('ret_60d') or 0):+.1%}."}
    val = x.get("valuation") or {}
    if val.get("available") and val.get("score") is not None:
        out["valuation"] = {"value": _clip(100 - val["score"]),
                            "detail": f"Valuation gauge {val['score']:.0f}/100 ({val['label_text'].lower()}) versus its own "
                                      "history; cheaper scores higher."}
    f = ((x.get("fundamentals") or {}).get("metrics")) or {}

    def fv(k: str) -> float | None:
        v = f.get(k)
        return v.get("value") if isinstance(v, dict) else None

    parts, notes = [], []
    g = fv("revenue_growth_yoy")
    if g is not None:
        parts.append(_clip(50 + g * 200))
        notes.append(f"revenue growth {g:+.0%}")
    nm = fv("net_margin_ttm")
    if nm is not None:
        parts.append(_clip(50 + nm * 250))
        notes.append(f"net margin {nm:.0%}")
    fcf = fv("free_cash_flow_ttm")
    if fcf is not None:
        parts.append(75.0 if fcf > 0 else 20.0)
        notes.append("positive free cash flow" if fcf > 0 else "negative free cash flow")
    if parts:
        out["fundamentals"] = {"value": float(np.mean(parts)), "detail": "SEC-reported " + ", ".join(notes) + "."}
    vo = _factor(sc, "volume")
    if vo is not None:
        out["volume"] = {"value": _clip(vo * 100), "detail": f"Relative volume {m.get('rvol') or 0:.2f}x its 20-day average "
                                                             f"on a {m.get('ret_1d', 0):+.1%} day."}
    news, tone = x.get("news") or [], x.get("tone")
    if len(news) >= 2 and tone is not None:
        nv = 50 + tone * 60 + min(10, len(news) * 2)
        out["news"] = {"value": _clip(nv), "detail": f"{len(news)} recent headlines with average tone {tone:+.2f} "
                                                     "(lexicon tone; not a price signal)."}
    lv = x.get("levels") or {}
    rr = lv.get("risk_reward_t1")
    if rr is not None:
        stop_pct = (price - lv["stop"]) / price if lv.get("stop") else 0
        v = 20 + min(rr, 3.5) * 22 - (15 if stop_pct > 0.12 else 0)
        out["risk_reward"] = {"value": _clip(v), "detail": f"{rr:.1f}R to the first target with the stop "
                                                          f"{stop_pct:.1%} below price."}
    env = x.get("environment") or {}
    if env.get("score") is not None:
        out["market"] = {"value": _clip(50 + 12.5 * env["score"]),
                         "detail": f"{env['assessment_text']} (net {env['score']:+.2f}); outlook {env['outlook']}."}
    for k, c in out.items():
        c.update(key=k, label=LABELS[k], weight=WEIGHTS[k], topic=f"score_{k}")
    return out


def extension(m: dict[str, Any]) -> list[str]:
    flags = []
    if (m.get("rsi14") or 0) > 75:
        flags.append(f"RSI {m['rsi14']:.0f} is overbought (> 75).")
    if m.get("sma20") and m.get("atr14") and m["price"] > m["sma20"] + 3 * m["atr14"]:
        flags.append(f"Price is {(m['price'] - m['sma20']) / m['atr14']:.1f} ATR above its 20-day average.")
    if (m.get("ret_20d") or 0) > 0.25:
        flags.append(f"Up {m['ret_20d']:.0%} in 20 sessions.")
    return flags


def evaluate(x: dict[str, Any]) -> dict[str, Any]:
    """Pure scoring + classification from already-fetched inputs (see assess())."""
    m = x["metrics"]
    comps = components(x)
    wsum = sum(c["weight"] for c in comps.values())
    raw = sum(c["value"] * c["weight"] for c in comps.values()) / wsum if wsum else 0.0
    ext = extension(m)
    score = _clip(raw - 8 * min(len(ext), 2))
    for c in comps.values():
        c["contribution"] = round(c["value"] * c["weight"] / wsum, 2) if wsum else 0
    val = x.get("valuation") or {}
    env = x.get("environment") or {}
    chart = x.get("chart") or {}
    interp = ((chart.get("pattern_analysis") or {}).get("interpretation") or {})
    lv = x.get("levels") or {}
    rr = lv.get("risk_reward_t1") or 0
    risk_flags = []
    if (m.get("vol_20d_ann") or 0) > 0.6:
        risk_flags.append(f"High volatility ({m['vol_20d_ann']:.0%} annualized).")
    if env.get("assessment") in ("elevated_risk", "unfavorable"):
        risk_flags.append(f"Market environment: {env['assessment_text'].lower()}.")
    if rr and rr < 1.5:
        risk_flags.append(f"Risk/reward to the first target is only {rr:.1f}R.")
    for r in val.get("fundamental_risks") or []:
        risk_flags.append(r)
    bearish_trend = bool(m.get("sma200") and m["price"] < m["sma200"] and interp.get("label", "").endswith("bearish"))
    vscore = val.get("score") if val.get("available") else None
    if score < 45 or bearish_trend:
        cls = "avoid"
    elif vscore is not None and vscore >= 80 and score < 78:
        cls = "overvalued"
    elif risk_flags and score >= 55:
        cls = "high_risk"
    elif score >= 70 and rr >= 2 and not ext:
        cls = "strong"
    elif score >= 58:
        cls = "moderate"
    else:
        cls = "neutral"
    reasons_cls = {
        "avoid": f"Score {score:.0f}" + (" is below 45" if score < 45 else "") + ("; " if bearish_trend else "")
                 + ("price is below its 200-day average with a bearish chart reading" if bearish_trend else "") + ".",
        "overvalued": f"Valuation gauge {vscore}/100: expensive versus its own history; the setup does not offset that.",
        "high_risk": "Attractive features, but with material risk flags: " + " ".join(risk_flags[:3]),
        "strong": f"Score {score:.0f} with {rr:.1f}R to the first target and no overextension.",
        "moderate": f"Score {score:.0f}: more positives than negatives, but not a high-conviction setup.",
        "neutral": f"Score {score:.0f}: no clear edge right now.",
    }
    completeness = wsum / sum(WEIGHTS.values())
    return {"score": round(score, 1), "raw_score": round(raw, 1), "class": cls, "class_text": CLASSES[cls],
            "class_reason": reasons_cls[cls].strip(), "components": sorted(comps.values(), key=lambda c: -c["weight"]),
            "missing_components": [LABELS[k] for k in WEIGHTS if k not in comps], "completeness": round(completeness, 2),
            "extension_flags": ext, "risk_flags": risk_flags,
            "disclaimer": "The opportunity score is a rules-based ranking (0-100), not a probability of profit."}


def why_now(x: dict[str, Any], ev: dict[str, Any]) -> list[dict[str, Any]]:
    m, val, env = x["metrics"], x.get("valuation") or {}, x.get("environment") or {}
    chart = x.get("chart") or {}
    pa = chart.get("pattern_analysis") or {}
    interp = pa.get("interpretation") or {}
    pats = [p for p in chart.get("patterns") or [] if p["status"] in ("confirmed", "developing", "awaiting_confirmation")]
    bull = [p for p in pats if p["bias"] == "bullish"][:3]
    bear = [p for p in pats if p["bias"] == "bearish"][:3]
    lv = x.get("levels") or {}
    comps = {c["key"]: c for c in ev["components"]}
    price = m["price"]
    top = sorted(ev["components"], key=lambda c: -(c["value"] - 50) * c["weight"])[:3]
    q: list[dict[str, Any]] = []

    def add(n: int, question: str, kind: str, answer: list[str], topic: str | None = None) -> None:
        q.append({"n": n, "question": question, "kind": kind, "answer": [a for a in answer if a], "topic": topic})

    add(1, "Why is this stock interesting RIGHT NOW?", "interpretation",
        [f"{c['label']}: {c['detail']}" for c in top if c["value"] >= 55]
        or ["Nothing stands out strongly right now: no component scores clearly above neutral."], "opportunity_score")
    entry = []
    if lv.get("entry_low"):
        entry.append(f"Suggested entry area {lv['entry_low']:.2f}-{lv['entry_high']:.2f} sits near support / within "
                     "0.75 ATR of the last close, so the distance to the stop stays small.")
    if comps.get("valuation") and comps["valuation"]["value"] >= 60:
        entry.append("Multiples are below the company's own historical norm.")
    if ev["extension_flags"]:
        entry.append("However, the price is extended: " + " ".join(ev["extension_flags"]))
    add(2, "What makes the current price attractive?", "estimate",
        entry or ["The current price is not especially attractive on the measured criteria."], "entry_zone")
    if val.get("available"):
        add(3, "Is it relatively cheap or expensive versus its historical valuation?", "fact",
            [f"{val['label_text']} (gauge {val['score']:.0f}/100).", *(val.get("explanation") or [])[:2],
             *(val.get("justification") or [])[:1]], "valuation_gauge")
    else:
        add(3, "Is it relatively cheap or expensive versus its historical valuation?", "unavailable",
            [val.get("reason") or "Valuation data is insufficient for this company."], "valuation_gauge")
    add(4, "Is there a bullish technical setup?", "fact" if bull else "interpretation",
        [f"Chart reading: {interp.get('label', 'n/a').replace('_', ' ')}. {interp.get('summary', '')}",
         *(f"{p['name']} ({p['status'].replace('_', ' ')}, confidence {p['confidence']}): {p['explanation']}" for p in bull),
         interp.get("conflict") or ""], "chart_pattern")
    fund = (x.get("fundamentals") or {})
    if comps.get("fundamentals"):
        add(5, "Are there positive fundamental factors?", "fact", [comps["fundamentals"]["detail"],
                                                                   *(val.get("fundamental_risks") or [])])
    else:
        add(5, "Are there positive fundamental factors?", "unavailable",
            [fund.get("reason") or "SEC fundamentals are not available for this symbol (ETF, index or foreign filer)."])
    cat = x.get("catalyst") or {}
    news = [n for n in (x.get("news") or []) if n.get("story_type") != "opinion"][:3]
    add(6, "Is there an upcoming catalyst?", cat.get("kind", "unavailable"),
        [cat.get("text") or "No scheduled catalyst could be determined from available data.",
         *(f"Recent: {n['headline']} ({n['source']})" for n in news)], "catalyst")
    add(7, "What could make this opportunity fail?", "interpretation",
        [*(f"{p['name']} ({p['status'].replace('_', ' ')}): {p['explanation']}" for p in bear[:2]), *ev["risk_flags"][:4],
         "A broad market sell-off: individual setups rarely survive a falling market."
         if env.get("assessment") not in ("attractive",) else ""], "risk")
    add(8, "What would invalidate the buying thesis?", "estimate",
        [f"A daily close below {lv['stop']:.2f} (stop level, {(lv['stop'] / price - 1):+.1%})." if lv.get("stop") else "",
         f"A close below the 50-day average ({m['sma50']:.2f})." if m.get("sma50") else "",
         *[f"{p['name']} invalidates below {p['invalidation']:.2f}." for p in bull if p.get("invalidation")][:2]],
        "stop_loss")
    rd = x.get("return_distribution") or {}
    ud = []
    if lv.get("target_1") and lv.get("stop"):
        ud.append(f"Upside to target 1 {lv['target_1']:.2f} ({lv['target_1'] / price - 1:+.1%}), target 2 "
                  f"{lv['target_2']:.2f} ({lv['target_2'] / price - 1:+.1%}); downside to the stop {lv['stop']:.2f} "
                  f"({lv['stop'] / price - 1:+.1%}).")
    if rd:
        ud.append(f"For context, this stock's 20-day returns over the last {rd['years']} years ranged from {rd['p10']:+.1%} "
                  f"(10th percentile) to {rd['p90']:+.1%} (90th percentile). History, not a forecast.")
    add(9, "What is the potential upside and downside?", "estimate", ud or ["Levels unavailable."], "risk_reward")
    rk = x.get("rank") or {}
    add(10, "Is this a good opportunity compared with other stocks?", "fact" if rk else "unavailable",
        [f"Its rules score ranks above {rk['pct']:.0%} of {rk['n']} recently scanned stocks." if rk else
         "Not enough scanned stocks to compare yet.",
         f"Opportunity class: {ev['class_text']}."], "opportunity_score")
    return q


def final_assessment(x: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any]:
    m, val, env = x["metrics"], x.get("valuation") or {}, x.get("environment") or {}
    chart = x.get("chart") or {}
    interp = ((chart.get("pattern_analysis") or {}).get("interpretation") or {})
    liq = chart.get("liquidity") or {}
    tg = liq.get("targets") or {}
    lv = x.get("levels") or {}
    comps = {c["key"]: c["value"] for c in ev["components"]}
    label = interp.get("label", "neutral")
    direction = "bullish" if "bullish" in label else "bearish" if "bearish" in label else "neutral"
    st = np.mean([comps.get(k, 50) for k in ("technical", "momentum", "volume", "market", "risk_reward")])
    lt = [comps[k] for k in ("valuation", "fundamentals") if k in comps]
    lt_trend = 70 if m.get("sma200") and m["price"] > m["sma200"] else 35
    ltv = float(np.mean(lt + [lt_trend])) if lt else None

    def verdict(v: float | None) -> str:
        if v is None:
            return "insufficient data"
        return "favorable" if v >= 62 else "unfavorable" if v < 45 else "mixed"

    supporting = [f"{p['name']} ({p['status'].replace('_', ' ')})" for p in chart.get("patterns") or []
                  if p["bias"] == direction and p["status"] != "failed"][:4]
    liq_txt = []
    if tg.get("best_above"):
        a = tg["best_above"]
        liq_txt.append(f"Buy-side liquidity above: {a['label']} at {a['level']:.2f} ({a['distance_pct']:+.1%}).")
    if tg.get("best_below"):
        b = tg["best_below"]
        liq_txt.append(f"Sell-side liquidity below: {b['label']} at {b['level']:.2f} ({b['distance_pct']:+.1%}).")
    confirm = [p["confirmation"] for p in chart.get("patterns") or []
               if p["status"] in ("developing", "awaiting_confirmation") and p["bias"] == "bullish"][:2]
    res = m.get("resistance") or []
    if res:
        confirm.append(f"A daily close above resistance {res[0]:.2f}.")
    if env.get("assessment") in ("elevated_risk", "unfavorable"):
        confirm.append("Stabilization of the market environment (VIX falling, S&P 500 back above its 50-day average).")
    overall = {"strong": "Yes - an attractive setup on most measured criteria.",
               "moderate": "Possibly - more positives than negatives, but conviction is moderate.",
               "neutral": "Not clearly - no measurable edge right now.",
               "overvalued": "Not on valuation grounds - the stock is expensive versus its own history.",
               "high_risk": "Only for a high risk tolerance - attractive features with material risks.",
               "avoid": "No - conditions argue against a new position right now."}[ev["class"]]
    reasons = [f"{c['label']} {c['value']:.0f}/100: {c['detail']}" for c in
               sorted(ev["components"], key=lambda c: -abs(c["value"] - 50) * c["weight"])[:4]]
    return {
        "overall": overall, "class": ev["class"], "class_text": ev["class_text"], "score": ev["score"],
        "direction": direction, "main_reasons": reasons, "supporting_patterns": supporting or ["None confirmed"],
        "liquidity": liq_txt or ["No untapped liquidity levels nearby."],
        "relative_valuation": f"{val['label_text']} (gauge {val['score']:.0f}/100)" if val.get("available")
        else "Unavailable: " + (val.get("reason") or "insufficient data"),
        "entry_area": f"{lv['entry_low']:.2f} - {lv['entry_high']:.2f}" if lv.get("entry_low") else None,
        "invalidation": lv.get("stop"),
        "risk_reward": f"{lv['risk_reward_t1']:.1f}R to target 1 ({lv['target_1']:.2f}), stop {lv['stop']:.2f}"
        if lv.get("risk_reward_t1") else None,
        "main_risks": ev["risk_flags"][:5] or ["No specific risk flags beyond normal market risk."],
        "confirmation_needed": confirm or ["No specific confirmation pending; manage risk at the stop level."],
        "short_term": {"verdict": verdict(float(st)), "score": round(float(st), 1),
                       "basis": "Technical setup, momentum, volume, market environment and risk/reward (days to weeks)."},
        "long_term": {"verdict": verdict(ltv), "score": None if ltv is None else round(ltv, 1),
                      "basis": "Relative valuation, fundamentals and the 200-day trend (months to years)."},
        "horizon_note": "A good short-term trade and a good long-term investment are different questions: a stock can "
                        "have a strong chart and an expensive valuation, or the reverse.",
    }


def return_distribution(df: pd.DataFrame) -> dict[str, Any] | None:
    c = df["close"].dropna()
    if len(c) < 260:
        return None
    r = (c.shift(-20) / c - 1).dropna()
    return {"p10": float(r.quantile(0.1)), "p50": float(r.quantile(0.5)), "p90": float(r.quantile(0.9)),
            "years": round(len(c) / 252, 1)}


def scanner_rank(score01: float | None) -> dict[str, Any] | None:
    if score01 is None:
        return None
    since = utcnow() - timedelta(days=4)
    with session_scope() as s:
        xs = [float(v) for v in s.scalars(select(ScanSnapshot.score).where(ScanSnapshot.scanned_at >= since,
                                                                           ScanSnapshot.score.is_not(None))).all()
              if v is not None]
    if len(xs) < 30:
        return None
    return {"pct": float(np.mean([v < score01 for v in xs])), "n": len(xs)}


async def catalyst(symbol: str, cik: int | None) -> dict[str, Any]:
    from app.providers.stocks import days_ago, finnhub

    if finnhub.enabled:
        try:
            items = await finnhub.earnings_calendar(days_ago(0), days_ago(-60), symbol=symbol)
            if items:
                e = sorted(items, key=lambda i: i.get("date") or "")[0]
                return {"kind": "fact", "date": e.get("date"),
                        "text": f"Earnings scheduled {e.get('date')} (Finnhub calendar). Earnings can move the stock sharply "
                                "either way: size positions with that in mind."}
        except Exception as ex:  # noqa: BLE001
            health.failure("feed:finnhub", ex, kind="feed", symbol=symbol)
    if cik:
        from app.providers.fundamentals import _headers as sec_headers
        from app.providers.http import fetch
        from app.services.scanner import SEC_SUBMISSIONS

        try:
            d = await fetch("sec", SEC_SUBMISSIONS.format(cik=cik), headers=sec_headers(), cache_ttl=24 * 3600)
            rec = d.get("filings", {}).get("recent", {})
            dates = [dt for f, dt in zip(rec.get("form", []), rec.get("filingDate", []), strict=False)
                     if f in ("10-Q", "10-K")]
            if dates:
                last = date.fromisoformat(max(dates))
                nxt = last + timedelta(days=91)
                days = (nxt - date.today()).days
                return {"kind": "estimate", "date": nxt.isoformat(),
                        "text": f"Next quarterly report estimated around {nxt.isoformat()} ({days:+d} days), from the usual "
                                f"~91-day filing cadence (last 10-Q/10-K filed {last.isoformat()}). An estimate, not an "
                                "announced date."}
        except Exception as ex:  # noqa: BLE001
            health.failure("feed:sec_submissions", ex, kind="feed", symbol=symbol)
    return {"kind": "unavailable", "text": "No earnings date available (configure QTI_FINNHUB_API_KEY for an earnings "
                                           "calendar)."}


async def assess(symbol: str, refresh: bool = False) -> dict[str, Any]:
    """Gather real inputs, score, explain, store a snapshot. Cached for 15 minutes per symbol."""
    from app.providers.fundamentals import fundamentals as sec_fundamentals
    from app.providers.stocks import normalize_symbol
    from app.services import chart_analysis, market, scanner, valuation, vix
    from app.services.agent import news_tone

    symbol = normalize_symbol(symbol)
    hit = _cache.get(symbol)
    if hit and not refresh and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]
    res = await scanner.scan_symbol(symbol)
    if res["score"] is None:
        raise ValueError(f"{symbol}: not enough daily history to assess ({res.get('error') or 'need ~210 bars'})")
    try:
        await scanner.enrich_sector(symbol)
    except Exception as e:  # noqa: BLE001
        health.failure("feed:sec_submissions", e, kind="feed", symbol=symbol)
    m, sc = res["metrics"], res["score"]
    warnings: list[str] = []
    df = market.load_candles(symbol, "1d", limit=1300)
    chart: dict[str, Any] = {}
    try:
        chart = chart_analysis.analyze(df.tail(400), "1d")
    except ValueError as e:
        warnings.append(f"Chart analysis unavailable: {e}")
    try:
        val = await valuation.relative_value(symbol)
    except Exception as e:  # noqa: BLE001
        val = {"available": False, "reason": f"Valuation data could not be loaded: {str(e)[:160]}",
               "label": "insufficient_data", "label_text": "Insufficient data"}
        warnings.append(val["reason"])
    try:
        env = (await vix.overview()).get("buy_environment") or {}
    except Exception as e:  # noqa: BLE001
        env = {}
        warnings.append(f"Market environment (VIX) unavailable: {str(e)[:120]}")
    tone, news = news_tone(symbol, hours=24 * 7)
    try:
        fund = await sec_fundamentals(symbol, m["price"])
    except Exception as e:  # noqa: BLE001
        fund = {"available": False, "reason": str(e)[:200]}
    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        info = {"name": u.name, "exchange": u.exchange, "sector": u.sector, "industry": u.sic_description,
                "market_cap": (u.shares_outstanding * m["price"]) if u.shares_outstanding else None} if u else {}
        cik = u.cik if u else None
    if not info.get("market_cap") and val.get("market_cap"):
        info["market_cap"] = val["market_cap"]
    base = scanner.build_analysis(symbol, m, sc, news, tone, fund, info)
    x = {"symbol": symbol, "metrics": m, "score": sc, "chart": chart, "valuation": val, "environment": env,
         "news": news, "tone": tone, "fundamentals": fund, "levels": base["levels"], "info": info,
         "catalyst": await catalyst(symbol, cik), "rank": scanner_rank(sc["score"]),
         "return_distribution": return_distribution(df)}
    ev = evaluate(x)
    if ev["completeness"] < 0.7:
        warnings.append(f"Only {ev['completeness']:.0%} of the score's inputs were available "
                        f"(missing: {', '.join(ev['missing_components'])}); treat the score with extra caution.")
    if len(df) < 260:
        warnings.append(f"Only {len(df)} daily bars stored: long-term context is limited.")
    out = {
        "symbol": symbol, "generated_at": utcnow().isoformat(), "as_of": m["as_of"], "price": m["price"],
        "company": info, "metrics": {k: m.get(k) for k in ("ret_1d", "ret_20d", "ret_60d", "ret_252d", "volume",
                                                           "avg_volume_20", "rvol", "rsi14", "sma20", "sma50", "sma200",
                                                           "atr14", "vol_20d_ann", "trend", "high_52w", "low_52w")},
        "evaluation": ev, "why_now": why_now(x, ev), "final": final_assessment(x, ev),
        "valuation": val, "environment": {k: env.get(k) for k in ("assessment", "assessment_text", "score", "outlook",
                                                                  "strategy", "why")} if env else None,
        "chart_summary": {"interpretation": (chart.get("pattern_analysis") or {}).get("interpretation"),
                          "patterns": (chart.get("patterns") or [])[:12],
                          "liquidity_targets": (chart.get("liquidity") or {}).get("targets"),
                          "structure": {k: v for k, v in (chart.get("structure") or {}).items() if k in ("trend", "explanation")}},
        "fundamentals": base["points"][2]["items"], "news": news[:6], "catalyst": x["catalyst"],
        "levels": base["levels"], "technical": base["points"][1]["items"], "ten_point": base,
        "data_quality": {"prices": "Yahoo Finance chart endpoint, delayed (~15 min); daily bars",
                         "fundamentals": "SEC EDGAR XBRL (reported figures)", "price_as_of": m["as_of"],
                         "warnings": warnings},
        "disclaimer": "Research analysis in a simulated environment, not investment advice. Scores are rules-based "
                      "rankings, not probabilities of profit. Nothing is bought automatically.",
    }
    with session_scope() as s:
        prev = s.scalars(select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == symbol)
                         .order_by(AnalysisSnapshot.created_at.desc()).limit(1)).first()
        unchanged = (prev is not None and prev.recommendation == ev["class"] and prev.score is not None
                     and abs(prev.score - ev["score"]) < 1.0
                     and (utcnow() - as_utc(prev.created_at)).total_seconds() < 3600)  # type: ignore[operator]
    if not unchanged:
        _store_snapshot(symbol, m, ev, val, env, chart)
    _cache[symbol] = (time.monotonic(), out)
    return out


def _store_snapshot(symbol: str, m: dict[str, Any], ev: dict[str, Any], val: dict[str, Any],
                    env: dict[str, Any] | None, chart: dict[str, Any]) -> None:
    """Preserve the analysis history: a snapshot when the class or score changes, or at most hourly otherwise."""
    with session_scope() as s:
        s.add(AnalysisSnapshot(symbol=symbol, price=m["price"], score=ev["score"], recommendation=ev["class"],
                               valuation_label=val.get("label"),
                               summary={"class_text": ev["class_text"], "components": {c["key"]: round(c["value"], 1)
                                                                                      for c in ev["components"]},
                                        "valuation_score": val.get("score"), "environment": (env or {}).get("assessment"),
                                        "chart": ((chart.get("pattern_analysis") or {}).get("interpretation") or {}).get("label")}))


def compact(a: dict[str, Any]) -> dict[str, Any]:
    """What is stored with an opportunity / watchlist entry (drops bulky chart series)."""
    val = {k: v for k, v in (a.get("valuation") or {}).items() if k != "chart"}
    return {**{k: v for k, v in a.items() if k not in ("ten_point", "valuation")}, "valuation": val}


def history(symbol: str, limit: int = 100) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == symbol)
                         .order_by(AnalysisSnapshot.created_at.desc()).limit(limit)).all()
        return [{"created_at": as_utc(r.created_at).isoformat(), "price": r.price, "score": r.score,  # type: ignore[union-attr]
                 "recommendation": r.recommendation, "class_text": CLASSES.get(r.recommendation or "", r.recommendation),
                 "valuation_label": r.valuation_label, "summary": r.summary} for r in rows]
