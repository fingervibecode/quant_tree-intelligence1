"""Company fundamentals from SEC EDGAR XBRL "companyfacts" (official, free, documented at sec.gov/edgar/sec-api-documentation).

Only reported values are used. Where a quarter must be derived (Q4 = annual - Q1..Q3) it is labeled "derived".
Metrics that SEC filings do not contain (forward P/E, analyst estimates) are returned as unavailable."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.config import get_settings
from app.providers.http import DEFAULT_UA, fetch

SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    "net_income": ["NetIncomeLoss"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasic"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
}


def _headers() -> dict[str, str]:
    ua = get_settings().sec_user_agent or DEFAULT_UA
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}


async def cik_for(ticker: str) -> tuple[int, str] | None:
    d = await fetch("sec", SEC_TICKERS, headers=_headers(), cache_ttl=24 * 3600)
    t = ticker.upper()
    for row in d.values():
        if row["ticker"].upper() == t:
            return int(row["cik_str"]), str(row["title"])
    return None


def _entries(facts: dict[str, Any], tags: list[str], unit_pref: tuple[str, ...]) -> tuple[str | None, list[dict[str, Any]]]:
    gaap = facts.get("facts", {}).get("us-gaap", {})
    best: tuple[str | None, list[dict[str, Any]]] = (None, [])
    for tag in tags:
        units = gaap.get(tag, {}).get("units", {})
        for u in unit_pref:
            if u in units and units[u]:
                rows = [r for r in units[u] if r.get("form") in ("10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F")]
                # Prefer the tag with the most recent data.
                if rows and (not best[1] or max(r["end"] for r in rows) > max(r["end"] for r in best[1])):
                    best = (tag, rows)
    return best


def _days(r: dict[str, Any]) -> int:
    if "start" not in r:
        return 0
    return (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days


def _dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by: dict[tuple[str | None, str], dict[str, Any]] = {}
    for r in rows:
        k = (r.get("start"), r["end"])
        if k not in by or r.get("filed", "") > by[k].get("filed", ""):
            by[k] = r
    return sorted(by.values(), key=lambda r: r["end"])


def quarterly_series(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """3-month values, with Q4 derived from the annual figure when the filer only reported the year."""
    qs = [dict(r, derived=False) for r in _dedupe([r for r in rows if 80 <= _days(r) <= 100])]
    annual = _dedupe([r for r in rows if 350 <= _days(r) <= 380])
    have_ends = {q["end"] for q in qs}
    for a in annual:
        if a["end"] in have_ends:
            continue
        inside = [q for q in qs if q["start"] >= a["start"] and q["end"] <= a["end"]]
        if len(inside) == 3:
            qs.append({
                "start": max(q["end"] for q in inside), "end": a["end"], "val": a["val"] - sum(q["val"] for q in inside),
                "form": a.get("form"), "filed": a.get("filed"), "fy": a.get("fy"), "derived": True,
            })
    return sorted(qs, key=lambda r: r["end"])


def ttm(qs: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(qs) < 4:
        return None
    last4 = qs[-4:]
    span = (date.fromisoformat(last4[-1]["end"]) - date.fromisoformat(last4[0]["start"])).days
    if not 350 <= span <= 380:
        return None  # not contiguous: refuse to sum
    return {
        "value": sum(q["val"] for q in last4), "period_start": last4[0]["start"], "period_end": last4[-1]["end"],
        "includes_derived_quarter": any(q.get("derived") for q in last4),
    }


def latest_instant(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    inst = _dedupe([r for r in rows if "start" not in r])
    if not inst:
        return None
    r = inst[-1]
    return {"value": r["val"], "as_of": r["end"], "form": r.get("form"), "filed": r.get("filed")}


def compute_fundamentals(facts: dict[str, Any], price: float | None) -> dict[str, Any]:
    out: dict[str, Any] = {"entity": facts.get("entityName"), "metrics": {}, "quarters": []}
    m = out["metrics"]
    series: dict[str, list[dict[str, Any]]] = {}
    for key in ("revenue", "net_income", "gross_profit", "operating_income", "operating_cash_flow", "capex"):
        tag, rows = _entries(facts, TAGS[key], ("USD",))
        series[key] = quarterly_series(rows) if rows else []
        t = ttm(series[key])
        m[f"{key}_ttm"] = dict(t, tag=tag) if t else None
    tag, rows = _entries(facts, TAGS["eps_diluted"], ("USD/shares",))
    eps_q = quarterly_series(rows) if rows else []
    eps_ttm = ttm(eps_q)
    m["eps_diluted_ttm"] = dict(eps_ttm, tag=tag, note="sum of quarterly diluted EPS (approximation)") if eps_ttm else None
    if eps_q:
        q = eps_q[-1]
        m["eps_diluted_latest_quarter"] = {"value": q["val"], "period_end": q["end"], "derived": q.get("derived")}
    for key in ("long_term_debt", "cash"):
        tag, rows = _entries(facts, TAGS[key], ("USD",))
        li = latest_instant(rows) if rows else None
        m[key] = dict(li, tag=tag) if li else None
    rev = series["revenue"]
    if len(rev) >= 5:
        cur, prev = rev[-1], next((r for r in reversed(rev[:-1]) if r["end"][5:7] == rev[-1]["end"][5:7]), None)
        if prev and prev["val"]:
            m["revenue_growth_yoy"] = {
                "value": cur["val"] / prev["val"] - 1, "period_end": cur["end"], "vs_period_end": prev["end"],
            }
    def _ratio(a: str, b: str) -> dict[str, Any] | None:
        x, y = m.get(a), m.get(b)
        if x and y and y["value"]:
            return {"value": x["value"] / y["value"], "period_end": y["period_end"]}
        return None

    m["net_margin_ttm"] = _ratio("net_income_ttm", "revenue_ttm")
    m["gross_margin_ttm"] = _ratio("gross_profit_ttm", "revenue_ttm")
    m["operating_margin_ttm"] = _ratio("operating_income_ttm", "revenue_ttm")
    if m.get("operating_cash_flow_ttm") and m.get("capex_ttm"):
        m["free_cash_flow_ttm"] = {
            "value": m["operating_cash_flow_ttm"]["value"] - m["capex_ttm"]["value"],
            "period_end": m["operating_cash_flow_ttm"]["period_end"],
        }
    else:
        m["free_cash_flow_ttm"] = None
    shares = None
    dei = facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {})
    if dei.get("shares"):
        s = max(dei["shares"], key=lambda r: r["end"])
        shares = {"value": s["val"], "as_of": s["end"]}
    m["shares_outstanding"] = shares
    if price and shares:
        m["market_cap_computed"] = {"value": price * shares["value"], "note": "price x latest reported shares outstanding"}
    if price and eps_ttm and eps_ttm["value"] > 0:
        m["pe_ttm"] = {"value": price / eps_ttm["value"], "note": "price / TTM diluted EPS"}
    else:
        m["pe_ttm"] = None
    m["forward_pe"] = None
    m["analyst_estimates"] = None
    out["unavailable"] = {
        "forward_pe": "Requires analyst consensus estimates, not contained in SEC filings.",
        "analyst_estimates": "Not available from free official sources; configure a licensed data provider.",
    }
    out["quarters"] = [
        {"period_end": r["end"], "revenue": r["val"], "derived": r.get("derived", False)} for r in rev[-12:]
    ]
    return out


async def fundamentals(ticker: str, price: float | None) -> dict[str, Any]:
    found = await cik_for(ticker)
    if not found:
        return {"available": False, "reason": f"{ticker} not found in SEC company list (ETF/index/foreign?)"}
    cik, title = found
    facts = await fetch("sec", SEC_FACTS.format(cik=cik), headers=_headers(), cache_ttl=6 * 3600)
    out = compute_fundamentals(facts, price)
    out.update(
        available=True, cik=cik, title=title, source="SEC EDGAR XBRL companyfacts",
        source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}",
    )
    return out
