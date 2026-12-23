"""News Monitor and Price Alerts.

Tag rules, important 8-K items, the 3% MOVING rule and the ring-once alert idea re-implemented from
trader-news/news.py and trader-alerts/alerts.py of github.com/Jakeschincariol/day-trader-skill (MIT).
Headlines are leads, not facts: the News Monitor never turns a headline into a buy signal; it can only warn.
"""

from __future__ import annotations

import email.utils
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from defusedxml.ElementTree import fromstring as safe_fromstring

from app.providers.http import fetch
from app.providers.stocks import YAHOO_HEADERS
from app.services import market_hours, sec_intel
from app.services.skills11.common import finding, na

YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
MOVE_PCT = 3.0
IMPORTANT_ITEMS = {"1.03", "1.05", "2.02", "2.04", "2.06", "3.01", "4.02", "5.01", "5.02"}
CRITICAL_ITEMS = {"1.03": "bankruptcy", "3.01": "delisting notice", "4.02": "past financials no longer reliable",
                  "1.05": "cybersecurity incident"}
KEYWORDS = [
    ("earnings", r"\bearnings\b|\bresults\b|\bEPS\b|\bguidance\b|\bforecast\b"),
    ("analyst", r"\bupgrade[sd]?\b|\bdowngrade[sd]?\b|price target|\boutperform\b|\bunderperform\b"),
    ("legal", r"\blawsuit\b|\bsued\b|\bprobe\b|\binvestigation\b|\bSEC charges\b|\bantitrust\b|\bjudge\b|\bcourt\b"),
    ("deal", r"\bacqui(?:re|res|red|sition)\b|\bmerger\b|\bbuyout\b|\btakeover\b|\bdeal\b"),
    ("capital", r"\bdividend\b|\bbuyback\b|\brepurchase\b|\bstock split\b|\boffering\b"),
    ("people", r"\bCEO\b|\bCFO\b|\bresign|\bsteps down\b|\bappoint"),
    ("risk", r"\brecall\b|\bbankrupt|\bdefault\b|\bdelist|\bhack|\bbreach\b|\boutage\b"),
    ("halt", r"\btrading (?:halt|pause|suspen)|\bhalt(?:s|ed)? (?:trading|shares)|\b(?:shares|stock|trading) (?:were |was |is )?halted\b"),
    ("regulatory", r"\bFDA\b|\bapproval\b|\bapproves\b|\bclinical\b|\bFTC\b|\bDOJ\b"),
    ("macro", r"\bFed\b|\bFOMC\b|\bCPI\b|\binflation\b|\bjobs report\b|\bpayrolls\b|\btariffs?\b|\bfutures\b"),
]


def tags_for(text: str) -> list[str]:
    return [label for label, rx in KEYWORDS if re.search(rx, text, re.I)]


def parse_rss(xml: str, ticker: str) -> list[dict[str, Any]]:
    try:
        root = safe_fromstring(xml)
    except Exception:  # noqa: BLE001 - a broken feed is reported as no items
        return []
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if not title:
            continue
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        t = None
        if pub:
            try:
                t = email.utils.parsedate_to_datetime(pub).astimezone(UTC)
            except (TypeError, ValueError):
                t = None
        summary = re.sub(r"<[^>]+>", " ", it.findtext("description") or "").strip()
        out.append({"kind": "headline", "ticker": ticker, "title": title, "link": link,
                    "time": t.isoformat() if t else None, "summary": summary[:300],
                    "tags": tags_for(f"{title} {summary}"), "source": "Yahoo Finance RSS"})
    return out


async def headlines(ticker: str) -> list[dict[str, Any]]:
    xml = await fetch("yahoo", YAHOO_RSS, params={"s": ticker, "region": "US", "lang": "en-US"},
                      headers=YAHOO_HEADERS, as_json=False, cache_ttl=900)
    return parse_rss(str(xml), ticker)


def dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for it in items:
        keys = [it.get("link") or "", re.sub(r"\W+", " ", it["title"].lower()).strip() + "|" + (it.get("time") or "")[:10]]
        if any(k and k in seen for k in keys):
            continue
        seen.update(k for k in keys if k)
        out.append(it)
    return out


async def collect(symbol: str, is_company: bool, prev_close: float | None, price: float | None) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        items += await headlines(symbol)
    except Exception as e:  # noqa: BLE001
        errors.append(f"Yahoo headlines unavailable: {type(e).__name__}")
    filings: list[dict[str, Any]] = []
    if is_company:
        try:
            cf = await sec_intel.company_filings(symbol)
            if cf.get("available"):
                for f in cf["filings"]:
                    if not f["form"].startswith("8-K"):
                        continue
                    age = (datetime.now(UTC).date() - datetime.fromisoformat(f["filed"]).date()).days
                    if age > 45:
                        break
                    its = [i for i in f["items"] if i != "9.01"]
                    filings.append({"kind": "filing", "ticker": symbol, "form": f["form"], "filed": f["filed"],
                                    "days_ago": age, "items": its,
                                    "titles": [sec_intel.ITEMS.get(i, ("", f"Item {i}"))[1] for i in its],
                                    "important": sorted(set(its) & IMPORTANT_ITEMS), "url": f["url"],
                                    "tags": (["earnings"] if "2.02" in its else []), "source": "SEC EDGAR"})
        except Exception as e:  # noqa: BLE001
            errors.append(f"SEC filings unavailable: {type(e).__name__}")
    items = dedupe(sorted(items, key=lambda x: x.get("time") or "", reverse=True))[:25]
    move = (price / prev_close - 1) * 100 if price and prev_close else None
    return {"headlines": items, "filings": filings, "move_pct": move,
            "moving": move is not None and abs(move) >= MOVE_PCT, "errors": errors}


def news_finding(n: dict[str, Any] | None) -> dict[str, Any]:
    if n is None:
        return na("news", "News not collected.")
    pts: list[str] = []
    critical = None
    contra = 0.0
    now = datetime.now(UTC)
    for f in n["filings"]:
        crit = [CRITICAL_ITEMS[i] for i in f["items"] if i in CRITICAL_ITEMS]
        label = ", ".join(f["titles"]) or f["form"]
        pts.append(f"{'! ' if f['important'] else ''}{f['form']} filed {f['filed']} ({f['days_ago']}d ago): {label}.")
        if crit and f["days_ago"] <= 30:
            critical = f"8-K filed {f['filed']}: {', '.join(crit)}."
    recent = [h for h in n["headlines"] if h.get("time") and now - datetime.fromisoformat(h["time"]) <= timedelta(days=7)]
    for h in n["headlines"][:8]:
        pts.append(f"{(h.get('time') or '')[:16].replace('T', ' ')} UTC - {h['title']}"
                   + (f" [{', '.join(h['tags'])}]" if h["tags"] else ""))
    halts = [h for h in recent if "halt" in h["tags"] and now - datetime.fromisoformat(h["time"]) <= timedelta(days=1)]
    if halts:
        critical = critical or f"Headline about a trading halt: {halts[0]['title']}"
    risky = [h for h in recent if {"legal", "risk"} & set(h["tags"])]
    if risky:
        contra = max(contra, 0.35)
        pts.append(f"{len(risky)} headline(s) in the last 7 days tagged legal or risk: read them before relying on the chart.")
    if n.get("move_pct") is not None:
        pts.append(f"Price {n['move_pct']:+.2f}% vs yesterday's close" + (" - MOVING." if n["moving"] else "."))
        if n["moving"] and not recent:
            pts.append("A move this size with no recent headline is worth noting too.")
    if n["errors"]:
        pts += n["errors"]
    if critical:
        return finding("news", stance="contradict", strength=0.9, summary=f"Critical event: {critical}", points=pts,
                       critical=critical, data=n, reliability="high", source="SEC EDGAR 8-K; Yahoo Finance RSS")
    if contra:
        return finding("news", stance="contradict", strength=contra, summary="Recent legal/risk headlines need reading.",
                       points=pts, data=n, source="SEC EDGAR 8-K; Yahoo Finance RSS")
    summ = ("No important filing or risk headline found." if (n["headlines"] or n["filings"])
            else "No news found for this ticker in the feeds.")
    return finding("news", stance="neutral", summary=summ + " Headlines are leads, not facts; good news is never a "
                   "buy signal on its own.", points=pts, data=n, reliability="medium" if not n["errors"] else "low",
                   source="SEC EDGAR 8-K; Yahoo Finance RSS",
                   missing=["headline feed"] if any("headlines" in e for e in n["errors"]) else [])


# ------------------------------------------------------------------ Price Alerts
def clock() -> dict[str, Any]:
    st = market_hours.status("XNYS")
    return {"state": st["state"], "is_open": st["is_open"], "next_open": st["next_open"],
            "next_close": st["next_close"], "early_close_today": st["early_close_today"], "reason": st["reason"]}


def alerts_finding(plan: dict[str, Any] | None, n: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    pts = []
    rules = []
    if n and n.get("move_pct") is not None and n["moving"]:
        pts.append(f"Rings: moved {n['move_pct']:+.2f}% from the previous close (3% rule).")
    if horizon == "day" and plan and plan.get("ok"):
        rules = [{"type": "stop", "price": plan["stop"]}, {"type": "target", "price": plan["target"]},
                 {"type": "time", "at": plan["flat_by"], "label": "flat by close"}]
        pts.append(f"Plan alerts: stop {plan['stop']}, target {plan['target']}, flat by {plan['flat_by']} "
                   "(each rings once; information, never an order).")
    c = clock()
    pts.append(f"NYSE is {c['state']}" + (f"; next open {c['next_open'][:16].replace('T', ' ')}" if not c["is_open"] else "."))
    return finding("alerts", stance="context", summary=pts[0], points=pts, data={"rules": rules, "clock": c},
                   reliability="high")
