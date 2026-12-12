"""Relative value analysis: is a stock cheap or expensive versus ITS OWN history and its sector peers?

Inputs are official SEC XBRL companyfacts (reported figures only) and daily prices (Yahoo chart endpoint, delayed,
split-adjusted). For every month-end we rebuild the multiples with the fundamentals that had been FILED by that
date (no look-ahead), so the history reflects what an investor could have known at the time:

* P/E (TTM)      = market cap / trailing-12-month net income (only when earnings are positive)
* P/S (TTM)      = market cap / TTM revenue
* P/B            = market cap / stockholders' equity (only when equity is positive)
* EV/EBITDA      = (market cap + debt - cash) / (TTM operating income + TTM depreciation & amortization)
* FCF yield      = (TTM operating cash flow - TTM capex) / market cap

Market cap = split-adjusted price x split-adjusted shares outstanding (stock splits are detected from jumps in the
reported share count). Forward P/E needs analyst consensus estimates, which are not in SEC filings: it is reported as
unavailable rather than guessed. The nominal share price is never used as a valuation signal."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import UniverseSymbol, ValuationSnapshot
from app.providers.fundamentals import _entries, cik_for
from app.providers.fundamentals import _headers as sec_headers
from app.providers.http import fetch
from app.reliability import utcnow

SEC_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FLOW_TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "operating_income": ["OperatingIncomeLoss"],
    "dna": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
            "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
}
INSTANT_TAGS = {
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "debt_lt": ["LongTermDebtNoncurrent", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"],
    "debt_st": ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"],
}
METRICS = {
    "pe": {"label": "P/E (TTM)", "higher_is_expensive": True, "weight": 1.0},
    "ev_ebitda": {"label": "EV/EBITDA (TTM)", "higher_is_expensive": True, "weight": 1.0},
    "ps": {"label": "Price/Sales (TTM)", "higher_is_expensive": True, "weight": 0.8},
    "fcf_yield": {"label": "Free cash flow yield", "higher_is_expensive": False, "weight": 0.8},
    "pb": {"label": "Price/Book", "higher_is_expensive": True, "weight": 0.5},
}
MIN_HISTORY_POINTS = 24  # months
LABELS = [(20, "relatively_cheap", "Relatively cheap"), (40, "below_average", "Below historical average"),
          (60, "fair", "Fairly valued"), (80, "above_average", "Above historical average"),
          (101, "relatively_expensive", "Relatively expensive")]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _first_filed(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per (start, end) period: the FIRST time it was filed. Later filings repeat old periods as comparatives;
    keeping the first filing is what makes the history point-in-time (what was known then)."""
    by: dict[tuple[str | None, str], dict[str, Any]] = {}
    for r in rows:
        if "filed" not in r:
            continue
        k = (r.get("start"), r["end"])
        if k not in by or r["filed"] < by[k]["filed"]:
            by[k] = r
    return sorted(by.values(), key=lambda r: r["end"])


def quarters(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """3-month values from both direct quarterly facts and year-to-date facts (cash-flow statements are usually
    reported YTD: Q2 = H1 - Q1, Q3 = 9M - H1, Q4 = FY - 9M). Each quarter keeps the date its data was filed."""
    rows = _first_filed([r for r in rows if "start" in r])
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        days = (_d(r["end"]) - _d(r["start"])).days
        if 80 <= days <= 100:
            out[r["end"]] = {"start": r["start"], "end": r["end"], "val": float(r["val"]), "filed": r["filed"]}
    by_start: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_start.setdefault(r["start"], []).append(r)
    for grp in by_start.values():
        grp.sort(key=lambda r: r["end"])
        for a, b in zip(grp, grp[1:], strict=False):
            gap = (_d(b["end"]) - _d(a["end"])).days
            if 80 <= gap <= 100 and b["end"] not in out:
                out[b["end"]] = {"start": a["end"], "end": b["end"], "val": float(b["val"]) - float(a["val"]),
                                 "filed": b["filed"], "derived": True}
    return sorted(out.values(), key=lambda q: q["end"])


def ttm_at(qs: list[dict[str, Any]], asof: date) -> float | None:
    known = [q for q in qs if _d(q["filed"]) <= asof]
    if len(known) < 4:
        return None
    last4 = known[-4:]
    span = (_d(last4[-1]["end"]) - _d(last4[0]["start"])).days
    if not 350 <= span <= 380:
        return None
    if (asof - _d(last4[-1]["end"])).days > 200:
        return None  # stale: the company stopped reporting this line
    return float(sum(q["val"] for q in last4))


def instants(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"end": r["end"], "val": float(r["val"]), "filed": r["filed"]}
            for r in _first_filed([r for r in rows if "start" not in r])]


def instant_at(series: list[dict[str, Any]], asof: date) -> float | None:
    known = [x for x in series if _d(x["filed"]) <= asof]
    if not known:
        return None
    x = max(known, key=lambda r: r["end"])
    return x["val"] if (asof - _d(x["end"])).days <= 400 else None


def split_adjusted_shares(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Cover-page share counts, restated to today's share basis by detecting stock splits (count jumps by >= 1.5x
    between consecutive reports, rounded to the nearest common split ratio)."""
    dei = facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {})
    # Multi-class issuers report one cover-page row per class: sum the rows of the same filing and date.
    summed: dict[tuple[str, str], dict[str, Any]] = {}
    for r in dei.get("shares", []):
        if not r.get("val"):
            continue
        k = (r.get("accn", ""), r["end"])
        e = summed.setdefault(k, {"end": r["end"], "val": 0.0, "filed": r.get("filed", r["end"]), "source": "cover page"})
        e["val"] += float(r["val"])
    rows = sorted(summed.values(), key=lambda r: (r["end"], r["filed"]))
    if not rows:
        # Fallback: weighted-average diluted shares of each reported quarter (income statement).
        wavg = facts.get("facts", {}).get("us-gaap", {}).get("WeightedAverageNumberOfDilutedSharesOutstanding", {})
        q = [r for r in wavg.get("units", {}).get("shares", []) if "start" in r and r.get("val")
             and 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100]
        rows = [{"end": r["end"], "val": float(r["val"]), "filed": r["filed"], "source": "weighted average diluted"}
                for r in _first_filed(q)]
    dedup: dict[str, dict[str, Any]] = {}
    for r in rows:
        dedup.setdefault(r["end"], r)  # first filing for each date
    rows = sorted(dedup.values(), key=lambda r: r["end"])
    if not rows:
        return []
    factors = [1.0] * len(rows)
    for i in range(len(rows) - 1, 0, -1):
        ratio = rows[i]["val"] / rows[i - 1]["val"]
        f = 1.0
        if ratio >= 1.5:
            f = min((2, 3, 4, 5, 8, 10, 15, 20, 25, 40, 50), key=lambda k: abs(k - ratio))
        elif ratio <= 1 / 1.5:
            f = 1 / min((2, 3, 4, 5, 8, 10, 15, 20, 25, 40, 50), key=lambda k: abs(k - 1 / ratio))
        factors[i - 1] = factors[i] * f
    return [{**r, "val": r["val"] * factors[i], "split_factor": factors[i]} for i, r in enumerate(rows)]


def history(facts: dict[str, Any], closes: pd.Series) -> pd.DataFrame:
    """Monthly point-in-time multiples. `closes` = split-adjusted daily closes indexed by date."""
    flows = {k: quarters(_entries(facts, v, ("USD",))[1]) for k, v in FLOW_TAGS.items()}
    inst = {k: instants(_entries(facts, v, ("USD",))[1]) for k, v in INSTANT_TAGS.items()}
    shares = split_adjusted_shares(facts)
    if closes.empty or not shares:
        return pd.DataFrame()
    closes = closes.sort_index()
    month_ends = pd.date_range(closes.index[0], closes.index[-1], freq="ME")
    points = list(month_ends) + [closes.index[-1]]
    rows = []
    for ts in points:
        asof = ts.date()
        px = closes[:ts]
        if px.empty:
            continue
        price = float(px.iloc[-1])
        sh = instant_at(shares, asof)
        if not sh:
            continue
        mcap = price * sh
        ni, rev = ttm_at(flows["net_income"], asof), ttm_at(flows["revenue"], asof)
        oi, dna = ttm_at(flows["operating_income"], asof), ttm_at(flows["dna"], asof)
        ocf, capex = ttm_at(flows["ocf"], asof), ttm_at(flows["capex"], asof)
        eq = instant_at(inst["equity"], asof)
        debt = (instant_at(inst["debt_lt"], asof) or 0.0) + (instant_at(inst["debt_st"], asof) or 0.0)
        cash = instant_at(inst["cash"], asof) or 0.0
        ebitda = (oi + dna) if (oi is not None and dna is not None) else None
        rows.append({
            "date": pd.Timestamp(asof), "price": price, "market_cap": mcap,
            "pe": mcap / ni if ni and ni > 0 else np.nan,
            "ps": mcap / rev if rev and rev > 0 else np.nan,
            "pb": mcap / eq if eq and eq > 0 else np.nan,
            "ev_ebitda": (mcap + debt - cash) / ebitda if ebitda and ebitda > 0 else np.nan,
            "fcf_yield": (ocf - capex) / mcap if ocf is not None and capex is not None and mcap > 0 else np.nan,
            "net_income_ttm": ni, "revenue_ttm": rev, "ebitda_ttm": ebitda, "fcf_ttm": (ocf - capex)
            if ocf is not None and capex is not None else None, "equity": eq, "debt": debt, "cash": cash,
        })
    df = pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()
    return df[~df.index.duplicated(keep="last")] if not df.empty else df


def ordinal(n: float) -> str:
    k = int(round(n))
    suf = "th" if 10 <= k % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th")
    return f"{k}{suf}"


def _label(score: float) -> tuple[str, str]:
    for hi, key, text in LABELS:
        if score < hi:
            return key, text
    return LABELS[-1][1], LABELS[-1][2]


def _growth(h: pd.DataFrame, col: str) -> float | None:
    s = h[col].dropna() if col in h else pd.Series(dtype=float)
    if len(s) < 13:
        return None
    now, ago = s.iloc[-1], s.iloc[-13]
    if ago is None or not ago or ago <= 0 or now is None:
        return None
    return float(now / ago - 1)


def assess(h: pd.DataFrame, peers: dict[str, dict[str, Any]] | None = None, symbol: str = "") -> dict[str, Any]:
    """Turn the history into a 0-100 valuation gauge (0 = cheapest vs its own history, 100 = most expensive)."""
    if h.empty:
        return {"available": False, "reason": "No usable SEC fundamentals and price history for this company.",
                "label": "insufficient_data", "label_text": "Insufficient data"}
    cur = h.iloc[-1]
    hist = h.iloc[:-1].tail(120)  # up to 10 years of month-ends
    metrics: dict[str, Any] = {}
    scores: list[tuple[float, float]] = []
    for key, meta in METRICS.items():
        v = cur.get(key)
        series = hist[key].dropna() if key in hist else pd.Series(dtype=float)
        entry: dict[str, Any] = {"label": meta["label"], "current": None if pd.isna(v) else float(v),
                                 "history_points": int(len(series)), "topic": f"valuation_{key}"}
        if pd.isna(v):
            entry["status"] = "unavailable"
            entry["note"] = {"pe": "Not meaningful: trailing earnings are zero or negative.",
                             "pb": "Not meaningful: book equity is zero or negative.",
                             "ev_ebitda": "Not meaningful or not reported: EBITDA is negative or D&A is missing.",
                             }.get(key, "The required line items are not reported in SEC filings for this company.")
        elif len(series) < MIN_HISTORY_POINTS:
            entry["status"] = "insufficient_history"
            entry["note"] = f"Only {len(series)} monthly points (needs {MIN_HISTORY_POINTS}) to judge it against history."
        else:
            pct = float((series < v).mean() * 100)
            vs = pct if meta["higher_is_expensive"] else 100 - pct
            entry.update(status="ok", percentile=round(pct, 1), expensiveness=round(vs, 1),
                         median=float(series.median()), p20=float(series.quantile(0.2)), p80=float(series.quantile(0.8)),
                         low=float(series.min()), high=float(series.max()), since=series.index[0].date().isoformat(),
                         vs_median=float(v / series.median() - 1) if series.median() else None)
            scores.append((vs, float(meta["weight"])))  # type: ignore[arg-type]
        if peers and key in peers and peers[key].get("n", 0) >= 3 and entry["current"] is not None:
            pm = peers[key]["median"]
            entry["sector_median"] = pm
            entry["sector_n"] = peers[key]["n"]
            entry["vs_sector"] = (entry["current"] / pm - 1) if pm else None
        metrics[key] = entry
    out: dict[str, Any] = {"available": bool(scores), "as_of": h.index[-1].date().isoformat(), "metrics": metrics,
                           "price": float(cur["price"]), "market_cap": float(cur["market_cap"])}
    if not scores:
        out.update(label="insufficient_data", label_text="Insufficient data",
                   reason="No valuation metric has enough history (or is meaningful) for this company.")
        return out
    score = sum(s * w for s, w in scores) / sum(w for _, w in scores)
    key, text = _label(score)
    out.update(score=round(score, 1), label=key, label_text=text, metrics_used=len(scores))
    rev_g, ni_g = _growth(h, "revenue_ttm"), _growth(h, "net_income_ttm")
    out["growth"] = {"revenue_ttm_yoy": rev_g, "net_income_ttm_yoy": ni_g}
    ok = [m for m in metrics.values() if m.get("status") == "ok"]
    support = sorted(ok, key=lambda m: -abs(m["expensiveness"] - 50))[:3]
    sym = symbol or "The stock"
    parts = [f"{m['label']} {m['current']:.2f} at the {ordinal(m['percentile'])} percentile of its history since "
             f"{m['since'][:4]}" for m in support]
    lines = [f"{sym} scores {score:.0f}/100 on the valuation gauge ({text.lower()}): {', '.join(parts)}."]
    sector = [m for m in metrics.values() if m.get("vs_sector") is not None]
    if sector:
        lines.append("Versus sector peers: " + "; ".join(
            f"{m['label']} {m['vs_sector']:+.0%} vs the median of {m['sector_n']} peers ({m['sector_median']:.2f})"
            for m in sector[:3]) + ".")
    else:
        lines.append("Sector comparison unavailable: fewer than 3 sector peers have been valued so far.")
    justification = []
    if rev_g is not None:
        if score >= 60 and rev_g >= 0.2:
            justification.append(f"Revenue grew {rev_g:.0%} year over year: strong growth may partially justify the premium, "
                                 "but a premium valuation increases downside risk if growth slows.")
        elif score >= 60 and rev_g < 0.05:
            justification.append(f"Revenue growth is only {rev_g:.0%}: the premium is not obviously supported by growth.")
        elif score >= 60:
            justification.append(f"Revenue grew a moderate {rev_g:.0%}: growth only partly supports a valuation above its "
                                 "own history, so the premium adds downside risk if growth disappoints.")
        elif score <= 40 and rev_g < 0:
            justification.append(f"Revenue is shrinking ({rev_g:.0%}): the low multiples may reflect deteriorating "
                                 "fundamentals (value-trap risk), not a bargain.")
        elif score <= 40:
            justification.append(f"Revenue still grew {rev_g:.0%} while multiples are below their history: the discount "
                                 "is not explained by shrinking sales.")
        else:
            justification.append(f"Revenue growth {rev_g:.0%} is consistent with a valuation near its historical norm.")
    risks = []
    last = h.iloc[-1]
    if last.get("net_income_ttm") is not None and last["net_income_ttm"] is not None and last["net_income_ttm"] <= 0:
        risks.append("Trailing net income is negative: earnings-based valuation is not meaningful.")
    if last.get("fcf_ttm") is not None and last["fcf_ttm"] is not None and last["fcf_ttm"] < 0:
        risks.append("Free cash flow is negative over the last 12 months.")
    ni_now = last.get("net_income_ttm")
    if ni_g is not None and ni_g < -0.25 and ni_now is not None and ni_now > 0:
        risks.append(f"Trailing net income fell {ni_g:.0%} year over year.")
    eb = last.get("ebitda_ttm")
    if eb and eb > 0 and (last["debt"] - last["cash"]) / eb > 3:
        risks.append(f"Net debt is {(last['debt'] - last['cash']) / eb:.1f}x EBITDA: leverage is high.")
    if rev_g is not None and rev_g < 0:
        risks.append(f"TTM revenue is down {rev_g:.0%} year over year.")
    px = h["price"]
    if len(px) > 7 and px.iloc[-1] < 0.8 * px.iloc[-7] and score >= 40:
        lines.append("The share price fell more than 20% in six months, but on fundamentals the stock is not cheap versus "
                     "its own history: a lower price alone does not make it a bargain.")
    out.update(explanation=lines, justification=justification, fundamental_risks=risks,
               forward_pe={"available": False, "reason": "Forward P/E needs analyst consensus estimates, which are not "
                                                         "contained in SEC filings (requires a licensed data provider)."},
               chart=[{"t": int(ix.timestamp()), **{k: (None if pd.isna(r[k]) else float(r[k])) for k in METRICS}}
                      for ix, r in h.tail(121).iterrows()],
               method="Each metric's current value is ranked against its own month-end history (point-in-time: only "
                      "fundamentals already filed at each date). Gauge = weighted mean of 'expensiveness' percentiles "
                      "(FCF yield inverted). Weights: P/E 1, EV/EBITDA 1, P/S 0.8, FCF yield 0.8, P/B 0.5.")
    return out


def sector_peers(sector: str | None, exclude: str) -> dict[str, dict[str, Any]]:
    if not sector:
        return {}
    since = utcnow() - timedelta(days=30)
    with session_scope() as s:
        rows = s.scalars(select(ValuationSnapshot).where(ValuationSnapshot.sector == sector,
                                                         ValuationSnapshot.symbol != exclude,
                                                         ValuationSnapshot.computed_at >= since)).all()
        vals = [r.current or {} for r in rows]
    out = {}
    for k in METRICS:
        xs = [v[k] for v in vals if v.get(k) is not None and math.isfinite(v[k])]
        if k in ("pe", "ev_ebitda", "ps", "pb"):
            xs = [x for x in xs if 0 < x < 1000]
        if xs:
            out[k] = {"median": float(np.median(xs)), "n": len(xs)}
    return out


async def relative_value(symbol: str) -> dict[str, Any]:
    from app.services.vix import _series

    found = await cik_for(symbol)
    if not found:
        return {"available": False, "symbol": symbol, "label": "insufficient_data", "label_text": "Insufficient data",
                "reason": f"{symbol} is not in the SEC company list (ETF, index or foreign filer): no reported fundamentals."}
    cik, title = found
    facts = await fetch("sec", SEC_FACTS.format(cik=cik), headers=sec_headers(), cache_ttl=12 * 3600)
    px = await _series(symbol, "1d", "10y", 6 * 3600)
    h = history(facts, px["close"])
    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        sector = u.sector if u else None
    out = assess(h, sector_peers(sector, symbol), symbol)
    out.update(symbol=symbol, company=title, sector=sector,
               sources={"fundamentals": "SEC EDGAR XBRL companyfacts (reported figures)",
                        "prices": "Yahoo Finance chart endpoint (delayed, split-adjusted closes)"},
               price_as_of=px.index[-1].date().isoformat() if not px.empty else None,
               generated_at=utcnow().isoformat())
    if not h.empty:
        cur = h.iloc[-1]
        snap = {k: (None if pd.isna(cur[k]) else float(cur[k])) for k in METRICS}
        with session_scope() as s:
            row = s.get(ValuationSnapshot, symbol)
            if row is None:
                row = ValuationSnapshot(symbol=symbol)
                s.add(row)
            row.sector, row.current, row.score, row.label, row.computed_at = sector, snap, out.get("score"), \
                out.get("label"), utcnow()
    return out


async def value_batch(n: int = 8) -> dict[str, Any]:
    """Background job: value the largest companies first so sector medians fill in over time."""
    from app.reliability import health

    stale = utcnow() - timedelta(days=7)
    with session_scope() as s:
        done = {r.symbol for r in s.scalars(select(ValuationSnapshot).where(ValuationSnapshot.computed_at >= stale))}
        cands = s.scalars(select(UniverseSymbol).where(UniverseSymbol.shares_outstanding.is_not(None))
                          .order_by(UniverseSymbol.shares_outstanding.desc()).limit(800)).all()
        todo = [(u.symbol, u.sector) for u in cands if u.symbol not in done][:n]
    ok = 0
    for sym, sector in todo:
        try:
            if not sector:
                from app.services.scanner import enrich_sector
                await enrich_sector(sym)
            await relative_value(sym)
            ok += 1
        except Exception as e:  # noqa: BLE001
            health.failure("valuation", e, kind="analysis", symbol=sym)
    return {"valued": ok, "attempted": len(todo)}
