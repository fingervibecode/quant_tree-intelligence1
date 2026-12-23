"""ETF and fund research (a QTI module, not one of the eleven skills - none of them analyses funds).

Sources, all official or price-based:
  * SEC N-PORT (monthly portfolio reports funds must file; the public copy is the quarter-end report, released
    with a lag of about 60 days): net assets, every holding with weight, country, currency, asset category, and the
    share class's monthly returns. Located through SEC's fund ticker map (company_tickers_mf.json) and the series'
    filing list.
  * Daily prices / NAVs (Yahoo, delayed; mutual funds price once a day at NAV): returns, volatility, drawdown,
    trading liquidity (ETFs) and tracking error against a benchmark ETF proxy.

Not available from free structured data and therefore never estimated: the expense ratio (it is in the fund's
prospectus - linked), GICS sector weights (sectors are matched from holdings to SEC company SIC codes, with the
coverage shown), and N-PORT for unit investment trusts such as SPY (they do not file N-PORT).
"""

from __future__ import annotations

import math
import re
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import UniverseSymbol
from app.providers.fundamentals import _headers
from app.providers.http import fetch
from app.services import intel_store
from app.services.skills11.common import finding

MF_MAP = "https://www.sec.gov/files/company_tickers_mf.json"
BROWSE = "https://www.sec.gov/cgi-bin/browse-edgar"

# symbol, kind, category, benchmark ETF proxy, keyword the official name must contain (guards against a wrong map)
CATALOG: list[dict[str, Any]] = [
    {"symbol": "VOO", "kind": "etf", "category": "S&P 500 ETF", "benchmark": "SPY", "expect": "500"},
    {"symbol": "IVV", "kind": "etf", "category": "S&P 500 ETF", "benchmark": "SPY", "expect": "500"},
    {"symbol": "SPY", "kind": "etf", "category": "S&P 500 ETF", "benchmark": None, "expect": "500"},
    {"symbol": "QQQ", "kind": "etf", "category": "Nasdaq-100 ETF", "benchmark": None, "expect": "QQQ"},
    {"symbol": "QQQM", "kind": "etf", "category": "Nasdaq-100 ETF", "benchmark": "QQQ", "expect": "100"},
    {"symbol": "XLK", "kind": "etf", "category": "Technology ETF", "benchmark": "VGT", "expect": "TECHNOLOGY"},
    {"symbol": "VGT", "kind": "etf", "category": "Technology ETF", "benchmark": "XLK", "expect": "INFORMATION TECHNOLOGY"},
    {"symbol": "SMH", "kind": "etf", "category": "Semiconductor ETF", "benchmark": "SOXX", "expect": "SEMICONDUCTOR"},
    {"symbol": "SOXX", "kind": "etf", "category": "Semiconductor ETF", "benchmark": "SMH", "expect": "SEMICONDUCTOR"},
    {"symbol": "BOTZ", "kind": "etf", "category": "AI & robotics ETF", "benchmark": "QQQ", "expect": "ROBOTICS"},
    {"symbol": "ROBO", "kind": "etf", "category": "AI & robotics ETF", "benchmark": "QQQ", "expect": "ROBO"},
    {"symbol": "AIQ", "kind": "etf", "category": "AI & robotics ETF", "benchmark": "QQQ", "expect": "INTELLIGENCE"},
    {"symbol": "XLE", "kind": "etf", "category": "Energy ETF", "benchmark": "VDE", "expect": "ENERGY"},
    {"symbol": "VDE", "kind": "etf", "category": "Energy ETF", "benchmark": "XLE", "expect": "ENERGY"},
    {"symbol": "XLV", "kind": "etf", "category": "Healthcare ETF", "benchmark": "VHT", "expect": "HEALTH"},
    {"symbol": "VHT", "kind": "etf", "category": "Healthcare ETF", "benchmark": "XLV", "expect": "HEALTH"},
    {"symbol": "SCHD", "kind": "etf", "category": "Dividend ETF", "benchmark": "VYM", "expect": "DIVIDEND"},
    {"symbol": "VYM", "kind": "etf", "category": "Dividend ETF", "benchmark": "SCHD", "expect": "DIVIDEND"},
    {"symbol": "DGRO", "kind": "etf", "category": "Dividend ETF", "benchmark": "VYM", "expect": "DIVIDEND"},
    {"symbol": "VWO", "kind": "etf", "category": "Emerging markets ETF", "benchmark": "EEM", "expect": "EMERGING"},
    {"symbol": "IEMG", "kind": "etf", "category": "Emerging markets ETF", "benchmark": "VWO", "expect": "EMERGING"},
    {"symbol": "EEM", "kind": "etf", "category": "Emerging markets ETF", "benchmark": "VWO", "expect": "EMERGING"},
    {"symbol": "BND", "kind": "etf", "category": "Bond ETF", "benchmark": "AGG", "expect": "BOND"},
    {"symbol": "AGG", "kind": "etf", "category": "Bond ETF", "benchmark": "BND", "expect": "BOND"},
    {"symbol": "TLT", "kind": "etf", "category": "Bond ETF", "benchmark": "AGG", "expect": "TREASURY"},
    {"symbol": "XLF", "kind": "etf", "category": "Sector ETF (financials)", "benchmark": "SPY", "expect": "FINANCIAL"},
    {"symbol": "XLI", "kind": "etf", "category": "Sector ETF (industrials)", "benchmark": "SPY", "expect": "INDUSTRIAL"},
    {"symbol": "XLU", "kind": "etf", "category": "Sector ETF (utilities)", "benchmark": "SPY", "expect": "UTILITIES"},
    {"symbol": "VFIAX", "kind": "fund", "category": "Index fund (S&P 500)", "benchmark": "SPY", "expect": "500"},
    {"symbol": "FXAIX", "kind": "fund", "category": "Index fund (S&P 500)", "benchmark": "SPY", "expect": "500"},
    {"symbol": "SWPPX", "kind": "fund", "category": "Index fund (S&P 500)", "benchmark": "SPY", "expect": "500"},
    {"symbol": "VTSAX", "kind": "fund", "category": "Index fund (total US market)", "benchmark": "VTI", "expect": "TOTAL"},
    {"symbol": "AGTHX", "kind": "fund", "category": "Actively managed fund (US growth)", "benchmark": "SPY", "expect": "GROWTH"},
    {"symbol": "FCNTX", "kind": "fund", "category": "Actively managed fund (US large cap)", "benchmark": "SPY", "expect": "CONTRAFUND"},
    {"symbol": "DODGX", "kind": "fund", "category": "Actively managed fund (US value)", "benchmark": "SPY", "expect": "STOCK"},
    {"symbol": "VTWAX", "kind": "fund", "category": "Global equity fund", "benchmark": "VT", "expect": "WORLD"},
    {"symbol": "VTIAX", "kind": "fund", "category": "Global equity fund (ex-US)", "benchmark": "VXUS", "expect": "INTERNATIONAL"},
    {"symbol": "VBTLX", "kind": "fund", "category": "Bond fund", "benchmark": "BND", "expect": "BOND"},
    {"symbol": "FXNAX", "kind": "fund", "category": "Bond fund", "benchmark": "AGG", "expect": "BOND"},
    {"symbol": "FSPTX", "kind": "fund", "category": "Technology fund", "benchmark": "XLK", "expect": "TECHNOLOGY"},
    {"symbol": "FSELX", "kind": "fund", "category": "Thematic fund (semiconductors)", "benchmark": "SOXX", "expect": "SEMICONDUCTOR"},
    {"symbol": "VGHCX", "kind": "fund", "category": "Thematic fund (health care)", "benchmark": "XLV", "expect": "HEALTH"},
]
BY_SYMBOL = {c["symbol"]: c for c in CATALOG}

SUFFIX = re.compile(r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|SA|NV|AG|SE|HOLDINGS?|GROUP|"
                    r"CLASS [A-C]|CL [A-C]|COMMON STOCK|COM|THE|NEW|DEL|DE)\b")
_name_map: dict[str, tuple[str, str | None]] | None = None


def norm(name: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", (name or "").upper().replace("&", " AND "))
    return " ".join(SUFFIX.sub(" ", s).split())


def name_map() -> dict[str, tuple[str, str | None]]:
    global _name_map
    if _name_map is None:
        with session_scope() as s:
            rows = s.execute(select(UniverseSymbol.symbol, UniverseSymbol.name, UniverseSymbol.sector)).all()
        m: dict[str, tuple[str, str | None]] = {}
        for sym, nm, sec in rows:
            m.setdefault(norm(nm), (sym, sec))
        _name_map = m
    return _name_map


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


async def _series_for(symbol: str) -> dict[str, Any] | None:
    mf = await fetch("sec", MF_MAP, headers=_headers(), cache_ttl=86400)
    f = mf["fields"]
    for r in mf["data"]:
        if r[f.index("symbol")] == symbol:
            return dict(zip(f, r, strict=False))
    return None


async def nport(symbol: str) -> dict[str, Any]:
    """Latest public N-PORT summary for a fund ticker (cached for a week)."""
    cached = intel_store.latest("fund_nport", symbol, max_age_s=7 * 86400)
    if cached:
        return cached
    ser = await _series_for(symbol)
    if not ser:
        return {"ok": False, "reason": f"{symbol} is not in SEC's fund ticker list (for example a unit investment "
                                       "trust such as SPY, which does not file N-PORT)."}
    atom = await fetch("sec", BROWSE, params={"action": "getcompany", "CIK": ser["seriesId"], "type": "NPORT-P",
                                              "count": "10", "output": "atom"}, headers=_headers(), as_json=False,
                       cache_ttl=86400)
    hrefs = re.findall(r"<filing-href>([^<]+)</filing-href>", str(atom))
    if not hrefs:
        return {"ok": False, "reason": "No public N-PORT filing found for this fund series."}
    folder = hrefs[0].rsplit("/", 1)[0]
    xml = await fetch("sec", f"{folder}/primary_doc.xml", headers=_headers(), as_json=False)
    doc = parse_nport(str(xml), ser["classId"]) | {"ok": True, "series_id": ser["seriesId"], "class_id": ser["classId"],
                                                 "filing_url": hrefs[0],
                                                 "edgar_url": f"{BROWSE}?action=getcompany&CIK={ser['seriesId']}"}
    intel_store.save("fund_nport", doc, key=symbol)
    return doc


def parse_nport(xml: str, class_id: str) -> dict[str, Any]:  # noqa: C901, PLR0912
    from defusedxml.ElementTree import fromstring as safe_fromstring

    root = safe_fromstring(xml.encode("utf-8"))
    head: dict[str, Any] = {}
    returns: dict[str, float] = {}
    holdings: list[dict[str, Any]] = []
    for el in root.iter():
        t = _local(el.tag)
        if t in ("seriesName", "repPdEnd", "repPdDate", "totAssets", "netAssets") and t not in head:
            head[t] = (el.text or "").strip()
        elif t == "monthlyTotReturn" and el.get("classId") == class_id:
            for k in ("rtn1", "rtn2", "rtn3"):
                try:
                    returns[k] = float(el.get(k) or "")
                except ValueError:
                    pass
        elif t == "invstOrSec":
            h: dict[str, Any] = {}
            for c in el:
                ct = _local(c.tag)
                if ct in ("name", "title", "cusip", "curCd", "assetCat", "issuerCat", "invCountry"):
                    h[ct] = (c.text or "").strip()
                elif ct in ("pctVal", "valUSD"):
                    try:
                        h[ct] = float(c.text or "")
                    except ValueError:
                        pass
                elif ct == "identifiers":
                    for i in c:
                        if _local(i.tag) == "ticker" and i.get("value"):
                            h["ticker"] = i.get("value")
            if h.get("pctVal") is not None:
                holdings.append(h)
    w = np.array([max(0.0, h["pctVal"]) / 100 for h in holdings]) if holdings else np.array([])
    tot = float(w.sum()) if len(w) else 0.0

    def group(key: str) -> dict[str, float]:
        g: dict[str, float] = {}
        for h, wi in zip(holdings, w, strict=True):
            k = h.get(key) or "n/a"
            g[k] = g.get(k, 0.0) + float(wi)
        return dict(sorted(((k, round(v, 4)) for k, v in g.items()), key=lambda kv: -kv[1])[:12])

    nm = name_map()
    sectors: dict[str, float] = {}
    matched = eq_w = 0.0
    tickers: dict[str, float] = {}
    for h, wi in zip(holdings, w, strict=True):
        if h.get("assetCat") != "EC":
            continue
        eq_w += float(wi)
        hit = nm.get(norm(h.get("name") or ""))
        sym = h.get("ticker") or (hit[0] if hit else None)
        if hit:
            matched += float(wi)
            sectors[hit[1] or "Unknown"] = sectors.get(hit[1] or "Unknown", 0.0) + float(wi)
        if sym:
            tickers[sym.upper()] = tickers.get(sym.upper(), 0.0) + float(wi)
    top = sorted(holdings, key=lambda h: -h["pctVal"])[:10]
    sq = float((w ** 2).sum()) if len(w) else 0.0

    def f(x: str | None) -> float | None:
        try:
            return float(x) if x else None
        except ValueError:
            return None

    return {"series_name": head.get("seriesName"), "report_period_end": head.get("repPdDate"),
            "fiscal_year_end": head.get("repPdEnd"), "net_assets": f(head.get("netAssets")),
            "total_assets": f(head.get("totAssets")), "holdings": len(holdings),
            "top10": [{"name": h.get("name"), "pct": round(h["pctVal"] / 100, 4), "country": h.get("invCountry"),
                       "asset": h.get("assetCat")} for h in top],
            "top10_pct": round(sum(h["pctVal"] for h in top) / 100, 4),
            "effective_holdings": round(tot ** 2 / sq, 1) if sq else None,
            "countries": group("invCountry"), "currencies": group("curCd"), "asset_categories": group("assetCat"),
            "sectors_matched": {k: round(v / matched, 4) for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])}
            if matched else {},
            "sector_coverage": round(matched / eq_w, 3) if eq_w else None, "equity_weight": round(eq_w, 4),
            "ticker_weights": dict(sorted(tickers.items(), key=lambda kv: -kv[1])[:400]),
            "monthly_returns": returns,
            "notes": ["Holdings as of the report period end (public N-PORT, released ~60 days after the quarter).",
                      "Sector weights are matched from holding names to SEC company SIC sectors; coverage shown."]}


def price_metrics(df: pd.DataFrame, bench: pd.DataFrame | None, kind: str) -> dict[str, Any]:
    if df is None or df.empty or len(df) < 60:
        return {"ok": False}
    c = df["close"].astype(float)
    r = c.pct_change().dropna()
    last = c.index[-1]

    def ret(days: int) -> float | None:
        start = c[c.index <= last - timedelta(days=days)]
        if start.empty:
            return None
        years = days / 365.25
        tot = float(c.iloc[-1] / start.iloc[-1] - 1)
        return tot if years <= 1 else (1 + tot) ** (1 / years) - 1

    one = c[c.index > last - timedelta(days=365)]
    dd1 = float((one / one.cummax() - 1).min()) if len(one) > 5 else None
    five = c[c.index > last - timedelta(days=5 * 365)]
    dd5 = float((five / five.cummax() - 1).min()) if len(five) > 5 else None
    out: dict[str, Any] = {"ok": True, "as_of": last.date().isoformat(), "price": float(c.iloc[-1]),
                           "ret_1y": ret(365), "ret_3y_ann": ret(3 * 365), "ret_5y_ann": ret(5 * 365),
                           "vol_1y": float(r[r.index > last - timedelta(days=365)].std() * math.sqrt(252)),
                           "max_dd_1y": dd1, "max_dd_5y": dd5,
                           "history_years": round((last - c.index[0]).days / 365.25, 1),
                           "sma200": float(c.iloc[-200:].mean()) if len(c) >= 200 else None}
    if kind != "fund" and "volume" in df:
        out["adv_usd"] = float((df["close"] * df["volume"]).iloc[-20:].mean())
    if bench is not None and not bench.empty:
        br = bench["close"].astype(float).pct_change().dropna()
        j = pd.concat([r, br], axis=1, join="inner").dropna()
        j = j[j.index > last - timedelta(days=365)]
        if len(j) > 60:
            diff = j.iloc[:, 0] - j.iloc[:, 1]
            out["tracking_error_1y"] = float(diff.std() * math.sqrt(252))
            var = float(j.iloc[:, 1].var())
            out["beta_1y"] = float(j.cov().iloc[0, 1] / var) if var else None
            out["active_return_1y"] = float((1 + j.iloc[:, 0]).prod() - (1 + j.iloc[:, 1]).prod())
    return out


def overlap(weights: dict[str, float], held: list[str]) -> dict[str, Any]:
    hits = {s: w for s, w in weights.items() if s in {h.upper() for h in held}}
    return {"pct_in_paper_holdings": round(sum(hits.values()), 4), "symbols": hits}


def fund_finding(meta: dict[str, Any], np_doc: dict[str, Any] | None, pm: dict[str, Any], held: list[str]) -> dict[str, Any]:
    pts: list[str] = []
    missing = ["expense ratio (in the prospectus; not in free structured data - see the SEC filing list)"]
    sup = con = 0.0
    if np_doc and np_doc.get("ok"):
        na_ = np_doc.get("net_assets")
        pts.append(f"N-PORT ({np_doc.get('report_period_end')}): {np_doc.get('series_name')}, net assets "
                   f"${(na_ or 0) / 1e9:,.1f}B, {np_doc['holdings']} holdings, top-10 {np_doc['top10_pct']:.0%}, "
                   f"effective number of holdings {np_doc.get('effective_holdings')}.")
        ctry = ", ".join(f"{k} {v:.0%}" for k, v in list(np_doc["countries"].items())[:4])
        pts.append(f"Countries: {ctry}. Currencies: " + ", ".join(f"{k} {v:.0%}" for k, v in list(np_doc["currencies"].items())[:3]) + ".")
        if np_doc.get("sectors_matched"):
            pts.append("Sectors (matched, coverage " + f"{np_doc['sector_coverage']:.0%}): " +
                       ", ".join(f"{k} {v:.0%}" for k, v in list(np_doc["sectors_matched"].items())[:4]) + ".")
        if (na_ or 0) >= 1e9:
            sup += 0.25
        elif na_ is not None and na_ < 1e8:
            con += 0.4
            pts.append("Small fund (under $100M): higher risk of closure and wider trading spreads.")
        eff = np_doc.get("effective_holdings") or 0
        bondish = np_doc["asset_categories"].get("DBT", 0) > 0.5
        if eff >= 30 or bondish:
            sup += 0.2
        elif eff and eff < 15:
            con += 0.3
            pts.append("Concentrated: fewer than 15 effective holdings.")
        ov = overlap(np_doc.get("ticker_weights", {}), held)
        if ov["pct_in_paper_holdings"]:
            pts.append(f"Overlap: {ov['pct_in_paper_holdings']:.1%} of the fund is in stocks the paper portfolio already holds.")
    else:
        missing.append("holdings (" + ((np_doc or {}).get("reason") or "N-PORT not loaded") + ")")
    if pm.get("ok"):
        def p(x: float | None) -> str:
            return "n/a" if x is None else f"{x:+.1%}"
        pts.append(f"Price/NAV {meta.get('quality', '')}: 1y {p(pm['ret_1y'])}, 3y/yr {p(pm['ret_3y_ann'])}, "
                   f"5y/yr {p(pm['ret_5y_ann'])}; volatility {pm['vol_1y']:.0%}; worst 1y fall {p(pm['max_dd_1y'])}.")
        if pm.get("tracking_error_1y") is not None:
            pts.append(f"Versus its benchmark proxy: tracking error {pm['tracking_error_1y']:.2%}, beta "
                       f"{pm.get('beta_1y') or 0:.2f}, active return {p(pm.get('active_return_1y'))} over 1 year.")
        if pm["history_years"] >= 5:
            sup += 0.15
        else:
            missing.append("5 years of price history")
        if pm.get("ret_5y_ann") is not None and pm["ret_5y_ann"] < 0:
            con += 0.3
        if pm.get("max_dd_1y") is not None and pm["max_dd_1y"] < -0.35:
            con += 0.25
        if pm.get("sma200") and pm["price"] < pm["sma200"]:
            pts.append("Trading below its 200-day average.")
            con += 0.1
        if pm.get("adv_usd") is not None:
            pts.append(f"Average daily traded value ${pm['adv_usd'] / 1e6:,.0f}M.")
        elif meta.get("type") == "MUTUALFUND":
            pts.append("Mutual fund: bought and sold once a day at the closing NAV; no intraday liquidity.")
    else:
        missing.append("price history")
    net = sup - con
    stance = "support" if net > 0.15 else "contradict" if net < -0.15 else "neutral"
    return finding("fund", stance=stance, strength=min(1.0, abs(net)),
                   summary=("Structure supports long-term research" if stance == "support" else
                            "Structural concerns" if stance == "contradict" else "Neutral structure")
                   + " (size, diversification, history, drawdown). Past returns do not predict future returns.",
                   points=pts, missing=missing, reliability="high" if np_doc and np_doc.get("ok") else "medium",
                   data={"nport": {k: v for k, v in (np_doc or {}).items() if k != "ticker_weights"}, "prices": pm},
                   source="SEC N-PORT; Yahoo daily prices/NAV (delayed)")
