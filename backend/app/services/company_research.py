"""Deep company research: WHY a company might become more valuable, and what could break the thesis.

Sections (every finding carries its source, date and link; nothing is invented):
  * Financial health - point-in-time trends from SEC XBRL filings: revenue and earnings growth, free cash flow,
    margins, debt, cash, share dilution, cash runway; "temporarily struggling" vs "structurally weak" by explicit rules.
  * Valuation - versus the company's own 10-year history and sector peers (existing valuation engine).
  * Management & governance - SEC 8-K Item 5.02 officer/director changes (with excerpts), officers seen in Form 4
    filings, auditor changes / restatements, and the proxy statement. Previous-career track records are NOT
    available from a verified free source, so they are marked "not verified" with a link to the proxy statement
    instead of being guessed. A new CEO is never treated as automatically positive.
  * Partnerships, contracts, M&A - SEC 8-K Items 1.01 / 1.02 / 2.01 (binding by definition, company-deemed material)
    and news headlines (marked as unconfirmed unless the company itself published them).
  * Corporate news intelligence - each headline classified by type, importance, reliability, business impact and the
    observed price reaction.
  * Insider activity and >5% holders (Form 4, Schedule 13D/13G).
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import NewsItem
from app.providers.fundamentals import _headers as sec_headers
from app.providers.http import fetch
from app.reliability import as_utc, health, utcnow
from app.services import events, intel_store, market, sec_intel, valuation

ENGINE = "1.0"

# ------------------------------------------------------------------ news intelligence
NEWS_TYPES: list[tuple[str, str, str]] = [  # (key, label, regex)
    ("partnership", "Partnership / collaboration", r"\b(partner(s|ship|ed)?|collaborat\w*|alliance|teams? up|joint venture)\b"),
    ("contract", "Contract / order", r"\b(contract|order|deal|agreement|awarded|award|purchase order|supply agreement)\b"),
    ("government_contract", "Government contract", r"\b(department of (defense|energy)|pentagon|u\.s\. (army|navy|air force)|nasa|government contract|federal contract|dod)\b"),
    ("management_change", "Management change", r"\b(ceo|cfo|chief executive|chief financial|appoint\w*|resign\w*|steps down|names .* (president|chief)|successor)\b"),
    ("earnings", "Earnings result", r"\b(earnings|quarterly results|q[1-4] results|eps|revenue (rose|fell|grew|declined)|beats?|miss(es|ed)?)\b"),
    ("guidance", "Guidance change", r"\b(guidance|outlook|forecast|raises? (its )?(full[- ]year|annual)|cuts? (its )?(full[- ]year|annual))\b"),
    ("product_launch", "Product launch / technology", r"\b(launch\w*|unveil\w*|introduc\w*|new (product|platform|chip|model)|release[sd]?)\b"),
    ("regulatory", "Regulatory development", r"\b(fda|approval|approves?|sec probe|antitrust|regulator\w*|ftc|doj|clearance|recall)\b"),
    ("lawsuit", "Lawsuit / legal", r"\b(lawsuit|sued|sues|class action|litigation|settle\w*|verdict|court)\b"),
    ("m_and_a", "Merger / acquisition", r"\b(acquir\w*|acquisition|merger|merge|takeover|buyout|to buy)\b"),
    ("buyback", "Share buyback", r"\b(buyback|repurchase)\b"),
    ("capital_raise", "Capital raise / dilution", r"\b(offering|raises? \$|private placement|convertible|dilut\w*|share sale)\b"),
    ("insider", "Insider activity", r"\b(insider|director (buys|sells)|ceo (buys|sells))\b"),
    ("institutional", "Institutional holder", r"\b(stake|13f|13d|13g|activist|hedge fund)\b"),
]
SPECULATIVE = r"\b(reportedly|rumou?r\w*|sources? (say|said)|people familiar|in talks|considering|weighs?|could|may|might|exploring|potential)\b"
PRELIMINARY = r"\b(memorandum of understanding|mou|letter of intent|loi|non-binding|framework agreement|preliminary|in talks)\b"
PRESS_WIRES = ("business wire", "pr newswire", "globenewswire", "accesswire", "prnewswire", "newsfile")
MATERIAL = {"earnings", "guidance", "m_and_a", "management_change", "government_contract", "capital_raise", "regulatory",
            "lawsuit"}
AMOUNT = r"\$\s?\d[\d,.]*\s?(million|billion|bn|m|b)\b"


def classify_headline(headline: str, summary: str, source: str) -> dict[str, Any]:
    text = f"{headline} {summary}".lower()
    types = [(k, label) for k, label, rx in NEWS_TYPES if re.search(rx, text)]
    spec = bool(re.search(SPECULATIVE, text))
    prelim = bool(re.search(PRELIMINARY, text))
    wire = any(w in (source or "").lower() for w in PRESS_WIRES)
    amounts = re.findall(AMOUNT, f"{headline} {summary}", re.I)
    amt_txt = [m.group(0) for m in re.finditer(AMOUNT, f"{headline} {summary}", re.I)][:3]
    keys = {k for k, _ in types}
    importance = "potentially material" if keys & MATERIAL or amounts else "ordinary"
    if spec:
        reliability = "speculative (unconfirmed report)"
    elif wire:
        reliability = "company press release (official, but promotional)"
    else:
        reliability = "reported by a news outlet (not an official filing)"
    if "partnership" in keys or "contract" in keys:
        impact = ("Preliminary / non-binding: may never produce revenue." if prelim else
                  f"Could add revenue{' (amount mentioned: ' + ', '.join(amt_txt) + ')' if amt_txt else ''}; size "
                  "relative to the company's revenue decides whether it matters. Check for an 8-K Item 1.01 filing to "
                  "confirm it is binding and material.")
    elif "earnings" in keys or "guidance" in keys:
        impact = "Directly changes expectations for revenue and profit."
    elif "capital_raise" in keys:
        impact = "New shares dilute existing holders; cash raised can fund growth or cover losses."
    elif "lawsuit" in keys or "regulatory" in keys:
        impact = "Possible costs, delays or restrictions; the size is usually unknown at first."
    elif "management_change" in keys:
        impact = "Leadership changes can shift strategy; effect is uncertain until results show it."
    elif "m_and_a" in keys:
        impact = "Can change the company's size, growth and debt materially."
    else:
        impact = "Limited direct business impact expected."
    return {"types": [{"key": k, "label": label} for k, label in types] or [{"key": "general", "label": "General news"}],
            "importance": importance, "reliability": reliability, "speculative": spec, "preliminary": prelim,
            "amounts": amt_txt, "business_impact": impact,
            "note": "Positive news does not automatically mean the stock should be bought."}


def _reaction(symbol: str, published: Any) -> dict[str, Any] | None:
    df = market.load_candles(symbol, "1d")
    if len(df) < 25 or published is None:
        return None
    ts = pd.Timestamp(published)
    before = df[df.index < ts.normalize()]
    after = df[df.index >= ts.normalize()]
    if before.empty or after.empty:
        return None
    ref = float(before["close"].iloc[-1])
    last = float(df["close"].iloc[-1])
    day = float(after["close"].iloc[0] / ref - 1)
    typical = float(np.median(np.abs(before["close"].pct_change().tail(60).dropna()))) if len(before) > 20 else None
    return {"since_publication": last / ref - 1, "first_session": day, "typical_daily": typical,
            "already_reacted": bool(typical and abs(day) > 2 * typical),
            "text": (f"Moved {day:+.1%} in the first session ({'large' if typical and abs(day) > 2 * typical else 'normal'} "
                     f"vs a typical {typical:.1%} day) and {last / ref - 1:+.1%} since." if typical else
                     f"{last / ref - 1:+.1%} since publication.")}


def company_news(symbol: str, days: int = 45, limit: int = 25) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since).order_by(NewsItem.published_at.desc())
                         .limit(4000)).all()
        items = [(n.headline, n.summary or n.raw_summary, n.source, n.url, as_utc(n.published_at), n.tickers or [])
                 for n in rows if symbol in (n.tickers or [])][:limit]
    out = []
    for h, summ, src, url, pub, _t in items:
        c = classify_headline(h, summ or "", src)
        out.append({"headline": h, "source": src, "url": url, "published_at": pub.isoformat() if pub else None,
                    "classification": c, "reaction": _reaction(symbol, pub)})
    return out


# ------------------------------------------------------------------ financial health
def _pct(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0 or np.isnan(a) or np.isnan(b):
        return None
    return a / abs(b) - 1 if b < 0 else a / b - 1


def _val(h: pd.DataFrame, col: str, months_ago: int = 0) -> float | None:
    if h.empty or col not in h:
        return None
    s = h[col].dropna()
    if len(s) <= months_ago:
        return None
    v = s.iloc[-1 - months_ago]
    return None if pd.isna(v) else float(v)


def financial_health(h: pd.DataFrame) -> dict[str, Any]:
    if h.empty or len(h) < 13:
        return {"available": False, "reason": "Not enough reported SEC history to assess trends."}
    h = h.copy()
    h["shares"] = h["market_cap"] / h["price"]
    rev, rev_1y, rev_3y = _val(h, "revenue_ttm"), _val(h, "revenue_ttm", 12), _val(h, "revenue_ttm", 36)
    ni, ni_1y = _val(h, "net_income_ttm"), _val(h, "net_income_ttm", 12)
    fcf, fcf_1y = _val(h, "fcf_ttm"), _val(h, "fcf_ttm", 12)
    debt, debt_1y = _val(h, "debt"), _val(h, "debt", 12)
    cash, cash_1y = _val(h, "cash"), _val(h, "cash", 12)
    sh, sh_1y = _val(h, "shares"), _val(h, "shares", 12)
    rev_g = _pct(rev, rev_1y)
    cagr3 = ((rev / rev_3y) ** (1 / 3) - 1) if rev and rev_3y and rev_3y > 0 and rev > 0 else None
    nm = ni / rev if ni is not None and rev else None
    nm_1y = ni_1y / rev_1y if ni_1y is not None and rev_1y else None
    fcf_m = fcf / rev if fcf is not None and rev else None
    dil = _pct(sh, sh_1y)
    runway = (cash / -fcf) if fcf is not None and fcf < 0 and cash else None
    signals: list[dict[str, Any]] = []

    def sig(name: str, good: bool | None, text: str) -> None:
        signals.append({"name": name, "status": "positive" if good else "negative" if good is False else "neutral", "text": text})

    if rev_g is not None:
        sig("Revenue growth", rev_g > 0.03 if rev_g > 0.03 or rev_g < -0.03 else None, f"Trailing-12-month revenue {rev_g:+.1%} vs a year earlier.")
    if cagr3 is not None:
        sig("3-year revenue trend", cagr3 > 0.03 if abs(cagr3) > 0.03 else None, f"Revenue grew {cagr3:+.1%} per year over 3 years.")
    if ni is not None:
        sig("Profitability", ni > 0, f"Trailing net income ${ni / 1e6:,.0f}M" + (f" (net margin {nm:.1%})." if nm is not None else "."))
    if nm is not None and nm_1y is not None:
        sig("Margin trend", nm > nm_1y + 0.01 if abs(nm - nm_1y) > 0.01 else None, f"Net margin {nm:.1%} vs {nm_1y:.1%} a year ago.")
    if fcf is not None:
        sig("Free cash flow", fcf > 0, f"Trailing free cash flow ${fcf / 1e6:,.0f}M" + (f" ({fcf_m:.1%} of revenue)." if fcf_m is not None else "."))
    if debt is not None and debt_1y is not None and (debt or debt_1y):
        ch = _pct(debt, debt_1y)
        sig("Debt", (ch is not None and ch < -0.05) if ch is not None and abs(ch) > 0.05 else None,
            f"Debt ${debt / 1e6:,.0f}M vs ${debt_1y / 1e6:,.0f}M a year ago" + (f" ({ch:+.0%})." if ch is not None else "."))
    if cash is not None and debt is not None:
        sig("Net cash / net debt", cash >= debt, f"Cash ${cash / 1e6:,.0f}M vs debt ${debt / 1e6:,.0f}M.")
    if dil is not None:
        sig("Share dilution", dil < 0.01 if abs(dil) > 0.01 else None, f"Share count {dil:+.1%} over 12 months"
            + (" (buybacks)." if dil < -0.01 else " (dilution)." if dil > 0.02 else "."))
    if runway is not None:
        sig("Cash runway", runway > 2, f"Cash covers about {runway:.1f} years of the current cash burn.")
    pos = sum(1 for s in signals if s["status"] == "positive")
    neg = sum(1 for s in signals if s["status"] == "negative")
    improving = sum(1 for s in signals if s["name"] in ("Revenue growth", "Margin trend", "Debt", "Share dilution") and s["status"] == "positive")
    deteriorating = sum(1 for s in signals if s["name"] in ("Revenue growth", "Margin trend", "Debt", "Share dilution") and s["status"] == "negative")
    operating_worse = any(s["name"] in ("Revenue growth", "Margin trend", "Profitability") and s["status"] == "negative"
                          for s in signals)
    structurally_weak = bool(cagr3 is not None and cagr3 < 0 and (fcf is None or fcf < 0) and (nm is None or nm < 0)
                             and ((dil or 0) > 0.05 or (debt and debt_1y and debt > debt_1y)))
    temporarily = bool(not structurally_weak and ((rev_g is not None and rev_g < 0) or (nm is not None and nm_1y is not None and nm < nm_1y))
                       and (cagr3 or 0) > 0 and ((fcf or 0) > 0 or (runway or 0) >= 2))
    if structurally_weak:
        cls, why = "structurally_weak", ("Revenue has shrunk over three years, the company loses money and burns cash, and "
                                         "it is adding debt or shares to fund itself.")
    elif fcf is not None and fcf < 0 and runway is not None and runway < 1.5 and (nm is None or nm < 0.02):
        # Runway only matters for companies that do not earn money: a highly profitable company with negative free
        # cash flow is investing heavily (capex), not running out of cash.
        cls, why = "financially_distressed", f"Cash burn would exhaust cash in about {runway:.1f} years without new funding."
    elif temporarily:
        cls, why = "temporarily_struggling", ("Recent results weakened, but the multi-year trend is still positive and the "
                                              "company generates cash (or has ample runway).")
    elif improving >= 2 and deteriorating == 0:
        cls, why = "improving", "Growth, margins, debt or share count are moving in the right direction."
    elif deteriorating >= 2 and improving == 0 and operating_worse:
        cls, why = "deteriorating", "Several fundamentals are moving in the wrong direction."
    elif deteriorating >= 2 and improving == 0:
        cls, why = "stable", ("Operations are not weakening, but the balance sheet is: debt and/or share count are rising. "
                              "Watch how the new money is used.")
    else:
        cls, why = "stable", "No clear improvement or deterioration across the measured fundamentals."
    score = round(100 * (pos + 0.5 * (len(signals) - pos - neg)) / len(signals)) if signals else None
    return {"available": True, "classification": cls, "why": why, "score": score, "signals": signals,
            "metrics": {"revenue_ttm": rev, "revenue_growth_yoy": rev_g, "revenue_cagr_3y": cagr3, "net_income_ttm": ni,
                        "net_margin": nm, "net_margin_1y_ago": nm_1y, "fcf_ttm": fcf, "fcf_margin": fcf_m,
                        "fcf_1y_ago": fcf_1y, "debt": debt, "cash": cash, "cash_1y_ago": cash_1y,
                        "share_change_1y": dil, "cash_runway_years": runway,
                        "earnings_growth_yoy": _pct(ni, ni_1y) if ni and ni_1y and ni_1y > 0 else None},
            "guidance": "Forward guidance is published in the earnings press release (8-K exhibit 99.1), not in "
                        "structured SEC data; see the latest earnings release link in the events section.",
            "as_of": h.index[-1].date().isoformat(), "source": "SEC EDGAR XBRL companyfacts (point-in-time, as filed)"}


# ------------------------------------------------------------------ management
def management(events_: list[dict[str, Any]], insiders: dict[str, Any], proxy_url: str | None) -> dict[str, Any]:
    changes = [e for e in events_ if e["item"] == "5.02" and (e.get("days_ago") or 9999) <= 730]
    gov_flags = [e for e in events_ if e["item"] in ("4.01", "4.02", "5.01", "1.03", "3.01") and (e.get("days_ago") or 9999) <= 1095]
    officers: dict[str, str] = {}
    for t in insiders.get("transactions", []):
        if t.get("insider") and t.get("role") and t["role"] != "Other":
            officers.setdefault(t["insider"], t["role"])
    officer_buys = [t for t in insiders.get("transactions", []) if t["code"] == "P" and ("Officer" in t["role"] or "Chief" in t["role"] or "Director" in t["role"])]
    exec_change = [e for e in changes if re.search(r"chief executive|ceo|chief financial|cfo|president", (e.get("excerpt") or ""), re.I)]
    if any(e["item"] == "4.02" for e in gov_flags):
        status, why = "negative", "The company reported that earlier financial statements cannot be relied upon (restatement)."
    elif any(e["item"] in ("1.03", "3.01") for e in gov_flags):
        status, why = "negative", "Bankruptcy or listing-compliance filings in the last three years."
    elif exec_change and (exec_change[0].get("days_ago") or 9999) <= 365:
        status, why = "uncertain", ("Senior leadership changed within the last year. A new leader is not automatically "
                                    "positive: the effect shows only in later results.")
    elif officer_buys:
        status, why = "positive", "Officers or directors bought shares on the open market with their own money."
    elif changes:
        status, why = "neutral", "Director/officer changes were filed, none flagged as CEO/CFO changes in the excerpts."
    else:
        status, why = "neutral", "No officer or director changes filed in the last two years."
    return {"status": status, "why": why, "changes": changes, "governance_flags": gov_flags,
            "officers_seen_in_form4": [{"name": k, "role": v} for k, v in list(officers.items())[:12]],
            "track_record": {"verified": False,
                             "text": "Previous-company track records are not verified automatically: QTI has no reliable, "
                                     "free biography source and will not guess. The proxy statement's executive-officer "
                                     "section lists each officer's background.", "proxy_url": proxy_url}}


# ------------------------------------------------------------------ developments (partnerships / contracts / M&A)
def developments(events_: list[dict[str, Any]], news: list[dict[str, Any]]) -> dict[str, Any]:
    filed = []
    for e in events_:
        if e["category"] in ("partnership_contract", "m_and_a", "financing", "dilution", "capital_raise", "restructuring") \
                and (e.get("days_ago") or 9999) <= 540:
            amt = re.findall(AMOUNT, e.get("excerpt") or "", re.I)
            filed.append({
                **e,
                "what": e["title"], "who": (e.get("excerpt") or "")[:260] or "See the filing.",
                "when": e["date"], "binding": e.get("binding"), "officially_confirmed": True,
                "financially_significant": ("The company deemed it material (8-K Item 1.01/2.01 requirement)."
                                            if e["item"] in ("1.01", "2.01", "1.02") else e.get("materiality")),
                "amounts_mentioned": [m.group(0) for m in re.finditer(AMOUNT, e.get("excerpt") or "", re.I)][:3] if amt else [],
                "impact": e["explanation"],
            })
    reported = [n for n in news if any(t["key"] in ("partnership", "contract", "government_contract", "m_and_a", "product_launch")
                                       for t in n["classification"]["types"])]
    material = [f for f in filed if f["item"] in ("1.01", "2.01")]
    return {"filed": filed, "reported_in_news": reported[:10],
            "summary": (f"{len(material)} binding, company-deemed material agreement/transaction filing(s) in 18 months."
                        if material else "No material definitive agreements (8-K Item 1.01) filed in 18 months.")
                       + (f" {len(reported)} partnership/contract/product headline(s) in the news (not confirmed by a "
                          "filing unless listed above)." if reported else ""),
            "rule": "Filed 8-K Item 1.01 agreements are binding and material by the company's own judgement; news "
                    "announcements are treated as promotional until a filing confirms them."}


# ------------------------------------------------------------------ main
async def research(symbol: str, refresh: bool = False) -> dict[str, Any]:
    symbol = symbol.upper().strip()
    if not refresh:
        hit = intel_store.latest("company_research", symbol, max_age_s=12 * 3600)
        if hit:
            return hit
    co = await sec_intel.company_filings(symbol)
    out: dict[str, Any] = {"symbol": symbol, "generated_at": utcnow().isoformat(), "engine_version": ENGINE,
                           "horizon": "long_term"}
    if not co.get("available"):
        out.update(available=False, reason=co.get("reason"))
        return out
    cik = co["cik"]
    out.update(available=True, company=co["title"], cik=cik, profile=co["profile"], edgar_url=co["edgar_url"])
    filings = co["filings"]
    errors: list[str] = []
    try:
        facts = await fetch("sec", valuation.SEC_FACTS.format(cik=cik), headers=sec_headers(), cache_ttl=12 * 3600)
        df = market.load_candles(symbol, "1d")
        if len(df) < 250:
            await market.sync_equity_candles(symbol, "1d")
            df = market.load_candles(symbol, "1d")
        closes = df["close"].copy()
        closes.index = pd.DatetimeIndex(closes.index.tz_convert("America/New_York").date)
        hist = valuation.history(facts, closes)
        out["financial_health"] = financial_health(hist)
        out["price"] = float(df["close"].iloc[-1]) if len(df) else None
    except Exception as e:  # noqa: BLE001
        health.failure("research:fundamentals", e, kind="job", symbol=symbol)
        errors.append(f"fundamentals: {e}"[:160])
        out["financial_health"] = {"available": False, "reason": str(e)[:160]}
    try:
        out["valuation"] = await valuation.relative_value(symbol)
    except Exception as e:  # noqa: BLE001
        errors.append(f"valuation: {e}"[:160])
        out["valuation"] = {"available": False, "reason": str(e)[:160]}
    try:
        evs = await sec_intel.corporate_events(filings[:250])
    except Exception as e:  # noqa: BLE001
        errors.append(f"filings: {e}"[:160])
        evs = []
    try:
        ins = await sec_intel.insider_activity(filings, cik)
    except Exception as e:  # noqa: BLE001
        errors.append(f"insiders: {e}"[:160])
        ins = {"transactions": [], "signal": "unknown", "summary": "Insider data unavailable."}
    try:
        own = await sec_intel.ownership_reports(filings, cik)
    except Exception as e:  # noqa: BLE001
        errors.append(f"13D/G: {e}"[:160])
        own = []
    news = company_news(symbol)
    proxy = next((f for f in filings if f["form"] == "DEF 14A"), None)
    out["management"] = management(evs, ins, proxy["url"] if proxy else None)
    out["developments"] = developments(evs, news)
    out["news"] = news
    out["smart_money"] = smart_money(ins, own)
    out["filings_timeline"] = [e for e in evs if (e.get("days_ago") or 9999) <= 365][:40]
    try:
        out["events"] = await events.company_events(symbol)
    except Exception as e:  # noqa: BLE001
        errors.append(f"events: {e}"[:160])
        out["events"] = {"available": False}
    out["errors"] = errors
    intel_store.save("company_research", out, key=symbol, version=ENGINE)
    return intel_store.latest("company_research", symbol) or out


def smart_money(ins: dict[str, Any], own: list[dict[str, Any]]) -> dict[str, Any]:
    activists = [o for o in own if o["activist_possible"]]
    holders = []
    for o in own:
        for h in o.get("holders") or []:
            holders.append({"name": h.get("name"), "percent": h.get("percent"), "shares": h.get("shares"),
                            "form": o["form"], "filed": o["filed"], "event_date": o.get("event_date"), "url": o["url"]})
    # Compare the same holder across reporting periods (newest first).
    trend = []
    seen: dict[str, dict[str, Any]] = {}
    for h in holders:
        nm = (h["name"] or "").lower()
        if not nm:
            continue
        if nm in seen and seen[nm].get("percent") is not None and h.get("percent") is not None:
            newer = seen[nm]
            if newer["percent"] == 0:
                direction = "below 5% / reporting change"
            else:
                direction = ("increased" if newer["percent"] > h["percent"] else "decreased" if newer["percent"] < h["percent"]
                             else "unchanged")
            trend.append({"name": h["name"], "from_pct": h["percent"], "to_pct": newer["percent"],
                          "from_filed": h["filed"], "to_filed": newer["filed"], "direction": direction})
        else:
            seen.setdefault(nm, h)
    inc = sum(1 for t in trend if t["direction"] == "increased")
    dec = sum(1 for t in trend if t["direction"] == "decreased")
    if activists:
        inst = "activist", f"{len(activists)} Schedule 13D filing(s): a large holder may seek to influence the company."
    elif inc > dec:
        inst = "increasing", f"{inc} large holder(s) reported a higher stake in a later filing than in an earlier one."
    elif dec > inc:
        inst = "decreasing", f"{dec} large holder(s) reported a lower stake in a later filing."
    else:
        inst = "no clear change", "No clear change in disclosed large holdings."
    ins_sig = ins.get("signal", "neutral")
    overall = ("positive" if ins_sig == "positive" or inst[0] in ("increasing",) else
               "caution" if ins_sig == "caution" or inst[0] == "decreasing" else "neutral")
    return {
        "overall": overall, "insider": ins, "large_holders": holders[:12], "holder_changes": trend,
        "institutional_trend": {"label": inst[0], "text": inst[1]}, "activists": activists,
        "delays": {"form4": "Filed within 2 business days of the trade (near-current).",
                   "13g": "Passive holders file within 45 days after quarter end (or 10 days after crossing 10%): delayed.",
                   "13d": "Filed within 5 business days of crossing 5% with activist intent.",
                   "13f": "Quarterly 13F institutional holdings (filed up to 45 days after quarter end) are not available "
                          "per company from a free official endpoint, so they are not shown or estimated."},
        "caveat": "A reported holding shows what an investor owned on the report date. It does not prove they intend to "
                  "buy more, and QTI never claims a famous investor is planning a purchase without a filing.",
    }
