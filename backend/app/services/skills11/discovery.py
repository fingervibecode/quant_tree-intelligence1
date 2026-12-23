"""Asset discovery: runs the eleven skills (and QTI's research inputs) over stocks, ETFs and funds, combines them in
the consensus engine and ranks the results by category. Research / paper trading only: nothing is ever bought.
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import ScanSnapshot, UniverseSymbol, Watchlist
from app.reliability import health
from app.services import events, intel_store
from app.services.skills11 import analyst, consensus, funds, news_alerts, pelosi, performance, price_skills, risk_budget
from app.services.skills11 import timemachine as tm
from app.services.skills11.common import daily, finding, intraday_5m, meta, na, num, rsi_wilder, unavailable
from app.services.skills11.registry import SKILLS

VERSION = "11skill-1.0"
MAX_STOCKS = 36
CAP_BUCKETS = [("Large-cap", 10e9, math.inf), ("Mid-cap", 2e9, 10e9), ("Small-cap", 3e8, 2e9)]
NO_OPPORTUNITY = "NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED."


# ------------------------------------------------------------------ QTI research inputs (clearly labelled, not skills)
def qti_daytrading(o: dict[str, Any]) -> dict[str, Any]:
    st, liq = o.get("status"), (o.get("liquidity") or {}).get("status")
    if liq == "poor":
        return finding("qti_daytrading", stance="contradict", strength=0.8, summary="Poor liquidity - avoid day trading.",
                       critical="Poor liquidity for day trading.", data={"status": st})
    m = {"confirmed": ("support", 0.6), "potential": ("support", 0.35), "watch": ("neutral", 0.0),
         "no_trade": ("contradict", 0.25), "avoid": ("contradict", 0.5)}
    stance, s = m.get(st or "", ("neutral", 0.0))
    return finding("qti_daytrading", stance=stance, strength=s,
                   summary=f"QTI day-trading checklist: {o.get('status_label') or st} "
                           f"({o.get('setup_quality', {}).get('passed', '?')} checks passed)." if isinstance(o.get('setup_quality'), dict)
                   else f"QTI day-trading checklist: {o.get('status_label') or st}.",
                   points=[f"{c.get('label')}: {'pass' if c.get('pass') else 'fail'}" for c in (o.get("checks") or [])[:11]
                           if isinstance(c, dict)], data={"status": st}, source="QTI day-trading engine")


def qti_regime(reg: dict[str, Any] | None, horizon: str, bondish: bool = False) -> dict[str, Any]:
    if not reg:
        return unavailable("qti_regime", "Market regime not available.")
    r = reg.get("regime") or {}
    key, label = r.get("key"), r.get("label", "")
    if bondish:
        return finding("qti_regime", stance="context", summary=f"{label}: equity regime, context only for a bond fund.")
    if horizon == "day":
        lb = r.get("long_bias")
        stance, s = ("contradict", 0.4) if lb == "unfavourable" else ("support", 0.3) if lb == "favourable" else ("neutral", 0.0)
    else:
        stance, s = {"bear": ("contradict", 0.4), "bull": ("support", 0.25), "high_vol": ("contradict", 0.15)}.get(
            key or "", ("neutral", 0.0))
    return finding("qti_regime", stance=stance, strength=s, summary=f"{label}. {r.get('adaptation', '')}".strip(),
                   points=r.get("reasons", []), source="QTI market regime", reliability="high")


def qti_health(sym: str) -> dict[str, Any]:
    cr = intel_store.latest("company_research", sym, max_age_s=5 * 86400)
    fh = (cr or {}).get("financial_health") or {}
    if not fh.get("available"):
        return unavailable("qti_health", "QTI company research not run recently for this stock.", ["QTI financial health"])
    cls = fh["classification"]
    stance, s = {"improving": ("support", 0.45), "stable": ("support", 0.15), "temporarily_struggling": ("neutral", 0.0),
                 "deteriorating": ("contradict", 0.4), "financially_distressed": ("contradict", 0.7),
                 "structurally_weak": ("contradict", 0.8)}.get(cls, ("neutral", 0.0))
    return finding("qti_health", stance=stance, strength=s, summary=f"Financial health: {cls.replace('_', ' ')}. {fh.get('why', '')}",
                   points=[x["text"] for x in fh.get("signals", [])][:8], data={"classification": cls},
                   source=fh.get("source", "SEC XBRL"), reliability="high", as_of=fh.get("as_of"))


def qti_valuation(sym: str, conv: dict[str, Any] | None, an: dict[str, Any] | None) -> dict[str, Any]:
    x = next((r for r in (conv or {}).get("ranked", []) if r["symbol"] == sym), None)
    lt = (x or {}).get("long_term") or {}
    if lt.get("classification"):
        c = lt["classification"]
        stance, s = {"undervalued_quality": ("support", 0.55), "fairly_valued_quality": ("support", 0.15),
                     "overvalued": ("contradict", 0.45), "potential_value_trap": ("contradict", 0.6),
                     "financially_distressed": ("contradict", 0.7)}.get(c, ("neutral", 0.0))
        return finding("qti_valuation", stance=stance, strength=s, summary=f"QTI long-term valuation: {lt.get('label', c)}.",
                       points=lt.get("thesis", [])[:4] if isinstance(lt.get("thesis"), list) else [],
                       source="QTI conviction / relative value (SEC filings)", reliability="high", data={"label": lt.get("label")})
    pe = (an or {}).get("pe_ttm")
    if pe is None:
        return unavailable("qti_valuation", "No valuation available (no positive trailing EPS or not ranked).", ["valuation"])
    stance, s = ("support", 0.3) if pe <= 15 else ("contradict", 0.35) if pe > 60 else ("neutral", 0.0)
    return finding("qti_valuation", stance=stance, strength=s, summary=f"Trailing P/E {pe:.1f} (price / last four quarters' "
                   "diluted EPS). A low P/E alone does not make a stock cheap.", reliability="medium", data={"pe_ttm": pe})


def qti_reversal(sym: str, rev: dict[str, Any] | None) -> dict[str, Any] | None:
    x = next((r for r in (rev or {}).get("results", []) if r.get("symbol") == sym), None)
    if not x or not x.get("available"):
        return None
    c = (x.get("conclusion") or {}).get("key") or ""
    lab = (x.get("conclusion") or {}).get("label") or c
    stance, s = {"confirmed": ("support", 0.45), "early": ("support", 0.25), "possible": ("neutral", 0.0),
                 "value_trap": ("contradict", 0.55)}.get(c.split("_")[0] if c else "", ("neutral", 0.0))
    if "trap" in c:
        stance, s = "contradict", 0.55
    return finding("qti_reversal", stance=stance, strength=s, summary=f"Reversal engine: {lab}. QTI never claims the exact bottom.",
                   points=[str(e) for e in (x.get("bullish_evidence") or [])][:4], source="QTI reversal engine", data={"class": c})


# ------------------------------------------------------------------ helpers
def technical(df: pd.DataFrame) -> dict[str, Any]:
    if df is None or df.empty or len(df) < 30:
        return {}
    c = df["close"].astype(float)
    last = float(c.iloc[-1])
    out: dict[str, Any] = {"close": last, "as_of": df.index[-1].date().isoformat(),
                           "rsi14": rsi_wilder(c.iloc[-120:].tolist()),
                           "sma50": float(c.iloc[-50:].mean()) if len(c) >= 50 else None,
                           "sma200": float(c.iloc[-200:].mean()) if len(c) >= 200 else None,
                           "ret_20d": float(last / c.iloc[-21] - 1) if len(c) > 21 else None,
                           "ret_1y": float(last / c.iloc[-253] - 1) if len(c) > 253 else None}
    yr = c.iloc[-252:]
    out["high_52w"], out["low_52w"] = float(yr.max()), float(yr.min())
    out["from_low_52w"] = last / out["low_52w"] - 1 if out["low_52w"] else None
    r = c.pct_change().dropna().iloc[-252:]
    out["vol_ann"] = float(r.std() * math.sqrt(252)) if len(r) > 20 else None
    out["max_dd_1y"] = float((yr / yr.cummax() - 1).min())
    if "volume" in df:
        out["adv_usd"] = float((df["close"] * df["volume"]).iloc[-20:].mean())
    trend = []
    if out["sma50"] and out["sma200"]:
        trend.append("above" if last > out["sma200"] else "below")
        out["trend"] = ("uptrend" if last > out["sma50"] > out["sma200"] else
                        "downtrend" if last < out["sma50"] < out["sma200"] else "mixed")
    return out


def _price(m: dict[str, Any] | None, tech: dict[str, Any]) -> dict[str, Any]:
    if m and m.get("price"):
        return {"value": m["price"], "time": m.get("price_time"), "quality": m.get("quality"), "currency": m.get("currency"),
                "source": m.get("source")}
    if tech.get("close"):
        return {"value": tech["close"], "time": tech["as_of"], "quality": "HISTORICAL (last stored daily close)",
                "currency": "USD", "source": "QTI database"}
    return {"value": None, "quality": "unavailable"}


def _risks(findings: list[dict[str, Any]], extra: list[str]) -> list[str]:
    out = [f["critical"] for f in findings if f.get("critical")]
    out += [f["summary"] for f in findings if f["stance"] == "contradict" and not f.get("critical")]
    return (out + extra)[:8]


async def _safe(coro: Any, what: str, errors: list[str]) -> Any:
    try:
        return await coro
    except Exception as e:  # noqa: BLE001 - one failed source must not stop the scan
        errors.append(f"{what}: {type(e).__name__}")
        return None


def _wrap(sym: str, findings: list[dict[str, Any]], cons: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"symbol": sym, "findings": findings, "consensus": cons, **kw}


# ------------------------------------------------------------------ per-asset pipelines
async def day_asset(o: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any] | None:
    sym = o["symbol"]
    errors: list[str] = []
    df5, m5 = await _safe(intraday_5m(sym), "5-minute bars", errors) or (pd.DataFrame(), {})
    dd = await daily(sym)
    tech = technical(dd)
    m = await _safe(meta(sym), "quote", errors)
    state = price_skills.entry_timer(df5)
    plan = price_skills.exit_plan(state) if state.get("opening_range") else None
    tmdoc = await asyncio.to_thread(tm.run, df5, plan, state) if not df5.empty else None
    lim = ctx["limits"]
    sz = risk_budget.size(plan, lim) if plan and plan.get("ok") else None
    rk = risk_budget.check_day(plan, sz, lim) if plan and plan.get("ok") and sz and sz.get("ok") else None
    is_company = sym not in ("SPY", "QQQ", "IWM", "DIA")
    price = (m or {}).get("price")
    nw = await _safe(news_alerts.collect(sym, is_company, (m or {}).get("previous_close"), price), "news", errors)
    an = await _safe(analyst.run(sym, price), "SEC facts", errors) if is_company else None
    f = [price_skills.scanner(dd, df5, "day", True), news_alerts.news_finding(nw), price_skills.entry_finding(state, "day"),
         price_skills.exit_finding(plan, "day"), tm.tm_finding(tmdoc, "day"), risk_budget.risk_finding(rk, "day"),
         risk_budget.budget_finding(sz, "day"), risk_budget.ticket(sym, plan, sz, rk),
         news_alerts.alerts_finding(plan, nw, "day"),
         analyst.analyst_finding(an, "day") if an else na("analyst", "ETF: no company filings."),
         pelosi.pelosi_finding(sym, ctx["pelosi"]), qti_daytrading(o), qti_regime(ctx["regime"], "day")]
    cons = consensus.combine(f, "day", asset_class="stock" if is_company else "etf", held=sym in ctx["held"],
                             prior_positive=ctx["prior"].get((sym, "day")) in ("strong", "potential"), day_state=state)
    inval = (f"A 5-minute close below the stop {plan['stop']} (opening-range midpoint); flat by {plan['flat_by']} either way."
             if plan and plan.get("ok") else "No valid plan yet: wait for a closed-bar trigger above the opening range.")
    if tmdoc and tmdoc.get("mc"):
        ctx["tm_plans"].append({"symbol": sym, "date": state["date"], "plan": plan, "mc": {k: tmdoc["mc"][k] for k in
                                ("p_target", "p_stop", "p_neither", "avg_R", "verdict_key")}, "bar_index": state["trigger"]["bar_index"]})
    return _wrap(sym, f, cons, name=(m or {}).get("name") or sym, asset_class="stock" if is_company else "etf",
                 category="Day-trading instrument", subcategories=[o.get("label_horizon") or "DAY TRADING"],
                 horizon="day", horizon_label="DAY TRADING", price=_price(m, tech), technical=tech,
                 day={"entry": state, "plan": plan, "timemachine": {k: v for k, v in (tmdoc or {}).items() if k != "history"}
                      | {"history": {k: v for k, v in ((tmdoc or {}).get("history") or {}).items() if k != "trades"}},
                      "risk": rk, "size": sz},
                 fundamentals={"changes": (an or {}).get("changes", [])},
                 news=(nw or {}).get("headlines", [])[:6], filings=(nw or {}).get("filings", [])[:5],
                 catalysts=ctx["macro"], risks=_risks(f, []), liquidity=o.get("liquidity"),
                 valuation={}, invalidation=inval, errors=errors)


async def stock_asset(sym: str, cats: list[str], ctx: dict[str, Any]) -> dict[str, Any] | None:
    errors: list[str] = []
    dd = await daily(sym, 200)
    tech = technical(dd)
    if not tech:
        return None
    m = await _safe(meta(sym), "quote", errors)
    price = (m or {}).get("price") or tech.get("close")
    an = await _safe(analyst.run(sym, price), "SEC facts", errors)
    nw = await _safe(news_alerts.collect(sym, True, (m or {}).get("previous_close"), price), "news", errors)
    ne = await _safe(events.next_earnings(sym), "earnings date", errors)
    hf = qti_health(sym)
    rk = risk_budget.check_long({"asset_class": "stock", "adv_usd": tech.get("adv_usd"), "vol_ann": tech.get("vol_ann"),
                                 "max_dd_1y": tech.get("max_dd_1y"),
                                 "financial_health": (hf.get("data") or {}).get("classification")}, ctx["limits"])
    f = [price_skills.scanner(dd, None, "long", False), news_alerts.news_finding(nw),
         price_skills.entry_finding({}, "long"), price_skills.exit_finding(None, "long"), tm.tm_finding(None, "long"),
         risk_budget.risk_finding(rk, "long"), risk_budget.budget_finding(None, "long", price, ctx["limits"]),
         na("broker", "No ticket for long-term research."), news_alerts.alerts_finding(None, nw, "long"),
         analyst.analyst_finding(an, "long"), pelosi.pelosi_finding(sym, ctx["pelosi"]), hf,
         qti_valuation(sym, ctx["conv"], an), qti_regime(ctx["regime"], "long")]
    rv = qti_reversal(sym, ctx["rev"])
    if rv:
        f.append(rv)
    # categories that need fundamentals
    ry = ((an or {}).get("rows") or [{}])[0].get("revenue_yoy") if an and an.get("ok") else None
    if ry is not None and ry >= 15:
        cats.append("Growth stock")
    if an and an.get("pe_ttm") and 0 < an["pe_ttm"] <= 15:
        cats.append("Value stock")
    if an and (an.get("dividend_yield") or 0) >= 0.02:
        cats.append("Dividend stock")
    if ctx["sector"].get(sym) == "Technology" and ctx["cap"].get(sym, 0) < 10e9 and (ry or 0) >= 20:
        cats.append("Emerging technology")
    if rv and (rv.get("data") or {}).get("class", "").split("_")[0] in ("confirmed", "early") and (tech.get("from_low_52w") or 1) <= 0.15:
        cats.append("Near historical lows with recovery evidence")
    cons = consensus.combine(f, "long", asset_class="stock", held=sym in ctx["held"],
                             prior_positive=ctx["prior"].get((sym, "long")) in ("strong", "potential"))
    cat_list = list(dict.fromkeys(cats))
    inval = ["A close below the 200-day average" + (f" ({tech['sma200']:.2f})" if tech.get("sma200") else "") + ".",
             "The next 10-Q showing revenue falling year on year or a net loss.",
             "A critical 8-K (bankruptcy, delisting notice, restatement)."]
    catalysts = list(ctx["macro"])
    if ne and ne.get("date"):
        catalysts.insert(0, {"date": ne["date"], "event": f"Earnings ({ne.get('basis') or ne.get('status') or 'estimated'})"})
    for fl in (nw or {}).get("filings", []):
        if {"1.01", "2.01"} & set(fl["items"]):
            catalysts.append({"date": fl["filed"], "event": ", ".join(fl["titles"]), "url": fl["url"]})
    return _wrap(sym, f, cons, name=(m or {}).get("name") or ctx["names"].get(sym, sym), asset_class="stock",
                 category=cat_list[0] if cat_list else "Stock", subcategories=cat_list, horizon="long",
                 horizon_label="LONG-TERM", price=_price(m, tech), technical=tech,
                 fundamentals={"changes": (an or {}).get("changes", []), "quarters": (an or {}).get("rows", [])[:4],
                               "ttm": (an or {}).get("ttm")},
                 valuation={"pe_ttm": (an or {}).get("pe_ttm"), "dividend_yield": (an or {}).get("dividend_yield"),
                            "market_cap": ctx["cap"].get(sym)},
                 news=(nw or {}).get("headlines", [])[:6], filings=(nw or {}).get("filings", [])[:5], catalysts=catalysts[:6],
                 risks=_risks(f, ["Small-cap: larger swings and thinner trading."] if "Small-cap" in cat_list else []),
                 liquidity={"avg_dollar_volume_20d": tech.get("adv_usd")}, invalidation=" ".join(inval), errors=errors)


async def fund_asset(c: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any] | None:
    sym = c["symbol"]
    errors: list[str] = []
    m = await _safe(meta(sym), "quote", errors)
    dd = await daily(sym, 200)
    if not m or dd.empty:
        ctx["excluded"].append({"symbol": sym, "reason": "No reliable price data."})
        return None
    bench = await daily(c["benchmark"], 200) if c.get("benchmark") else None
    np_doc = await _safe(funds.nport(sym), "N-PORT", errors) or {"ok": False, "reason": "N-PORT unavailable"}
    official = f"{m.get('name') or ''} {np_doc.get('series_name') or ''}".upper()
    if c["expect"].upper() not in official:
        ctx["excluded"].append({"symbol": sym, "reason": f"Official name '{m.get('name')}' does not match the expected "
                                f"category ({c['category']}); excluded rather than mislabelled."})
        return None
    pm = funds.price_metrics(dd, bench, c["kind"])
    tech = technical(dd)
    nw = await _safe(news_alerts.collect(sym, False, m.get("previous_close"), m.get("price")), "news", errors)
    bondish = "Bond" in c["category"]
    ff = funds.fund_finding(m, np_doc, pm, ctx["held"])
    rk = risk_budget.check_long({"asset_class": c["kind"], "adv_usd": pm.get("adv_usd"), "vol_ann": pm.get("vol_1y"),
                                 "max_dd_1y": pm.get("max_dd_1y"), "top10_pct": np_doc.get("top10_pct")}, ctx["limits"])
    f = [price_skills.scanner(dd, None, "long", False), news_alerts.news_finding(nw),
         price_skills.entry_finding({}, "long"), price_skills.exit_finding(None, "long"), tm.tm_finding(None, "long"),
         risk_budget.risk_finding(rk, "long"), risk_budget.budget_finding(None, "long", m.get("price"), ctx["limits"]),
         na("broker", "No ticket for long-term research."), news_alerts.alerts_finding(None, nw, "long"),
         na("analyst", "Funds are analysed by QTI's fund module, not the Earnings Analyst."),
         pelosi.pelosi_finding(sym, ctx["pelosi"]), ff, qti_regime(ctx["regime"], "long", bondish)]
    cons = consensus.combine(f, "long", asset_class=c["kind"], held=sym in ctx["held"],
                             prior_positive=ctx["prior"].get((sym, "long")) in ("strong", "potential"))
    np_view = {k: v for k, v in np_doc.items() if k != "ticker_weights"}
    return _wrap(sym, f, cons, name=m.get("name") or sym, asset_class=c["kind"], category=c["category"],
                 subcategories=[c["category"], "ETF" if c["kind"] == "etf" else "Mutual fund"], horizon="long",
                 horizon_label="LONG-TERM", price=_price(m, tech), technical=tech,
                 fund={"nport": np_view, "prices": pm, "benchmark": c.get("benchmark"),
                       "expense_ratio": None, "expense_ratio_note": "Not available from free structured data; see the "
                       "prospectus in the SEC filing list.", "edgar_url": np_doc.get("edgar_url")},
                 news=(nw or {}).get("headlines", [])[:5], catalysts=ctx["macro"], risks=_risks(f, (
                     ["Emerging markets: currency and political risk."] if "Emerging" in c["category"] else []) +
                     (["Interest-rate risk: bond prices fall when yields rise."] if bondish else [])),
                 liquidity={"avg_dollar_volume_20d": pm.get("adv_usd"),
                            "note": "Priced once a day at NAV" if c["kind"] == "fund" else None},
                 valuation={}, invalidation="A close below the 200-day average"
                 + (f" ({pm['sma200']:.2f})" if pm.get("sma200") else "") + "; a drawdown beyond the worst of the last year.",
                 errors=errors)


# ------------------------------------------------------------------ candidates and context
def stock_candidates(conv: dict[str, Any] | None, rev: dict[str, Any] | None) -> tuple[dict[str, list[str]], dict[str, Any]]:
    cands: dict[str, list[str]] = {}
    info: dict[str, Any] = {"cap": {}, "sector": {}, "names": {}}
    exclude = set(funds.BY_SYMBOL) | {"SPY", "QQQ", "IWM", "DIA", "VTI", "VT", "VXUS"}
    with session_scope() as s:
        rows = s.execute(select(ScanSnapshot.symbol, ScanSnapshot.price, ScanSnapshot.score, ScanSnapshot.metrics,
                                UniverseSymbol.shares_outstanding, UniverseSymbol.sector, UniverseSymbol.name)
                         .join(UniverseSymbol, UniverseSymbol.symbol == ScanSnapshot.symbol)
                         .where(ScanSnapshot.error.is_(None))).all()
        wl = [w.symbol for w in s.scalars(select(Watchlist)).all() if w.kind == "equity"]
    buckets: dict[str, list[tuple[float, str]]] = {b[0]: [] for b in CAP_BUCKETS}
    for sym, px, score, mt, sh, sec, nm in rows:
        info["sector"][sym], info["names"][sym] = sec, nm
        if sym in exclude or " ETF" in (nm or "").upper():
            continue
        cap = (px or 0) * (sh or 0)
        info["cap"][sym] = cap
        adv = num((mt or {}).get("avg_dollar_volume_20")) or 0
        if (px or 0) < 5 or adv < 10e6 or score is None or not sh:
            continue
        for name, lo, hi in CAP_BUCKETS:
            if lo <= cap < hi:
                buckets[name].append((float(score), sym))
    for name, lst in buckets.items():
        for _sc, sym in sorted(lst, reverse=True)[:7]:
            cands.setdefault(sym, []).append(name)
    for x in (conv or {}).get("ranked", []):
        if x["symbol"] not in exclude:
            cands.setdefault(x["symbol"], [])
    for x in (rev or {}).get("results", [])[:8]:
        if x.get("available") and x.get("symbol") not in exclude:
            cands.setdefault(x["symbol"], [])
    for sym in wl:
        if sym not in exclude and not sym.startswith("^"):
            cands.setdefault(sym, [])
    for sym, cats in cands.items():
        cap = info["cap"].get(sym, 0)
        for name, lo, hi in CAP_BUCKETS:
            if lo <= cap < hi and name not in cats:
                cats.insert(0, name)
    return dict(list(cands.items())[:MAX_STOCKS]), info


async def gather_limited(coros: list[Any], n: int = 4) -> list[Any]:
    sem = asyncio.Semaphore(n)

    async def one(c: Any) -> Any:
        async with sem:
            try:
                return await c
            except Exception as e:  # noqa: BLE001
                health.failure("skills11", e, kind="job")
                return None
    return await asyncio.gather(*(one(c) for c in coros))


# ------------------------------------------------------------------ rankings and overview
def _rank_item(a: dict[str, Any]) -> dict[str, Any]:
    c = a["consensus"]
    return {"symbol": a["symbol"], "name": a["name"], "category": a["category"], "horizon": a["horizon"],
            "score": c["score"], "classification": c["classification_label"], "conclusion": c["conclusion_label"],
            "reason": (c["why"] or ["-"])[0][:400], "supporting": [s["skill"] for s in c["supporting"]]}


def rankings(assets: list[dict[str, Any]]) -> dict[str, Any]:
    good = [a for a in assets if a["consensus"]["classification"] in ("strong", "potential")]

    def top(pred: Any) -> list[dict[str, Any]]:
        return [_rank_item(a) for a in sorted((a for a in good if pred(a)), key=lambda a: -a["consensus"]["score"])][:10]

    soon = (datetime.now(UTC) + timedelta(days=21)).date().isoformat()
    r = {
        "day_trading": top(lambda a: a["horizon"] == "day"),
        "long_term_stocks": top(lambda a: a["horizon"] == "long" and a["asset_class"] == "stock"),
        "etfs": top(lambda a: a["asset_class"] == "etf" and a["horizon"] == "long"),
        "funds": top(lambda a: a["asset_class"] == "fund"),
        "undervalued": top(lambda a: a["asset_class"] == "stock" and a["horizon"] == "long" and any(
            s["key"] == "qti_valuation" for s in a["consensus"]["supporting"])),
        "reversal": top(lambda a: "Near historical lows with recovery evidence" in a.get("subcategories", [])),
        "emerging_catalysts": top(lambda a: any(str(c.get("date", "")) <= soon and "Earnings" in str(c.get("event", ""))
                                                for c in a.get("catalysts", [])) or any(
            {"1.01", "2.01"} & set(fl.get("items", [])) for fl in a.get("filings", []))),
    }
    titles = {"day_trading": "Best day-trading research candidates", "long_term_stocks": "Best long-term stock candidates",
              "etfs": "Best ETF candidates", "funds": "Best fund candidates", "undervalued": "Potential undervalued companies",
              "reversal": "Potential reversal candidates", "emerging_catalysts": "Interesting assets with emerging catalysts"}
    return {k: {"title": titles[k], "items": v, "message": None if v else NO_OPPORTUNITY} for k, v in r.items()}


def overview(assets: list[dict[str, Any]], generated: str) -> list[dict[str, Any]]:
    out = []
    for s in SKILLS:
        fs = [(a, f) for a in assets for f in a["findings"] if f["skill"] == s["key"]]
        ok = [(a, f) for a, f in fs if f["status"] == "ok"]
        sup = [a["symbol"] for a, f in ok if f["stance"] == "support"]
        con = [a["symbol"] for a, f in ok if f["stance"] == "contradict"]
        crit = [f"{a['symbol']}: {f['critical']}" for a, f in ok if f.get("critical")]
        notable = [f"{a['symbol']}: {f['summary']}" for a, f in ok if f["stance"] in ("support", "contradict")][:4]
        status = "active" if ok else "not applicable" if fs and all(f["status"] == "not_applicable" for _, f in fs) else "no data"
        out.append({"key": s["key"], "name": s["name"], "analyzes": s["analyzes"], "status": status,
                    "last_run": generated, "assets_analyzed": len(ok), "supports": sup[:12], "contradicts": con[:12],
                    "critical": crit[:5], "important_findings": crit[:3] + notable,
                    "votes": s["weight"]["day"] > 0 or s["weight"]["long"] > 0, "gate": s["gate"]})
    return out


# ------------------------------------------------------------------ main entry
async def run(force: bool = False) -> dict[str, Any]:
    if not force:
        cached = intel_store.latest("skill11_discovery", max_age_s=3 * 3600)
        if cached:
            return cached
    from app.services import agent

    started = datetime.now(UTC)
    regime = intel_store.latest("market_regime")
    try:
        acct = await agent.portfolio_state(mark=False)
    except Exception:  # noqa: BLE001
        acct = {}
    prev = intel_store.latest("skill11_discovery") or {}
    prior = {(a["symbol"], a["horizon"]): a["consensus"]["classification"] for a in prev.get("assets", [])}
    conv, rev, dt = (intel_store.latest("conviction_long_term"), intel_store.latest("reversal_scan"),
                     intel_store.latest("daytrading"))
    cands, info = stock_candidates(conv, rev)
    ctx: dict[str, Any] = {"regime": regime, "limits": risk_budget.limits(acct), "held": [p["symbol"] for p in acct.get("positions", [])],
                           "prior": prior, "pelosi": intel_store.latest("pelosi_index"), "conv": conv, "rev": rev,
                           "macro": [{"date": e.get("date"), "event": e.get("title") or e.get("name")}
                                     for e in ((regime or {}).get("macro_next_7d") or [])][:4],
                           "excluded": [], "tm_plans": [], **info}
    day = await gather_limited([day_asset(o, ctx) for o in (dt or {}).get("opportunities", [])], 3)
    stocks = await gather_limited([stock_asset(s, c, ctx) for s, c in cands.items()], 4)
    fnds = await gather_limited([fund_asset(c, ctx) for c in funds.CATALOG], 3)
    assets = [a for a in day + stocks + fnds if a]
    generated = datetime.now(UTC).isoformat()
    top = {h: [_rank_item(a) for a in sorted((a for a in assets if a["horizon"] == h and a["consensus"]["classification"]
                                              in ("strong", "potential")), key=lambda a: -a["consensus"]["score"])][:12]
           for h in ("day", "long")}
    doc = {"generated_at": generated, "version": VERSION, "duration_s": round((datetime.now(UTC) - started).total_seconds(), 1),
           "regime": (regime or {}).get("regime"), "assets": assets, "rankings": rankings(assets), "top": top,
           "top_message": None if (top["day"] or top["long"]) else NO_OPPORTUNITY,
           "skills": overview(assets, generated), "excluded": ctx["excluded"],
           "counts": {"day": len([a for a in assets if a["horizon"] == "day"]),
                      "stocks": len([a for a in assets if a["asset_class"] == "stock" and a["horizon"] == "long"]),
                      "etfs": len([a for a in assets if a["asset_class"] == "etf" and a["horizon"] == "long"]),
                      "funds": len([a for a in assets if a["asset_class"] == "fund"])},
           "data_labels": {"intraday": "DELAYED (Yahoo, ~15 min)", "daily": "HISTORICAL (completed sessions)",
                           "nav": "END-OF-DAY NAV", "filings": "OFFICIAL (SEC / House Clerk), as filed",
                           "simulated": "Time Machine odds and paper sizes are SIMULATED"},
           "pdf_parsing": pelosi.pdftotext_available(),
           "disclaimer": "Research and paper trading only. Classifications are not buy or sell signals, scores are not "
                         "probabilities, and nothing is ever traded automatically."}
    intel_store.save("skill11_discovery", doc, version=VERSION)
    try:
        performance.record(assets, (regime or {}).get("regime", {}).get("key", ""))
        performance.save_tm_plans(ctx["tm_plans"])
        from app.services import alerts
        alerts.upsert("11skill", performance.alerts_from(assets))
    except Exception as e:  # noqa: BLE001
        health.failure("skills11", e, kind="job")
    return doc


async def asset_detail(symbol: str) -> dict[str, Any] | None:
    doc = intel_store.latest("skill11_discovery") or {}
    hits = [a for a in doc.get("assets", []) if a["symbol"] == symbol.upper()]
    return {"symbol": symbol.upper(), "generated_at": doc.get("generated_at"), "views": hits} if hits else None
