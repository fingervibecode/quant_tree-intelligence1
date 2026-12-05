"""Economic calendar from official publisher schedules:
  * BLS release calendar (ICS)  - CPI, Employment Situation, PPI, ...
  * BEA release calendar (ICS)  - GDP, Personal Income & Outlays (PCE), ...
  * Federal Reserve FOMC meeting calendar (federalreserve.gov HTML)
  * ECB Governing Council meeting calendar (ecb.europa.eu HTML)
Previous / latest values come from FRED series. Consensus ("expected") values require a licensed data source and
are reported as unavailable rather than invented."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from icalendar import Calendar
from sqlalchemy import select

from app.db import session_scope
from app.models import EconEvent
from app.providers.http import fetch
from app.providers.macro import fred_series
from app.reliability import as_utc, health, utcnow

NY = ZoneInfo("America/New_York")
BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
BEA_ICS = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
FOMC = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
ECB = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"

# (name pattern, importance, FRED series for previous/latest value, display transform)
KEY_RELEASES: list[tuple[str, str, str | None, str]] = [
    (r"^Consumer Price Index", "high", "CPIAUCSL", "mom_pct"),
    (r"^Employment Situation", "high", "PAYEMS", "diff"),
    (r"^Producer Price Index", "medium", None, ""),
    (r"^Job Openings and Labor Turnover Survey", "medium", None, ""),
    (r"^Gross Domestic Product", "high", "GDP", "qoq_saar_nominal"),
    (r"^Personal Income and Outlays", "high", "PCEPI", "mom_pct"),
    (r"^Real Earnings", "low", None, ""),
    (r"^U\.S\. International Trade in Goods and Services", "medium", None, ""),
    (r"^Employment Cost Index", "medium", None, ""),
]
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}


def classify_release(summary: str) -> tuple[str, str | None, str] | None:
    for pat, imp, series, tr in KEY_RELEASES:
        if re.search(pat, summary.strip(), re.I):
            return imp, series, tr
    return None


def parse_ics(raw: bytes, source: str, url: str) -> list[dict[str, Any]]:
    cal = Calendar.from_ical(raw)
    out = []
    for e in cal.walk("VEVENT"):
        summary = str(e.get("SUMMARY", "")).strip()
        cls = classify_release(summary)
        if not cls:
            continue
        start = e.decoded("DTSTART")
        if isinstance(start, datetime):
            dt = (start if start.tzinfo else start.replace(tzinfo=NY)).astimezone(UTC)
            known = True
        else:
            dt = datetime.combine(start, time(12, 0), NY).astimezone(UTC)
            known = False
        imp, series, _ = cls
        out.append({"uid": f"{source}:{e.get('UID') or summary}:{dt.date()}", "name": summary, "country": "US",
                    "scheduled_at": dt, "time_known": known, "importance": imp, "source": source, "source_url": url,
                    "series_id": series})
    return out


def parse_fomc(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for panel in soup.select("div.panel"):
        head = panel.select_one(".panel-heading")
        m = re.search(r"(20\d\d) FOMC Meetings", head.get_text(" ", strip=True) if head else "")
        if not m:
            continue
        year = int(m.group(1))
        for row in panel.select(".fomc-meeting"):
            mon_el, day_el = row.select_one(".fomc-meeting__month"), row.select_one(".fomc-meeting__date")
            if not mon_el or not day_el:
                continue
            mon_txt = mon_el.get_text(strip=True).lower().split("/")[-1]
            days = re.findall(r"\d+", day_el.get_text(strip=True))
            if mon_txt not in MONTHS or not days:
                continue
            last_day = int(days[-1])
            month = MONTHS[mon_txt]
            if "/" in mon_el.get_text() and len(days) == 2 and int(days[1]) < int(days[0]):
                month = MONTHS[mon_txt]
            d = date(year, month, last_day)
            # Statement released 2:00 p.m. ET on the final day (Fed's standard schedule).
            dt = datetime.combine(d, time(14, 0), NY).astimezone(UTC)
            sep = "*" in day_el.get_text()
            out.append({"uid": f"fomc:{d}", "name": "FOMC rate decision" + (" + Summary of Economic Projections" if sep else ""),
                        "country": "US", "scheduled_at": dt, "time_known": True, "importance": "high",
                        "source": "Federal Reserve", "source_url": FOMC, "series_id": "DFEDTARU"})
    return out


def parse_ecb(html: str) -> list[dict[str, Any]]:
    lines = BeautifulSoup(html, "html.parser").get_text("\n", strip=True).split("\n")
    out = []
    for a, b in zip(lines, lines[1:], strict=False):
        m = re.fullmatch(r"(\d\d)/(\d\d)/(20\d\d)", a)
        if m and "monetary policy meeting" in b.lower() and "non-monetary" not in b.lower() and "Day 1" not in b:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            # ECB publishes the decision at 14:15 CET on the final meeting day.
            dt = datetime.combine(d, time(14, 15), ZoneInfo("Europe/Berlin")).astimezone(UTC)
            out.append({"uid": f"ecb:{d}", "name": "ECB monetary policy decision", "country": "EA", "scheduled_at": dt,
                        "time_known": True, "importance": "high", "source": "European Central Bank", "source_url": ECB,
                        "series_id": None})
    return out


def _fmt(series: str, obs: list[tuple[datetime, float]], k: int) -> str | None:
    """Observation k-from-end formatted as the market usually quotes it."""
    if len(obs) < k + 2:
        return None
    (d1, v1), (_, v0) = obs[-1 - k], obs[-2 - k]
    period = d1.strftime("%b %Y") if series != "GDP" else f"Q{(d1.month - 1) // 3 + 1} {d1.year}"
    if series in ("CPIAUCSL", "PCEPI"):
        return f"{(v1 / v0 - 1) * 100:+.1f}% m/m ({period})"
    if series == "PAYEMS":
        return f"{v1 - v0:+,.0f}k jobs ({period})"
    if series == "GDP":
        return f"{((v1 / v0) ** 4 - 1) * 100:+.1f}% q/q SAAR nominal ({period})"
    if series == "DFEDTARU":
        return f"upper bound {v1:.2f}% (as of {d1:%Y-%m-%d})"
    return f"{v1} ({period})"


async def refresh_calendar() -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    status: dict[str, Any] = {}
    for name, coro in [
        ("BLS", lambda: fetch("bls", BLS_ICS, as_json=False)),
        ("BEA", lambda: fetch("bea", BEA_ICS, as_json=False)),
    ]:
        try:
            raw = await coro()
            evs = parse_ics(raw.encode() if isinstance(raw, str) else raw, name, BLS_ICS if name == "BLS" else BEA_ICS)
            events += evs
            status[name] = {"ok": True, "events": len(evs)}
            health.success(f"calendar:{name}", kind="calendar")
        except Exception as e:  # noqa: BLE001
            status[name] = {"ok": False, "error": str(e)[:200]}
            health.failure(f"calendar:{name}", e, kind="calendar")
    for name, url, parser in [("FOMC", FOMC, parse_fomc), ("ECB", ECB, parse_ecb)]:
        try:
            evs = parser(await fetch("calendar_html", url, as_json=False))
            if not evs:
                raise ValueError("page layout changed: no meetings parsed")
            events += evs
            status[name] = {"ok": True, "events": len(evs)}
            health.success(f"calendar:{name}", kind="calendar")
        except Exception as e:  # noqa: BLE001
            status[name] = {"ok": False, "error": str(e)[:200]}
            health.failure(f"calendar:{name}", e, kind="calendar")

    series_cache: dict[str, list[tuple[datetime, float]]] = {}
    for sid in {e["series_id"] for e in events if e.get("series_id")}:
        try:
            series_cache[sid] = await fred_series(sid)
        except Exception as e:  # noqa: BLE001
            health.failure("calendar:FRED", e, kind="calendar", series=sid)
    now = utcnow()
    horizon_past, horizon_future = now - timedelta(days=45), now + timedelta(days=120)
    events = [ev for ev in events if horizon_past <= ev["scheduled_at"] <= horizon_future]
    # For each series, the most recent past event's "actual" is the latest observation; earlier past events get none
    # (we don't have point-in-time vintages without a key, so we refuse to guess which release produced which print).
    latest_past: dict[str, str] = {}
    for ev in sorted(events, key=lambda x: x["scheduled_at"]):
        if ev["scheduled_at"] <= now and ev.get("series_id"):
            latest_past[ev["series_id"]] = ev["uid"]
    with session_scope() as s:
        for ev in events:
            sid = ev.get("series_id")
            obs = series_cache.get(sid or "", [])
            prev = act = None
            if obs and sid:
                if ev["scheduled_at"] > now:
                    prev = _fmt(sid, obs, 0)
                elif latest_past.get(sid) == ev["uid"]:
                    act, prev = _fmt(sid, obs, 0), _fmt(sid, obs, 1)
            row = s.scalar(select(EconEvent).where(EconEvent.uid == ev["uid"]))
            if row is None:
                row = EconEvent(uid=ev["uid"])
                s.add(row)
            for k in ("name", "country", "scheduled_at", "time_known", "importance", "source", "source_url", "series_id"):
                setattr(row, k, ev[k])
            row.previous_value, row.actual_value, row.expected_value = prev, act, None
    return {"events": len(events), "sources": status}


def event_dict(e: EconEvent) -> dict[str, Any]:
    return {
        "id": e.id, "name": e.name, "country": e.country, "scheduled_at": as_utc(e.scheduled_at).isoformat(),  # type: ignore[union-attr]
        "time_known": e.time_known, "importance": e.importance, "source": e.source, "source_url": e.source_url,
        "previous_value": e.previous_value, "expected_value": e.expected_value, "actual_value": e.actual_value,
        "unavailable": {"expected_value": "Consensus forecasts require a licensed data source; not available.",
                        **({"actual_value": "Published after release; or not mappable to a specific release"}
                           if e.actual_value is None else {})},
    }
