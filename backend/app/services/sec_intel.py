"""Corporate intelligence from official SEC EDGAR filings (data.sec.gov / sec.gov Archives; free, documented).

  * 8-K current reports, classified by item number (1.01 material definitive agreement, 5.02 officer/director
    changes, 2.02 results, 3.02 unregistered share sales, ...). The item number itself tells us what kind of event
    the company formally reported, whether it is binding (1.01 is, by definition) and that it is officially
    confirmed (it is a filing). For 1.01 / 5.02 / 2.01 a short excerpt of the filing text is extracted.
  * Form 4 insider transactions, parsed from the filing XML: name, role, transaction code, shares, price, date,
    and whether the trade was made under a Rule 10b5-1 pre-arranged plan (scheduled, not a fresh decision).
  * Schedule 13D / 13G beneficial-ownership reports (>5% holders; 13D = possible activist intent).
  * Capital raises (S-1, S-3, 424B prospectuses) and proxy statements (DEF 14A: management pay, board, governance).

Nothing is inferred beyond what the filing says. 13F institutional holdings are not available per company from a
free official endpoint and are reported as such rather than estimated."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET  # types only; parsing goes through defusedxml
from datetime import date
from typing import Any

from defusedxml.ElementTree import fromstring as safe_fromstring

from app.providers.fundamentals import _headers, cik_for
from app.providers.http import fetch
from app.reliability import health

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
FILING_INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"

# 8-K item -> (category, title, materiality, binding?, plain explanation)
ITEMS: dict[str, tuple[str, str, str, bool | None, str]] = {
    "1.01": ("partnership_contract", "Entry into a material definitive agreement", "material", True,
             "The company signed a binding agreement it considers material (e.g. a major contract, partnership, "
             "credit agreement or merger agreement). SEC rules require this filing within four business days."),
    "1.02": ("partnership_contract", "Termination of a material agreement", "material", True,
             "A material agreement was ended. This can remove expected revenue or financing."),
    "1.03": ("distress", "Bankruptcy or receivership", "material", None, "The company entered bankruptcy or receivership."),
    "1.05": ("risk", "Material cybersecurity incident", "material", None, "The company reported a material cybersecurity incident."),
    "2.01": ("m_and_a", "Completion of an acquisition or disposition", "material", True,
             "The company completed buying or selling a significant business or assets."),
    "2.02": ("earnings", "Results of operations (earnings release)", "material", None,
             "The company published quarterly or annual results (usually with a press release as exhibit 99.1)."),
    "2.03": ("financing", "New direct financial obligation", "material", True, "The company took on significant new debt or a similar obligation."),
    "2.05": ("restructuring", "Exit or disposal costs (restructuring)", "material", None, "The company committed to a restructuring with significant costs."),
    "2.06": ("risk", "Material impairment", "material", None, "The company wrote down the value of assets materially."),
    "3.01": ("risk", "Delisting notice or listing-rule failure", "material", None, "The exchange notified the company that it does not meet a listing rule."),
    "3.02": ("dilution", "Unregistered sale of equity securities", "material", True, "The company sold new shares privately: existing holders may be diluted."),
    "3.03": ("governance", "Material modification of shareholder rights", "material", None, "Shareholder rights changed."),
    "4.01": ("governance", "Change of auditor", "material", None, "The company changed its auditor; worth checking the reason given."),
    "4.02": ("risk", "Previously issued financials can no longer be relied upon", "material", None,
             "Earlier financial statements contain errors and will be restated - a serious warning sign."),
    "5.01": ("governance", "Change in control", "material", None, "Control of the company changed."),
    "5.02": ("management", "Departure / appointment of directors or officers", "material", None,
             "A director or senior officer left or was appointed, or executive pay arrangements changed."),
    "5.03": ("governance", "Amendment to articles or bylaws", "ordinary", None, "The company changed its charter or bylaws."),
    "5.07": ("governance", "Shareholder vote results", "ordinary", None, "Results of a shareholder meeting vote."),
    "7.01": ("announcement", "Regulation FD disclosure", "ordinary", None,
             "Information released to all investors at once (often a presentation or press release). Not necessarily material."),
    "8.01": ("announcement", "Other events", "ordinary", None,
             "An event the company chose to report (often a press release: product launch, partnership news, buyback). "
             "Voluntary: the company does not classify it as a required material event."),
}

CAPITAL_FORMS = {"S-1": "Registration of new securities (IPO or follow-on)", "S-3": "Shelf registration (can sell shares later)",
                 "S-3ASR": "Automatic shelf registration", "424B1": "Prospectus (offering)", "424B3": "Prospectus",
                 "424B4": "Final prospectus (priced offering)", "424B5": "Prospectus supplement (offering under shelf)",
                 "424B2": "Prospectus (debt/structured notes)"}
OWNERSHIP_FORMS = ("SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G",
                   "SCHEDULE 13G/A")

TX_CODES: dict[str, tuple[str, bool]] = {  # code -> (meaning, discretionary market decision?)
    "P": ("Open-market or private purchase", True),
    "S": ("Open-market or private sale", True),
    "A": ("Grant or award from the company", False),
    "M": ("Exercise / conversion of an option or award", False),
    "F": ("Shares withheld to pay tax or exercise price", False),
    "G": ("Gift", False),
    "D": ("Disposition back to the company", False),
    "C": ("Conversion of a derivative security", False),
    "X": ("Exercise of an in-the-money option", False),
    "J": ("Other acquisition or disposition", False),
    "W": ("Acquired or disposed by will / inheritance", False),
}


def _url(cik: int, acc: str, doc: str) -> str:
    return ARCHIVE.format(cik=cik, acc=acc.replace("-", ""), doc=doc)


async def submissions(cik: int) -> dict[str, Any]:
    return dict(await fetch("sec", SUBMISSIONS.format(cik=cik), headers=_headers(), cache_ttl=6 * 3600))


def recent_filings(sub: dict[str, Any], limit: int = 400) -> list[dict[str, Any]]:
    r = (sub.get("filings") or {}).get("recent") or {}
    cik = int(sub.get("cik") or 0)
    out = []
    for i, form in enumerate((r.get("form") or [])[:limit]):
        acc, doc = r["accessionNumber"][i], r["primaryDocument"][i]
        out.append({"form": form, "filed": r["filingDate"][i], "report_date": r.get("reportDate", [""] * (i + 1))[i],
                    "accepted": r.get("acceptanceDateTime", [""] * (i + 1))[i], "accession": acc, "document": doc,
                    "items": [x.strip() for x in (r.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()],
                    "description": r.get("primaryDocDescription", [""] * (i + 1))[i],
                    "url": _url(cik, acc, doc), "index_url": FILING_INDEX.format(cik=cik, acc=acc.replace("-", ""))})
    return out


def _days_ago(d: str) -> int | None:
    try:
        return (date.today() - date.fromisoformat(d[:10])).days
    except ValueError:
        return None


def classify_8k(f: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for it in f["items"]:
        if it in ("9.01",):
            continue  # exhibits only
        cat, title, mat, binding, expl = ITEMS.get(it, ("other", f"Item {it}", "ordinary", None, "Other 8-K item."))
        out.append({"item": it, "category": cat, "title": title, "materiality": mat, "binding": binding,
                    "explanation": expl, "confirmed": True, "source": f"SEC Form {f['form']} filed {f['filed']}",
                    "date": f["filed"], "url": f["url"], "days_ago": _days_ago(f["filed"])})
    return out


def _text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).replace("\ufffd", "'").strip()


def item_excerpt(text: str, item: str, n: int = 700) -> str | None:
    m = re.search(rf"Item\s*{re.escape(item)}\.?\s*(.{{0,{n + 200}}})", text, re.I)
    if not m:
        return None
    body = m.group(1)
    nxt = re.search(r"Item\s*\d\.\d\d", body[40:])
    if nxt:
        body = body[: 40 + nxt.start()]
    body = re.sub(r"^(Departure of Directors.*?Officers\s*\.?|Entry into a Material Definitive Agreement\.?|"
                  r"Termination of a Material Definitive Agreement\.?|Completion of Acquisition or Disposition of "
                  r"Assets\.?)\s*", "", body.strip(), flags=re.I)
    return (body[:n] + "...") if len(body) > n else body


async def excerpt(f: dict[str, Any], item: str) -> str | None:
    try:
        raw = await fetch("sec", f["url"], headers=_headers(), as_json=False, cache_ttl=7 * 24 * 3600)
    except Exception as e:  # noqa: BLE001
        health.failure("feed:sec_archive", e, kind="feed")
        return None
    return item_excerpt(_text(str(raw)), item)


def _x(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    v = el.find(path)
    return v.text.strip() if v is not None and v.text else None


def parse_form4(xml: str, f: dict[str, Any]) -> list[dict[str, Any]]:
    root = safe_fromstring(xml)
    owner = root.find("reportingOwner")
    rel = owner.find("reportingOwnerRelationship") if owner is not None else None
    roles = []
    if _x(rel, "isDirector") in ("1", "true"):
        roles.append("Director")
    if _x(rel, "isOfficer") in ("1", "true"):
        roles.append(_x(rel, "officerTitle") or "Officer")
    if _x(rel, "isTenPercentOwner") in ("1", "true"):
        roles.append("10% owner")
    plan_flag = _x(root, "aff10b5One") in ("1", "true")
    foot = " ".join((x.text or "") for x in root.iter("footnote"))
    plan = plan_flag or bool(re.search(r"10b5-1", foot))
    out = []
    for tx in root.iter("nonDerivativeTransaction"):
        code = _x(tx, "transactionCoding/transactionCode") or "?"
        shares = _x(tx, "transactionAmounts/transactionShares/value")
        price = _x(tx, "transactionAmounts/transactionPricePerShare/value")
        meaning, discretionary = TX_CODES.get(code, ("Other", False))
        sh = float(shares) if shares else None
        px = float(price) if price else None
        out.append({
            "insider": _x(owner, "reportingOwnerId/rptOwnerName") if owner is not None else None,
            "role": ", ".join(roles) or "Other", "code": code, "meaning": meaning,
            "acquired": _x(tx, "transactionAmounts/transactionAcquiredDisposedCode/value") == "A",
            "shares": sh, "price": px, "value": sh * px if sh and px else None,
            "owned_after": float(v) if (v := _x(tx, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")) else None,
            "transaction_date": _x(tx, "transactionDate/value"), "filed": f["filed"],
            "plan_10b5_1": plan, "discretionary": discretionary and not plan,
            "url": f["url"], "source": "SEC Form 4",
        })
    return out


async def insider_activity(filings: list[dict[str, Any]], cik: int, limit: int = 15) -> dict[str, Any]:
    f4 = [f for f in filings if f["form"] == "4"][:limit]
    txs: list[dict[str, Any]] = []
    errors = 0
    for f in f4:
        doc = re.sub(r"^xsl[^/]+/", "", f["document"])
        try:
            xml = await fetch("sec", _url(cik, f["accession"], doc), headers=_headers(), as_json=False,
                              cache_ttl=30 * 24 * 3600)
            txs.extend(parse_form4(str(xml), f))
        except Exception as e:  # noqa: BLE001
            errors += 1
            health.failure("feed:sec_form4", e, kind="feed")
    buys = [t for t in txs if t["code"] == "P"]
    sells = [t for t in txs if t["code"] == "S"]
    disc_sells = [t for t in sells if t["discretionary"]]
    buy_val = sum(t["value"] or 0 for t in buys)
    sell_val = sum(t["value"] or 0 for t in disc_sells)
    if buys and buy_val > sell_val:
        signal, text = "positive", (f"{len(buys)} open-market insider purchase(s) worth ${buy_val:,.0f} in the latest "
                                    f"{len(f4)} Form 4 filings. Insiders buying with their own money is one of the "
                                    "more informative public signals, though not a guarantee.")
    elif disc_sells and not buys:
        signal, text = "caution", (f"{len(disc_sells)} discretionary insider sale(s) (not under a 10b5-1 plan) worth "
                                   f"${sell_val:,.0f}, and no purchases. Insiders sell for many reasons (taxes, "
                                   "diversification), so this is a mild caution, not a sell signal.")
    elif sells:
        signal, text = "neutral", (f"{len(sells)} sale(s), {len(sells) - len(disc_sells)} of them under pre-arranged "
                                   "10b5-1 plans (scheduled in advance, little information). No open-market purchases.")
    else:
        signal, text = "neutral", "No open-market insider purchases or sales in the latest filings (only grants, "\
                                  "exercises or tax withholding, which are routine)."
    return {"transactions": txs, "filings_checked": len(f4), "errors": errors, "signal": signal, "summary": text,
            "open_market_buys": len(buys), "discretionary_sells": len(disc_sells), "buy_value": buy_val,
            "sell_value": sell_val,
            "note": "Form 4 must be filed within 2 business days of the trade, so this is near-current. Codes A/M/F "
                    "(grants, exercises, tax withholding) are routine and not treated as buying or selling decisions."}


def parse_13g_xml(xml: str) -> dict[str, Any]:
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", xml)
    xml = re.sub(r"<(/?)\w+:", r"<\1", xml)
    root = safe_fromstring(xml)
    people = []
    for p in root.iter("coverPageHeaderReportingPersonDetails"):
        pct = _x(p, "classPercent") or _x(p, "percentOfClass")
        people.append({"name": _x(p, "reportingPersonName"), "percent": float(pct) if pct else None,
                       "shares": float(v) if (v := _x(p, "reportingPersonBeneficiallyOwnedAggregateNumberOfShares")) else None,
                       "type": _x(p, "typeOfReportingPerson")})
    if not people:
        for p in root.iter("reportingPersonInfo"):
            pct = _x(p, "percentOfClass")
            people.append({"name": _x(p, "reportingPersonName"), "percent": float(pct) if pct else None,
                           "shares": float(v) if (v := _x(p, "aggregateAmountOwned")) else None, "type": _x(p, "typeOfReportingPerson")})
    return {"event_date": _x(root, ".//eventDateRequiresFilingThisStatement") or _x(root, ".//dateOfEvent"),
            "holders": people}


async def ownership_reports(filings: list[dict[str, Any]], cik: int, limit: int = 8) -> list[dict[str, Any]]:
    rows = [f for f in filings if f["form"] in OWNERSHIP_FORMS][:limit]
    out = []
    for f in rows:
        activist = "13D" in f["form"]
        item: dict[str, Any] = {
            "form": f["form"], "filed": f["filed"], "url": f["url"], "index_url": f["index_url"],
            "activist_possible": activist, "amendment": f["form"].endswith("/A"),
            "meaning": ("Schedule 13D: a holder above 5% who may seek to influence the company (activist intent "
                        "possible)." if activist else "Schedule 13G: a passive holder above 5% (typically index funds "
                        "or institutions)."),
            "holders": [], "event_date": None,
        }
        if f["document"].endswith(".xml"):
            doc = re.sub(r"^xsl[^/]+/", "", f["document"])
            try:
                xml = await fetch("sec", _url(cik, f["accession"], doc), headers=_headers(), as_json=False,
                                  cache_ttl=30 * 24 * 3600)
                item.update(parse_13g_xml(str(xml)))
                if item["holders"] and all((h.get("percent") or 0) == 0 for h in item["holders"]):
                    item["meaning"] += " This amendment reports 0%: the holder is no longer above 5% (exit or reporting change)."
            except Exception as e:  # noqa: BLE001
                health.failure("feed:sec_13g", e, kind="feed")
        out.append(item)
    return out


async def corporate_events(filings: list[dict[str, Any]], max_excerpts: int = 4) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for f in filings:
        if f["form"] in ("8-K", "8-K/A", "6-K"):
            for ev in classify_8k(f):
                ev["_filing"] = f
                events.append(ev)
        elif f["form"] in CAPITAL_FORMS:
            events.append({"item": f["form"], "category": "capital_raise", "title": CAPITAL_FORMS[f["form"]],
                           "materiality": "material" if f["form"] in ("S-1", "424B4", "424B5", "424B1") else "ordinary",
                           "binding": None, "confirmed": True, "date": f["filed"], "url": f["url"],
                           "days_ago": _days_ago(f["filed"]), "source": f"SEC Form {f['form']} filed {f['filed']}",
                           "explanation": "A securities registration or prospectus. New shares increase the share "
                                          "count (dilution); debt prospectuses (424B2) are usually routine for large "
                                          "companies."})
        elif f["form"] == "DEF 14A":
            events.append({"item": "DEF 14A", "category": "governance", "title": "Proxy statement (annual meeting)",
                           "materiality": "ordinary", "binding": None, "confirmed": True, "date": f["filed"],
                           "url": f["url"], "days_ago": _days_ago(f["filed"]),
                           "source": f"SEC DEF 14A filed {f['filed']}",
                           "explanation": "Describes the board, executive pay, governance and the shareholder-meeting "
                                          "agenda. The best official source for management background."})
    done = 0
    for ev in events:
        f = ev.pop("_filing", None)
        if f is not None and ev["item"] in ("1.01", "5.02", "2.01", "1.02") and done < max_excerpts and (ev["days_ago"] or 999) <= 730:
            ev["excerpt"] = await excerpt(f, ev["item"])
            done += 1
    return events


async def company_filings(symbol: str) -> dict[str, Any]:
    found = await cik_for(symbol)
    if not found:
        return {"available": False, "reason": f"{symbol} is not in the SEC company list (ETF, index, crypto or foreign "
                                              "issuer without SEC filings)."}
    cik, title = found
    sub = await submissions(cik)
    filings = recent_filings(sub)
    return {"available": True, "cik": cik, "title": title, "filings": filings,
            "profile": {k: sub.get(k) for k in ("name", "sicDescription", "stateOfIncorporation", "fiscalYearEnd",
                                                "exchanges", "category")},
            "edgar_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}"}
