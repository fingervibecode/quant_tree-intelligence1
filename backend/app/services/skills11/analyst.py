"""Earnings Analyst: the quarter table from SEC XBRL company facts.

Re-implemented from trader-analyst/facts.py of github.com/Jakeschincariol/day-trader-skill (MIT): the same concept
lists, 80-100 day quarters, the derived Q4 (10-K year minus its three quarters, marked 'derived'), same-quarter
year-on-year growth, margins, the trailing twelve months, the one-off flag (net income above operating income) and
the stale-data note. QTI adds declared dividends per share for the dividend category.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.providers.fundamentals import _headers, cik_for
from app.providers.http import fetch
from app.services.skills11.common import finding, na, unavailable

FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
CONCEPTS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenuesNetOfInterestExpense",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet"],
    "cost_of_revenue": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
    "dps": ["CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid"],
}
FORMS = ("10-Q", "10-K", "20-F", "40-F")


def _d(s: str) -> date:
    return date.fromisoformat(s)


def facts_for(cf: dict[str, Any], concept: str, unit: str) -> list[dict[str, Any]]:
    node = (cf.get("facts") or {}).get("us-gaap", {}).get(concept)
    if not node:
        return []
    units = node.get("units", {})
    u = unit if unit in units else (next(iter(units)) if units else None)
    return list(units.get(u, [])) if u else []


def periods(facts: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Duration facts from periodic reports; the latest filing's value wins (restatements)."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for f in facts:
        if "start" not in f or f.get("form", "").split("/")[0] not in FORMS:
            continue
        key = (f["start"], f["end"])
        stamp = (f.get("filed", ""), f.get("accn", ""))
        if key not in latest or stamp > (latest[key].get("filed", ""), latest[key].get("accn", "")):
            latest[key] = f
    return latest


def quarterly(facts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    per = periods(facts)
    q: dict[str, dict[str, Any]] = {}
    years = []
    for (start, end), f in per.items():
        days = (_d(end) - _d(start)).days
        if 80 <= days <= 100:
            q[end] = {"value": f["val"], "start": start, "end": end, "derived": False, "fy": f.get("fy"),
                      "fp": f.get("fp"), "form": f.get("form"), "filed": f.get("filed")}
        elif 350 <= days <= 380:
            years.append((start, end, f))
    for start, end, f in years:
        if end in q:
            continue
        inside = sorted((v for v in q.values() if v["start"] >= start and v["end"] < end), key=lambda v: v["end"])
        if len(inside) != 3:
            continue
        q[end] = {"value": f["val"] - sum(v["value"] for v in inside),
                  "start": (_d(inside[-1]["end"]) + timedelta(days=1)).isoformat(), "end": end, "derived": True,
                  "fy": f.get("fy"), "fp": "Q4", "form": f.get("form"), "filed": f.get("filed")}
    return q


def series(cf: dict[str, Any], key: str) -> dict[str, dict[str, Any]]:
    unit = "USD/shares" if key in ("eps_diluted", "dps") else "USD"
    merged: dict[str, dict[str, Any]] = {}
    for concept in CONCEPTS[key]:
        for end, v in quarterly(facts_for(cf, concept, unit)).items():
            merged.setdefault(end, dict(v, concept=concept))
    return merged


def _yoy(s: dict[str, dict[str, Any]], end: str) -> dict[str, Any] | None:
    target = _d(end) - timedelta(days=365)
    best = None
    for e in s:
        gap = abs((_d(e) - target).days)
        if gap <= 10 and (best is None or gap < best[0]):
            best = (gap, e)
    return s[best[1]] if best else None


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or b == 0 else round(100.0 * (a - b) / abs(b), 1)


def _margin(part: float | None, whole: float | None) -> float | None:
    return None if part is None or not whole else round(100.0 * part / whole, 1)


def analyse(cf: dict[str, Any], quarters: int = 6) -> dict[str, Any]:
    s = {k: series(cf, k) for k in CONCEPTS}
    rev = s["revenue"]
    if not rev and not s["net_income"]:
        raise ValueError("no quarterly revenue or net income in the XBRL facts")
    ends = sorted(set(rev) | set(s["net_income"]), reverse=True)[:quarters]
    rows = []
    for end in ends:
        r = rev.get(end, {}).get("value")
        gp = s["gross_profit"].get(end, {}).get("value")
        if gp is None and r is not None and end in s["cost_of_revenue"]:
            gp = r - s["cost_of_revenue"][end]["value"]
        oi = s["operating_income"].get(end, {}).get("value")
        ni = s["net_income"].get(end, {}).get("value")
        eps = s["eps_diluted"].get(end, {}).get("value")
        base = rev.get(end) or s["net_income"].get(end) or {}
        rows.append({"end": end, "fiscal": f"{base.get('fp') or ''} {base.get('fy') or ''}".strip(),
                     "derived": any(s[k].get(end, {}).get("derived") for k in ("revenue", "net_income")),
                     "revenue": r, "gross_profit": gp, "operating_income": oi, "net_income": ni,
                     "eps_diluted": round(eps, 2) if eps is not None else None,
                     "gross_margin": _margin(gp, r), "operating_margin": _margin(oi, r), "net_margin": _margin(ni, r),
                     "revenue_yoy": _pct(r, (_yoy(rev, end) or {}).get("value")),
                     "net_income_yoy": _pct(ni, (_yoy(s["net_income"], end) or {}).get("value")),
                     "eps_yoy": _pct(eps, (_yoy(s["eps_diluted"], end) or {}).get("value")),
                     "filed": base.get("filed"), "form": base.get("form")})
    ttm: dict[str, float] = {}
    for key in ("revenue", "net_income", "eps_diluted", "dps"):
        last4 = sorted(s[key])[-4:]
        if len(last4) == 4 and (_d(last4[-1]) - _d(last4[0])).days < 300 and \
                (date.today() - _d(last4[-1])).days < 200:
            ttm[key] = sum(s[key][e]["value"] for e in last4)
    return {"entity": cf.get("entityName"), "cik": str(cf.get("cik", "")).zfill(10), "rows": rows, "ttm": ttm}


def changes(res: dict[str, Any]) -> list[str]:
    rows = res["rows"]
    if not rows:
        return []
    cur, prev = rows[0], (rows[1] if len(rows) > 1 else None)

    def money(v: float | None) -> str:
        return "n/a" if v is None else f"${v / 1e9:.2f}B" if abs(v) >= 1e9 else f"${v / 1e6:.1f}M"

    line = f"Quarter ending {cur['end']}{' (derived from the 10-K)' if cur['derived'] else ''}: revenue {money(cur['revenue'])}"
    if cur["revenue_yoy"] is not None:
        line += f" ({cur['revenue_yoy']:+.1f}% vs a year earlier)"
    line += f", net income {money(cur['net_income'])}"
    if cur["net_income_yoy"] is not None:
        line += f" ({cur['net_income_yoy']:+.1f}%)"
    if cur["eps_diluted"] is not None:
        line += f", diluted EPS ${cur['eps_diluted']:.2f}" + (f" ({cur['eps_yoy']:+.1f}%)" if cur["eps_yoy"] is not None else "")
    out = [line + "."]
    for k, name in (("gross_margin", "Gross margin"), ("operating_margin", "Operating margin"), ("net_margin", "Net margin")):
        if cur[k] is None:
            continue
        txt = f"{name} {cur[k]:.1f}%"
        if prev and prev[k] is not None:
            txt += f" ({cur[k] - prev[k]:+.1f} points vs the quarter before)"
        out.append(txt + ".")
    if cur["net_income"] is not None and cur["operating_income"] is not None and cur["net_income"] > cur["operating_income"]:
        out.append("Net income is above operating income: it includes gains outside the business (investments, tax "
                   "items). Check the 10-Q before reading it as growth.")
    return out


async def run(symbol: str, price: float | None) -> dict[str, Any]:
    found = await cik_for(symbol)
    if not found:
        return {"ok": False, "reason": f"{symbol} has no SEC company facts (ETF, fund or foreign issuer)."}
    cik, _title = found
    cf = await fetch("sec", FACTS_URL.format(cik=cik), headers=_headers(), cache_ttl=12 * 3600)
    res = analyse(dict(cf))
    res["changes"] = changes(res)
    dps = res["ttm"].get("dps")
    res["dividend_yield"] = dps / price if dps and price else None
    eps = res["ttm"].get("eps_diluted")
    res["pe_ttm"] = price / eps if price and eps and eps > 0 else None
    res["source"] = f"SEC XBRL company facts, CIK {cik:010d}"
    res["ok"] = True
    return res


def analyst_finding(res: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    if res is None:
        return na("analyst", "Earnings Analyst not run for this asset.")
    if not res.get("ok"):
        return na("analyst", res.get("reason", "No SEC facts."))
    rows = res["rows"]
    if not rows:
        return unavailable("analyst", "No quarterly rows in the SEC facts.")
    cur = rows[0]
    pts = list(res["changes"])
    if res.get("dividend_yield"):
        pts.append(f"Declared dividends over the last four quarters ${res['ttm']['dps']:.2f} a share "
                   f"(yield {res['dividend_yield']:.1%} at the current price).")
    stale = (date.today() - _d(cur["end"])).days > 150
    if stale:
        pts.append(f"The newest quarter in SEC's facts ends {cur['end']}: the data may lag a newer report.")
    one_off = cur["net_income"] is not None and cur["operating_income"] is not None and cur["net_income"] > cur["operating_income"]
    ry, ni, ey = cur["revenue_yoy"], cur["net_income"], cur["eps_yoy"]
    gm_up = len(rows) > 1 and cur["gross_margin"] is not None and rows[1]["gross_margin"] is not None and \
        cur["gross_margin"] > rows[1]["gross_margin"]
    stance, strength, summ = "neutral", 0.0, "Mixed or flat reported numbers."
    if ry is not None and ry > 3 and ni is not None and ni > 0 and (ey is None or ey > 0):
        stance, strength = "support", 0.55 + (0.15 if gm_up else 0.0) - (0.25 if one_off else 0.0)
        summ = f"Revenue {ry:+.1f}% year on year with positive net income" + (" (includes non-operating gains)." if one_off else ".")
    elif ry is not None and ry < -3 and ni is not None and ni < 0:
        stance, strength, summ = "contradict", 0.7, f"Revenue {ry:+.1f}% year on year and a net loss."
    elif ni is not None and ni < 0:
        stance, strength, summ = "contradict", 0.35, "The latest quarter is a net loss."
    if horizon == "day":
        stance, strength = "context", 0.0
        summ = "Context for a day trade: " + summ
    return finding("analyst", stance=stance, strength=strength, summary=summ + " Reported facts only - never 'cheap' or 'a buy'.",
                   points=pts, reliability="low" if stale else "high", data=res, source=res.get("source", ""),
                   as_of=cur["end"])
