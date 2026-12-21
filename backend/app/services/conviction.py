"""Opportunity quality scoring (0-100, ten separate categories), HIGH-CONVICTION OPPORTUNITIES and the
LONG-TERM INVESTING research ranking.

The score measures how many independent kinds of evidence support an idea. It is NOT a probability of profit.
Hard caps stop one strong category from hiding a weak one: a strong chart on a financially weak company cannot score
high. A high-conviction opportunity needs a high score, enough data, support from at least three of four
independent evidence groups and no category in the red. Most days there may be none, and the page says so."""

from __future__ import annotations

import asyncio
from typing import Any

import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import HotPick, Opportunity, ValuationSnapshot, Watchlist
from app.reliability import health, utcnow
from app.services import company_research, intel_store, market, market_regime, reversal, signals
from app.services import decision_engine as de

ENGINE = "1.0"
NO_HC = "NO HIGH-CONVICTION OPPORTUNITY CURRENTLY IDENTIFIED."
CATEGORIES = {  # key -> (label, group)
    "company_quality": ("Company quality", "fundamental"),
    "financial_health": ("Financial health", "fundamental"),
    "relative_valuation": ("Relative valuation", "fundamental"),
    "management": ("Management quality", "corporate"),
    "developments": ("Corporate developments", "corporate"),
    "institutional": ("Institutional & insider activity", "corporate"),
    "technical": ("Technical setup", "technical"),
    "reversal": ("Reversal evidence", "technical"),
    "market": ("Market conditions", "context"),
    "risk_reward": ("Risk / reward", "context"),
}
WEIGHTS = {
    "long_term": {"company_quality": 0.16, "financial_health": 0.16, "relative_valuation": 0.16, "management": 0.08,
                  "developments": 0.08, "institutional": 0.08, "technical": 0.06, "reversal": 0.06, "market": 0.06,
                  "risk_reward": 0.10},
    "swing": {"company_quality": 0.08, "financial_health": 0.10, "relative_valuation": 0.08, "management": 0.05,
              "developments": 0.07, "institutional": 0.07, "technical": 0.20, "reversal": 0.08, "market": 0.12,
              "risk_reward": 0.15},
}
REGIME_SCORE = {"bull": 80, "sideways": 55, "low_vol": 50, "transition": 40, "high_vol": 30, "bear": 20}


def _clip(x: float) -> float:
    return max(0.0, min(100.0, x))


def risk_reward(df: pd.DataFrame) -> dict[str, Any] | None:
    if len(df) < 60:
        return None
    m = signals.metrics(df)
    px, atr = m["price"], m.get("atr14") or 0
    if not atr:
        return None
    sup = [s for s in m.get("support", []) if s < px]
    res = [r for r in m.get("resistance", []) if r > px]
    stop = max(sup[0] - 0.25 * atr, px - 3 * atr) if sup else px - 2 * atr
    stop = min(stop, px - 1 * atr)
    target = res[0] if res and res[0] - px >= 1.0 * atr else (res[1] if len(res) > 1 else px + 4 * atr)
    rr = (target - px) / (px - stop) if px > stop else None
    return {"price": px, "stop": stop, "target": target, "rr": rr, "atr": atr,
            "basis": ("Stop just below the nearest confirmed swing support (at least 1 ATR away); target at the next "
                      "swing resistance, or 4 ATR when no resistance is nearby." if sup else
                      "No support below: stop 2 ATR below price; target at the next resistance or 4 ATR.")}


def components(r: dict[str, Any], rev: dict[str, Any] | None, gates: dict[str, Any] | None, regime: dict[str, Any],
               rr: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    fh = r.get("financial_health") or {}
    fm = fh.get("metrics") or {}
    out: dict[str, dict[str, Any]] = {}

    def put(key: str, score: float | None, why: str, evidence: list[str] | None = None) -> None:
        out[key] = {"label": CATEGORIES[key][0], "group": CATEGORIES[key][1],
                    "score": None if score is None else round(_clip(score)), "why": why, "evidence": evidence or []}

    if fh.get("available"):
        q = 50.0
        ev = []
        if fm.get("net_margin") is not None:
            q += 20 if fm["net_margin"] > 0.15 else 8 if fm["net_margin"] > 0.05 else -20 if fm["net_margin"] < 0 else 0
            ev.append(f"Net margin {fm['net_margin']:.1%}")
        if fm.get("fcf_margin") is not None:
            q += 15 if fm["fcf_margin"] > 0.10 else 5 if fm["fcf_margin"] > 0 else -15
            ev.append(f"FCF margin {fm['fcf_margin']:.1%}")
        if fm.get("revenue_cagr_3y") is not None:
            q += 15 if fm["revenue_cagr_3y"] > 0.08 else 5 if fm["revenue_cagr_3y"] > 0.02 else -15 if fm["revenue_cagr_3y"] < 0 else 0
            ev.append(f"3-year revenue growth {fm['revenue_cagr_3y']:+.1%}/yr")
        put("company_quality", q, "Profitability, cash generation and multi-year growth.", ev)
        hs = float(fh.get("score") or 50)
        cls = fh.get("classification")
        hs += {"improving": 10, "structurally_weak": -35, "financially_distressed": -40, "deteriorating": -20,
               "temporarily_struggling": -5}.get(cls or "", 0)
        put("financial_health", hs, f"{(cls or 'unknown').replace('_', ' ').capitalize()}: {fh.get('why', '')}",
            [s["text"] for s in fh.get("signals", [])][:6])
    else:
        put("company_quality", None, "No SEC fundamentals (ETF, foreign or not enough history).")
        put("financial_health", None, "No SEC fundamentals.")
    v = r.get("valuation") or {}
    if v.get("available") is not False and v.get("score") is not None:
        put("relative_valuation", 100 - float(v["score"]), f"{v.get('label_text')}: valuation gauge {v['score']:.0f}/100 "
            "(0 = cheapest vs its own history and peers).")
    else:
        put("relative_valuation", None, v.get("reason") or "Valuation unavailable.")
    mg = r.get("management") or {}
    put("management", {"positive": 75, "neutral": 55, "uncertain": 40, "negative": 15}.get(mg.get("status", ""), None),
        mg.get("why", "Management data unavailable."), [f"{c['date']}: {c['title']}" for c in (mg.get("changes") or [])[:3]])
    dv = r.get("developments") or {}
    d_score = 50.0
    d_ev = []
    for f in dv.get("filed") or []:
        if (f.get("days_ago") or 999) > 365:
            continue
        if f.get("item") in ("1.01", "2.01"):
            d_score += 12
            d_ev.append(f"{f['date']}: {f['title']} (binding, material)")
        elif f.get("category") in ("dilution", "capital_raise") and f.get("materiality") == "material":
            d_score -= 12
            d_ev.append(f"{f['date']}: {f['title']} (possible dilution)")
        elif f.get("item") == "1.02":
            d_score -= 10
            d_ev.append(f"{f['date']}: {f['title']}")
    put("developments", d_score, dv.get("summary", "No corporate development data."), d_ev[:5])
    sm = r.get("smart_money") or {}
    put("institutional", {"positive": 75, "neutral": 50, "caution": 30}.get(sm.get("overall", ""), None),
        f"{(sm.get('insider') or {}).get('summary', '')} {(sm.get('institutional_trend') or {}).get('text', '')}".strip()
        or "No insider / holder data.")
    if gates:
        n_pass = sum(1 for c in gates["checks"] if c["passed"])
        put("technical", 100 * n_pass / len(gates["checks"]),
            f"{n_pass} of {len(gates['checks'])} decision-engine quality gates pass.",
            [f"{'PASS' if c['passed'] else 'FAIL'} {c['label']}: {c['value']}" for c in gates["checks"]])
    else:
        put("technical", None, "Not enough price history for the technical gates.")
    if rev and rev.get("conclusion", {}).get("near_historical_low"):
        k = rev["conclusion"]["key"]
        put("reversal", {"confirmed": 85, "early": 65, "forming": 50, "none": 35, "value_trap": 10}[k],
            f"{rev['conclusion']['label']}: {rev['conclusion']['why']}")
    else:
        put("reversal", None, "Not near historical lows: reversal analysis not applicable.")
    rk = (regime.get("regime") or {}).get("key")
    put("market", REGIME_SCORE.get(rk or "", None), f"{(regime.get('regime') or {}).get('label', 'Unknown regime')}: "
        f"{' '.join((regime.get('regime') or {}).get('reasons', [])[:2])}")
    if rr and rr.get("rr") is not None:
        x = rr["rr"]
        put("risk_reward", 90 if x >= 3 else 75 if x >= 2.5 else 65 if x >= 2 else 45 if x >= 1.5 else 25 if x >= 1 else 10,
            f"Potential reward {x:.1f}x the risk (stop {rr['stop']:.2f}, target {rr['target']:.2f}).", [rr["basis"]])
    else:
        put("risk_reward", None, "Risk/reward could not be computed.")
    return out


def total(comps: dict[str, dict[str, Any]], horizon: str) -> dict[str, Any]:
    w = WEIGHTS[horizon]
    known = {k: c for k, c in comps.items() if c["score"] is not None}
    wsum = sum(w[k] for k in known)
    raw = sum(w[k] * c["score"] for k, c in known.items()) / wsum if wsum else 0.0
    caps: list[str] = []
    score = raw

    def cap(limit: float, why: str) -> None:
        nonlocal score
        if score > limit:
            score = limit
            caps.append(why)

    fh = comps.get("financial_health", {}).get("score")
    if fh is not None and fh < 40:
        cap(55, f"Financial health {fh}/100 caps the total at 55: a good chart cannot compensate for a weak business.")
    rv = comps.get("relative_valuation", {}).get("score")
    if horizon == "long_term" and rv is not None and rv < 15:
        cap(65, "Valuation is near the most expensive end of its own history: capped at 65.")
    if comps.get("reversal", {}).get("score") == 10:
        cap(40, "Potential value trap: capped at 40.")
    mk = comps.get("market", {}).get("score")
    if horizon == "swing" and mk is not None and mk <= 30:
        cap(65, "Unfavourable market regime for new swing longs: capped at 65.")
    rrs = comps.get("risk_reward", {}).get("score")
    if rrs is not None and rrs <= 25:
        cap(50, "Reward is too small relative to the risk: capped at 50.")
    for k, c in comps.items():
        c["weight"] = w[k]
        c["contribution"] = round(w[k] * c["score"] / wsum, 1) if c["score"] is not None and wsum else None
    groups: dict[str, list[int]] = {}
    for c in known.values():
        groups.setdefault(c["group"], []).append(c["score"])
    supportive = [g for g, xs in groups.items() if sum(xs) / len(xs) >= 60]
    red = [c["label"] for c in known.values() if c["score"] <= 25]
    coverage = wsum
    hc = score >= 70 and coverage >= 0.7 and len(supportive) >= 3 and not red
    label = ("High conviction" if hc else "Interesting - needs confirmation" if score >= 60 and not red else
             "Watch" if score >= 45 else "Avoid / not attractive")
    return {"score": round(score), "raw_score": round(raw), "caps": caps, "coverage": round(coverage, 2),
            "supportive_groups": supportive, "red_flags": red, "high_conviction": hc, "label": label,
            "note": "Setup quality, not a probability of profit."}


def narrative(sym: str, r: dict[str, Any], comps: dict[str, dict[str, Any]], t: dict[str, Any], rr: dict[str, Any] | None,
              rev: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    strong = sorted([c for c in comps.values() if (c["score"] or 0) >= 65], key=lambda c: -(c["score"] or 0))
    weak = sorted([c for c in comps.values() if c["score"] is not None and c["score"] < 45], key=lambda c: c["score"])
    ev = (r.get("events") or {}).get("next_earnings")
    catalysts = []
    if ev:
        catalysts.append(f"Next earnings {ev['date']} ({ev['status']}, {ev['time']}).")
    for f in (r.get("developments") or {}).get("filed", [])[:3]:
        if f.get("item") in ("1.01", "2.01") and (f.get("days_ago") or 999) <= 365:
            catalysts.append(f"{f['title']} filed {f['date']}.")
    risks = [f"{c['label']}: {c['why']}" for c in weak[:4]] + list(t["caps"])
    if ev and 0 <= (ev.get("days_until") or 99) <= 10:
        risks.append(f"Earnings in {ev['days_until']} days: price can gap through any stop.")
    inval = []
    if rr:
        inval.append(f"A daily close below {rr['stop']:.2f} (the technical stop).")
    fh = r.get("financial_health") or {}
    if fh.get("available"):
        inval.append("Next quarterly filing shows falling revenue together with shrinking margins or negative free cash flow.")
    if rev and rev.get("technical", {}).get("confirmation_required"):
        inval.append("The listed reversal confirmations do not appear and price breaks the recent low.")
    gates_fail = [e for e in comps.get("technical", {}).get("evidence", []) if e.startswith("FAIL")]
    why_now = ([e.replace("PASS ", "") for e in comps.get("technical", {}).get("evidence", []) if e.startswith("PASS")][:3]
               if horizon == "swing" else [c["why"] for c in strong[:2]])
    return {"why_interesting": [f"{c['label']} ({c['score']}): {c['why']}" for c in strong[:4]] or
            ["No category stands out strongly."],
            "why_now": why_now or ["Nothing makes this moment specifically attractive."],
            "not_yet": gates_fail[:4], "catalysts": catalysts or ["No dated catalyst identified."],
            "risks": risks or ["No major risk flag in the measured data (risks always exist)."],
            "invalidation": inval}


async def evaluate(symbol: str, horizon: str = "swing", regime: dict[str, Any] | None = None,
                   refresh: bool = False) -> dict[str, Any]:
    regime = regime or await market_regime.detect()
    r = await company_research.research(symbol, refresh=refresh)
    df = market.load_candles(symbol, "1d")
    spy = market.load_candles("SPY", "1d")
    gates = de.live_gates(df, spy) if len(df) >= 260 and len(spy) >= 260 else None
    rev = await asyncio.to_thread(reversal.evaluate, df, r.get("financial_health"), r.get("developments")) if len(df) >= 120 else None
    rr = await asyncio.to_thread(risk_reward, df)
    comps = components(r, rev, gates, regime, rr)
    t = total(comps, horizon)
    out = {"symbol": symbol, "company": r.get("company"), "horizon": horizon, "price": r.get("price"),
           "components": comps, "total": t, "narrative": narrative(symbol, r, comps, t, rr, rev, horizon),
           "risk_reward": rr, "gates": gates,
           "reversal": {k: rev[k] for k in ("conclusion", "lows")} if rev else None,
           "research_summary": {
               "financial_health": {k: (r.get("financial_health") or {}).get(k) for k in ("classification", "why", "score", "metrics")},
               "valuation": {k: (r.get("valuation") or {}).get(k) for k in ("label_text", "score", "metrics", "growth")},
               "management": {k: (r.get("management") or {}).get(k) for k in ("status", "why")},
               "smart_money": {"overall": (r.get("smart_money") or {}).get("overall"),
                               "insider": ((r.get("smart_money") or {}).get("insider") or {}).get("summary"),
                               "institutional": ((r.get("smart_money") or {}).get("institutional_trend") or {}).get("text")},
               "developments": (r.get("developments") or {}).get("summary"),
               "news": [{"headline": n["headline"], "url": n["url"], "published_at": n["published_at"],
                         "importance": n["classification"]["importance"]} for n in (r.get("news") or [])[:5]],
               "next_earnings": (r.get("events") or {}).get("next_earnings")},
           "generated_at": utcnow().isoformat()}
    if horizon == "long_term":
        out["long_term"] = long_term_profile(r, comps, t)
    return out


def long_term_profile(r: dict[str, Any], comps: dict[str, dict[str, Any]], t: dict[str, Any]) -> dict[str, Any]:
    fh = r.get("financial_health") or {}
    fm = fh.get("metrics") or {}
    v = r.get("valuation") or {}
    vm = v.get("metrics") or {}

    def cur(k: str) -> float | None:
        return (vm.get(k) or {}).get("current")

    pe = cur("pe")
    eg = fm.get("earnings_growth_yoy")
    peg = pe / (eg * 100) if pe and eg and eg > 0 else None
    q = comps.get("company_quality", {}).get("score")
    h = comps.get("financial_health", {}).get("score")
    val = comps.get("relative_valuation", {}).get("score")
    cls = fh.get("classification")
    fcfy, ps = cur("fcf_yield"), cur("ps")
    # Cheap versus its OWN history is not enough: absolute multiples must also be reasonable before a stock is
    # called undervalued (a stock that fell from P/E 300 to P/E 140 is still expensive).
    abs_ok = ((pe is not None and 0 < pe <= 25) or (fcfy is not None and fcfy >= 0.04)) and (ps is None or ps <= 15) \
        and (peg is None or peg <= 1.5)
    abs_note = None
    extreme = (pe is not None and pe > 60) or (ps is not None and ps > 25)
    if cls in ("financially_distressed", "structurally_weak"):
        kind = "financially_distressed" if cls == "financially_distressed" else "potential_value_trap"
    elif q is not None and h is not None and q >= 60 and h >= 60:
        kind = ("undervalued_quality" if val is not None and val >= 60 and abs_ok else
                "overvalued" if val is not None and val < 25 else "fairly_valued_quality")
        if extreme and kind != "overvalued":
            kind = "overvalued"
            abs_note = ("Absolute multiples are extreme (P/E above 60 or price/sales above 25): classified as overvalued "
                        "even if it is cheaper than its own past.")
        elif val is not None and val >= 60 and not abs_ok:
            abs_note = ("Cheap relative to its own history, but absolute multiples (P/E, price/sales or free-cash-flow "
                        "yield) are still high, so it is not classified as undervalued.")
    elif val is not None and val >= 60 and cls == "deteriorating":
        kind = "potential_value_trap"
    elif val is not None and val < 25:
        kind = "overvalued"
    else:
        kind = "mixed"
    labels = {"undervalued_quality": "Undervalued quality company", "fairly_valued_quality": "Fairly valued quality company",
              "overvalued": "Overvalued company", "financially_distressed": "Financially distressed company",
              "potential_value_trap": "Potential value trap", "mixed": "Mixed evidence"}
    thesis = []
    if kind == "undervalued_quality":
        thesis.append("A profitable, financially sound business priced below its own historical valuation range.")
    if fm.get("revenue_cagr_3y") and fm["revenue_cagr_3y"] > 0.05:
        thesis.append(f"Revenue has compounded {fm['revenue_cagr_3y']:.1%} a year for three years.")
    if (fm.get("share_change_1y") or 0) < -0.01:
        thesis.append("The share count is falling (buybacks), raising each share's claim on profits.")
    if abs_note:
        thesis.append(abs_note)
    if not thesis:
        thesis.append("No clear long-term investment thesis from the measured evidence.")
    return {"classification": kind, "label": labels[kind],
            "valuation_metrics": {"pe_ttm": pe, "forward_pe": None, "peg_trailing": peg, "price_to_sales": cur("ps"),
                                  "price_to_book": cur("pb"), "ev_ebitda": cur("ev_ebitda"), "fcf_yield": cur("fcf_yield")},
            "valuation_vs_history": {k: {"label": m.get("label"), "percentile": m.get("percentile"), "current": m.get("current")}
                                     for k, m in vm.items()},
            "unavailable": {"forward_pe": "Needs analyst consensus estimates (not in SEC filings).",
                            "roic": "Not computed: invested capital needs balance-sheet items QTI does not yet extract reliably.",
                            "peg": "Trailing PEG uses last year's earnings growth, not forecasts."},
            "thesis": thesis, "label_basis": f"Quality {q}, health {h}, valuation vs history {val} (0-100); absolute "
            f"multiples {'reasonable' if abs_ok else 'high'} (undervalued needs P/E <= 25 or FCF yield >= 4%, P/S <= 15, "
            "PEG <= 1.5)."}


def _candidates(n: int) -> list[str]:
    syms: list[str] = []
    with session_scope() as s:
        syms += [w.symbol for w in s.scalars(select(Watchlist)).all()]
        syms += [o.symbol for o in s.scalars(select(Opportunity).where(Opportunity.status == "active")
                                             .order_by(Opportunity.score.desc()).limit(15)).all()]
        hp = s.scalars(select(HotPick).order_by(HotPick.created_at.desc()).limit(1)).first()
        if hp:
            syms += [p.get("symbol") for p in (hp.payload or {}).get("picks", []) if p.get("symbol")]
        syms += [v.symbol for v in s.scalars(select(ValuationSnapshot).where(ValuationSnapshot.score < 40)
                                             .order_by(ValuationSnapshot.score).limit(15)).all()]
    rs = intel_store.latest("reversal_scan") or {}
    syms += [r["symbol"] for r in (rs.get("results") or [])[:8] if r["conclusion"]["key"] in ("early", "confirmed")]
    seen: list[str] = []
    for x in syms:
        if x and x not in seen and not x.startswith("^") and "-" not in x and "=" not in x:
            seen.append(x)
    return seen[:n]


async def rank(horizon: str = "swing", n: int = 14, force: bool = False) -> dict[str, Any]:
    kind = f"conviction_{horizon}"
    if not force:
        hit = intel_store.latest(kind, max_age_s=6 * 3600)
        if hit:
            return hit
    regime = await market_regime.detect()
    items, errors = [], []
    for sym in _candidates(n):
        try:
            items.append(await evaluate(sym, horizon, regime))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{sym}: {e}"[:160])
            health.failure("conviction", e, kind="job", symbol=sym)
    items.sort(key=lambda x: x["total"]["score"], reverse=True)
    hc = [x for x in items if x["total"]["high_conviction"]]
    out = {"horizon": horizon, "generated_at": utcnow().isoformat(), "regime": regime.get("regime"),
           "high_conviction": hc, "ranked": items, "message": None if hc else NO_HC, "errors": errors,
           "rules": {"high_conviction": "score >= 70, data coverage >= 70%, at least 3 of 4 evidence groups supportive "
                                        "(fundamental, corporate, technical, context), and no category <= 25.",
                     "weights": WEIGHTS[horizon], "caps": ["financial health < 40 -> max 55", "value trap -> max 40",
                                                           "risk/reward < 1 -> max 50",
                                                           "swing: unfavourable regime -> max 65",
                                                           "long-term: valuation near historic high -> max 65"]},
           "universe": "Watchlist, active AI opportunities, the latest Top-3 picks, the cheapest stocks by valuation "
                       "history and early/confirmed reversal candidates (no forced daily pick)."}
    intel_store.save(kind, out, version=ENGINE)
    return intel_store.latest(kind) or out
