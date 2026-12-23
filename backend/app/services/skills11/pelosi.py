"""Pelosi Tracker: public House Periodic Transaction Reports (STOCK Act).

Index parsing and the PTR text parser re-implemented from trader-pelosi/ptr.py of
github.com/Jakeschincariol/day-trader-skill (MIT). Reads only the House Clerk's public files (no login, no
agreement). The Senate route of the original needs a person to accept an agreement on efdsearch.senate.gov and is
deliberately not automated. A disclosure is filed up to 45 days after the trade: it is context, never a signal.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argument list, no shell, timeout; runs only poppler's pdftotext
import tempfile
import zipfile
from datetime import date, timedelta
from typing import Any

from defusedxml.ElementTree import fromstring as safe_fromstring

from app.providers.http import client
from app.services import intel_store
from app.services.skills11.common import finding

INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
PTR_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc}.pdf"
UA = {"User-Agent": "QuantTreeIntelligence research (public STOCK Act disclosures)"}
TXN_TYPES = {"P": "purchase", "S": "sale", "S (partial)": "partial sale", "E": "exchange"}
OWNERS = {"SP": "spouse", "JT": "joint", "DC": "dependent child", "": "self"}
LATE_DAYS = 45
MAX_PDF_BYTES = 10_000_000

TXN = re.compile(
    r"^\s*(?:(?P<owner>SP|JT|DC)\s+)?(?P<asset>.*?)\s+(?P<type>S \(partial\)|P|S|E)\s+"
    r"(?P<date>\d{2}/\d{2}/\d{4})\s+(?P<notified>\d{2}/\d{2}/\d{4})\s+(?P<amount>\S.*?)\s*$")
LABELS = [
    ("status", re.compile(r"^\s*F(?:ILING)?\s+S(?:TATUS)?\s*:\s*(.*)$", re.I)),
    ("description", re.compile(r"^\s*D(?:ESCRIPTION)?\s*:\s*(.*)$", re.I)),
    ("account", re.compile(r"^\s*S(?:UBHOLDING)?\s+O(?:F)?\s*:\s*(.*)$", re.I)),
    ("location", re.compile(r"^\s*L(?:OCATION)?\s*:\s*(.*)$", re.I)),
]
PAGE_HEADER = re.compile(r"^\s*(ID\s+Owner\s+Asset|Type\s+Date\b|Type$|Date$|Gains >$|\$200\?$)", re.I)
END = re.compile(r"^\s*(\* For the complete|I CERTIFY|Digitally Signed|Filing ID #)", re.I)
AMOUNT = re.compile(r"\$([\d,]+)")
OPTION = re.compile(r"([\d,]+)\s+(call|put)\s+options?\b.*?strike price of \$([\d,.]+)"
                    r".*?expiration date of (\d{1,2}/\d{1,2}/\d{2,4})", re.I | re.S)


def iso(mdy: str | None) -> str | None:
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*$", mdy or "")
    if not m:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_index(data: bytes, year: int) -> list[dict[str, Any]]:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".xml")]
            if not names:
                return []
            data = z.read(names[0])
    root = safe_fromstring(data)
    out = []
    for m in root.iter("Member"):
        f = {c.tag: (c.text or "").strip() for c in m}
        name = " ".join(x for x in (f.get("Prefix"), f.get("First"), f.get("Last"), f.get("Suffix")) if x)
        y = int(f.get("Year") or year)
        out.append({"doc_id": f.get("DocID", ""), "type": f.get("FilingType", ""), "name": name,
                    "last": f.get("Last", ""), "district": f.get("StateDst", ""), "year": y,
                    "filed": iso(f.get("FilingDate", "")),
                    "url": PTR_URL.format(year=y, doc=f.get("DocID", "")) if f.get("FilingType") == "P" else None})
    out.sort(key=lambda r: (r["filed"] or "", r["doc_id"]), reverse=True)
    return out


def _finish(row: dict[str, Any], filed: str | None) -> dict[str, Any]:
    asset = " ".join(row.pop("_asset").split())
    tick = re.findall(r"\(([A-Z][A-Z0-9.\-/]{0,9})\)", asset)
    code = re.findall(r"\[([A-Z]{2})\]", asset)
    row["ticker"] = tick[-1] if tick else None
    row["asset_type"] = code[-1] if code else None
    name = re.sub(r"\s*\[[A-Z]{2}\]", "", asset)
    if tick:
        name = re.sub(r"\s*\(" + re.escape(tick[-1]) + r"\)", "", name)
    row["asset"] = name.strip(" -")
    row["amount"] = " ".join(row["amount"].split())
    row["description"] = " ".join((row.get("description") or "").split()) or None
    opt = OPTION.search(row["description"] or "")
    if opt:
        row["option"] = {"contracts": int(opt.group(1).replace(",", "")), "kind": opt.group(2).lower(),
                         "strike": float(opt.group(3).replace(",", "")), "expires": iso(opt.group(4))}
    if filed and row.get("date"):
        days = (date.fromisoformat(filed) - date.fromisoformat(row["date"])).days
        row["days_to_disclose"] = days
        row["late"] = days > LATE_DAYS
    return row


def parse_ptr_text(text: str, filed: str | None = None) -> dict[str, Any]:  # noqa: C901, PLR0912
    """Rows from `pdftotext -layout` output of a House PTR."""
    head: dict[str, Any] = {"name": None, "district": None, "filed": filed}
    rows: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    mode = None
    amount_open = False
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        m = re.match(r"^Name:\s+(.*)$", s)
        if m and not head["name"]:
            head["name"] = m.group(1).strip()
            continue
        m = re.match(r"^State/District:\s*(\S+)", s)
        if m:
            head["district"] = m.group(1)
            continue
        m = re.match(r"^Digitally Signed:.*?,\s*(\d{2}/\d{2}/\d{4})", s)
        if m:
            head["filed"] = head["filed"] or iso(m.group(1))
            continue
        t = TXN.match(line)
        if t and iso(t.group("date")):
            if cur:
                rows.append(cur)
            owner = t.group("owner") or ""
            cur = {"owner": owner, "owner_name": OWNERS.get(owner, owner), "_asset": t.group("asset"),
                   "type": t.group("type"), "type_name": TXN_TYPES.get(t.group("type"), t.group("type")),
                   "date": iso(t.group("date")), "notified": iso(t.group("notified")), "amount": t.group("amount")}
            amount_open = cur["amount"].endswith("-")
            mode = "asset"
            continue
        if cur is None:
            continue
        if not s:
            if mode in ("description", "asset"):
                mode = "labels" if mode == "description" or "[" in cur["_asset"] else mode
            continue
        if PAGE_HEADER.match(s):
            continue
        if END.match(s):
            mode = "labels"
            continue
        label = next(((k, rx.match(line)) for k, rx in LABELS if rx.match(line)), None)
        if label:
            key, lm = label
            assert lm is not None
            if key == "description":
                cur["description"] = lm.group(1).strip()
                mode = "description"
            else:
                mode = "labels"
            continue
        if mode == "asset":
            parts = re.split(r"\s{2,}", s)
            if amount_open and re.fullmatch(r"\$[\d,]+", parts[-1]):
                cur["amount"] += " " + parts.pop()
                amount_open = False
            if parts and parts[0]:
                cur["_asset"] += " " + " ".join(parts)
        elif mode == "description":
            cur["description"] = (cur.get("description") or "") + " " + s
    if cur:
        rows.append(cur)
    head["rows"] = [_finish(r, head["filed"]) for r in rows]
    return head


def pdftotext_available() -> bool:
    return shutil.which("pdftotext") is not None


def _pdf_text(data: bytes) -> str | None:
    exe = shutil.which("pdftotext")
    if not exe or len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF"):
        return None
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        out = subprocess.run([exe, "-layout", path, "-"], capture_output=True, timeout=60, check=False)  # noqa: S603  # nosec B603 - fixed args, no shell
        return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def _get(url: str) -> bytes:
    r = await client().get(url, headers=UA, timeout=60)
    r.raise_for_status()
    return r.content


async def refresh(days: int = 90, max_new: int = 40) -> dict[str, Any]:
    """Read the index (this year, and last year in the first quarter) and parse new PTRs (cached by document id)."""
    today = date.today()
    years = [today.year] + ([today.year - 1] if today.month <= 3 else [])
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for y in years:
        try:
            rows += parse_index(await _get(INDEX_URL.format(year=y)), y)
        except Exception as e:  # noqa: BLE001
            errors.append(f"House index {y} unavailable: {type(e).__name__}")
    cutoff = (today - timedelta(days=days)).isoformat()
    ptrs = [r for r in rows if r["type"] == "P" and (r["filed"] or "") >= cutoff]
    can_parse = pdftotext_available()
    parsed = 0
    for r in ptrs:
        if not can_parse or parsed >= max_new or intel_store.latest("pelosi_ptr", r["doc_id"]):
            continue
        try:
            text = await asyncio.to_thread(_pdf_text, await _get(r["url"]))
            doc = parse_ptr_text(text, r["filed"]) if text else {"rows": [], "unreadable": True}
            intel_store.save("pelosi_ptr", doc | {"doc_id": r["doc_id"], "member": r["name"], "url": r["url"]},
                             key=r["doc_id"])
            parsed += 1
            await asyncio.sleep(0.5)
        except Exception as e:  # noqa: BLE001
            errors.append(f"PTR {r['doc_id']}: {type(e).__name__}")
    trades: list[dict[str, Any]] = []
    for r in ptrs:
        ptr = intel_store.latest("pelosi_ptr", r["doc_id"])
        for t in (ptr or {}).get("rows", []):
            trades.append(t | {"member": r["name"], "district": r["district"], "filed": r["filed"],
                               "doc_id": r["doc_id"], "url": r["url"]})
    out = {"filings": ptrs[:200], "trades": trades, "parsed_new": parsed, "pdf_parsing": can_parse, "errors": errors,
           "window_days": days, "source": "House Clerk public disclosures (disclosures-clerk.house.gov)",
           "caveat": "Disclosures are filed up to 45 days after the trade. They say what a member (or spouse) traded "
                     "weeks ago - not inside information and not what anyone will buy next.",
           "senate": "Senate reports (efdsearch.senate.gov) require accepting an agreement in a browser; not automated."}
    intel_store.save("pelosi_index", out)
    return out


def for_ticker(symbol: str, idx: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not idx:
        return []
    return [t for t in idx.get("trades", []) if (t.get("ticker") or "").upper() == symbol.upper()]


def pelosi_finding(symbol: str, idx: dict[str, Any] | None) -> dict[str, Any]:
    if not idx:
        return finding("pelosi", status="unavailable", stance="context", summary="House disclosures not loaded yet.",
                       reliability="low")
    hits = for_ticker(symbol, idx)
    pts = []
    for t in hits[:6]:
        kind = "options" if t.get("option") else "shares"
        pts.append(f"{t['member']} ({t.get('owner_name') or 'self'}) - {t.get('type_name')} of {symbol} {kind}, traded "
                   f"{t.get('date')}, {t.get('amount')}, disclosed {t.get('days_to_disclose', '?')} days later"
                   + (" (LATE)" if t.get("late") else "") + f". Doc {t['doc_id']}.")
    if not idx.get("pdf_parsing"):
        pts.append("PDF parsing is off (pdftotext not installed): only the filing list is available, not tickers.")
    summ = (f"{len(hits)} House disclosure row(s) mention {symbol} in the last {idx.get('window_days', 90)} days."
            if hits else f"No House disclosure in the last {idx.get('window_days', 90)} days mentions {symbol}.")
    return finding("pelosi", stance="context", summary=summ + " Context only, never a signal.",
                   points=pts + [idx["caveat"]], data={"trades": hits[:10]}, reliability="high" if hits else "medium",
                   source=idx.get("source", ""))
