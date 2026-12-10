"""Exchange calendars: regular / extended sessions, holidays and early closes, in each exchange's own time zone.

US equities (NYSE / Nasdaq) follow the NYSE holiday rules, computed by rule (no hard-coded year tables):
New Year's Day, Martin Luther King Jr. Day, Washington's Birthday, Good Friday, Memorial Day, Juneteenth (from 2022),
Independence Day, Labor Day, Thanksgiving and Christmas, with Saturday holidays observed on Friday and Sunday holidays
on Monday (except New Year's Day on a Saturday, which is not observed on the preceding Friday). Early closes (13:00 ET):
the day before Independence Day, the day after Thanksgiving and Christmas Eve, when they are trading days.

Other exchanges carry their regular hours and their fixed / Easter-based holidays. Ad-hoc closures (national days of
mourning, emergencies) cannot be derived by rule; they can be listed in EXTRA_CLOSURES.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.reliability import utcnow


def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th (1-based) weekday of a month; n = -1 for the last one. weekday: Monday=0."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    nxt = date(year + (month // 12), month % 12 + 1, 1)
    d = nxt - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def us_equity_holidays(year: int) -> dict[date, str]:
    h: dict[date, str] = {}
    ny = date(year, 1, 1)
    if ny.weekday() == 6:
        h[ny + timedelta(days=1)] = "New Year's Day (observed)"
    elif ny.weekday() != 5:  # NYSE does not observe a Saturday New Year's Day on the prior Friday
        h[ny] = "New Year's Day"
    h[nth_weekday(year, 1, 0, 3)] = "Martin Luther King Jr. Day"
    h[nth_weekday(year, 2, 0, 3)] = "Washington's Birthday"
    h[easter(year) - timedelta(days=2)] = "Good Friday"
    h[nth_weekday(year, 5, 0, -1)] = "Memorial Day"
    if year >= 2022:
        h[_observed(date(year, 6, 19))] = "Juneteenth National Independence Day"
    h[_observed(date(year, 7, 4))] = "Independence Day"
    h[nth_weekday(year, 9, 0, 1)] = "Labor Day"
    h[nth_weekday(year, 11, 3, 4)] = "Thanksgiving Day"
    h[_observed(date(year, 12, 25))] = "Christmas Day"
    return h


def us_equity_early_closes(year: int) -> dict[date, str]:
    hol = us_equity_holidays(year)
    out: dict[date, str] = {}
    candidates = {
        date(year, 7, 3): "Independence Day eve",
        nth_weekday(year, 11, 3, 4) + timedelta(days=1): "Day after Thanksgiving",
        date(year, 12, 24): "Christmas Eve",
    }
    for d, name in candidates.items():
        if d.weekday() < 5 and d not in hol:
            out[d] = name
    return out


def _fixed_and_easter(year: int, fixed: list[tuple[int, int, str]], easter_offsets: list[tuple[int, str]]) -> dict[date, str]:
    h = {date(year, m, d): n for m, d, n in fixed}
    e = easter(year)
    for off, n in easter_offsets:
        h[e + timedelta(days=off)] = n
    return {d: n for d, n in h.items() if d.weekday() < 5}


def lse_holidays(year: int) -> dict[date, str]:
    h = _fixed_and_easter(year, [], [(-2, "Good Friday"), (1, "Easter Monday")])
    ny = date(year, 1, 1)
    h[ny if ny.weekday() < 5 else ny + timedelta(days=7 - ny.weekday())] = "New Year's Day"
    h[nth_weekday(year, 5, 0, 1)] = "Early May bank holiday"
    h[nth_weekday(year, 5, 0, -1)] = "Spring bank holiday"
    h[nth_weekday(year, 8, 0, -1)] = "Summer bank holiday"
    xmas, boxing = date(year, 12, 25), date(year, 12, 26)
    if xmas.weekday() == 5:
        h[date(year, 12, 27)], h[date(year, 12, 28)] = "Christmas Day (substitute)", "Boxing Day (substitute)"
    elif xmas.weekday() == 6:
        h[boxing], h[date(year, 12, 27)] = "Boxing Day", "Christmas Day (substitute)"
    else:
        h[xmas] = "Christmas Day"
        h[boxing if boxing.weekday() < 5 else date(year, 12, 28)] = "Boxing Day"
    return h


def xetra_holidays(year: int) -> dict[date, str]:
    return _fixed_and_easter(
        year,
        [(1, 1, "New Year's Day"), (5, 1, "Labour Day"), (12, 24, "Christmas Eve"), (12, 25, "Christmas Day"),
         (12, 26, "St. Stephen's Day"), (12, 31, "New Year's Eve")],
        [(-2, "Good Friday"), (1, "Easter Monday")],
    )


@dataclass(frozen=True)
class Exchange:
    code: str
    name: str
    tz: str
    open: time
    close: time
    pre_open: time | None = None
    post_close: time | None = None
    early_close: time | None = None
    holidays: Any = None  # callable(year) -> dict[date, str]
    early_closes: Any = None
    note: str = ""
    extra_closures: dict[date, str] = field(default_factory=dict)


EXCHANGES: dict[str, Exchange] = {
    "XNYS": Exchange("XNYS", "New York Stock Exchange", "America/New_York", time(9, 30), time(16, 0), time(4, 0),
                     time(20, 0), time(13, 0), us_equity_holidays, us_equity_early_closes,
                     "Extended hours: pre-market 04:00-09:30 and after-hours 16:00-20:00 ET."),
    "XNAS": Exchange("XNAS", "Nasdaq", "America/New_York", time(9, 30), time(16, 0), time(4, 0), time(20, 0),
                     time(13, 0), us_equity_holidays, us_equity_early_closes,
                     "Follows the NYSE holiday schedule."),
    "XLON": Exchange("XLON", "London Stock Exchange", "Europe/London", time(8, 0), time(16, 30), None, None,
                     time(12, 30), lse_holidays, None, "Early close 12:30 on Christmas Eve / New Year's Eve not modeled."),
    "XETR": Exchange("XETR", "Deutsche Börse Xetra", "Europe/Berlin", time(9, 0), time(17, 30), None, None, None,
                     xetra_holidays, None, ""),
}
PRIMARY_US = "XNYS"


def _holiday(ex: Exchange, d: date) -> str | None:
    if d in ex.extra_closures:
        return ex.extra_closures[d]
    return (ex.holidays(d.year) if ex.holidays else {}).get(d)


def _early(ex: Exchange, d: date) -> str | None:
    return (ex.early_closes(d.year) if ex.early_closes else {}).get(d)


def is_trading_day(code: str, d: date) -> bool:
    ex = EXCHANGES[code]
    return d.weekday() < 5 and _holiday(ex, d) is None


def session_bounds(code: str, d: date) -> dict[str, datetime] | None:
    """Session boundaries (aware datetimes in the exchange zone) for a trading day, else None."""
    ex = EXCHANGES[code]
    if not is_trading_day(code, d):
        return None
    z = ZoneInfo(ex.tz)
    close = ex.early_close if (_early(ex, d) and ex.early_close) else ex.close
    out = {"open": datetime.combine(d, ex.open, z), "close": datetime.combine(d, close, z)}
    if ex.pre_open:
        out["pre_open"] = datetime.combine(d, ex.pre_open, z)
    if ex.post_close:
        # After an early close the after-hours session ends at 17:00 ET.
        out["post_close"] = datetime.combine(d, time(17, 0) if close != ex.close else ex.post_close, z)
    return out


def next_trading_day(code: str, d: date, include_today: bool = False) -> date:
    cur = d if include_today else d + timedelta(days=1)
    for _ in range(15):
        if is_trading_day(code, cur):
            return cur
        cur += timedelta(days=1)
    raise RuntimeError("no trading day within 15 days")


def status(code: str = PRIMARY_US, at: datetime | None = None) -> dict[str, Any]:
    """Current session of an exchange: pre | regular | post | closed, with the next transitions."""
    ex = EXCHANGES[code]
    now = (at or utcnow()).astimezone(ZoneInfo(ex.tz))
    today = now.date()
    b = session_bounds(code, today)
    state, reason = "closed", None
    if b is None:
        reason = _holiday(ex, today) or ("weekend" if today.weekday() >= 5 else "closed")
    elif b["open"] <= now < b["close"]:
        state = "regular"
    elif "pre_open" in b and b["pre_open"] <= now < b["open"]:
        state = "pre"
    elif "post_close" in b and b["close"] <= now < b["post_close"]:
        state = "post"
    else:
        reason = "outside trading hours"
    if b is not None and now < b["open"]:
        nxt_open = b["open"]
    else:
        nb = session_bounds(code, next_trading_day(code, today))
        assert nb is not None
        nxt_open = nb["open"]
    nxt_close = b["close"] if (b is not None and now < b["close"]) else None
    if nxt_close is None:
        nb = session_bounds(code, nxt_open.date())
        nxt_close = nb["close"] if nb else None
    early = _early(ex, today) if b is not None else None
    upcoming = []
    for i in range(1, 60):
        d = today + timedelta(days=i)
        name = _holiday(ex, d)
        if name and d.weekday() < 5:
            upcoming.append({"date": d.isoformat(), "name": name, "type": "holiday"})
        elif (e := _early(ex, d)) is not None:
            upcoming.append({"date": d.isoformat(), "name": e, "type": "early_close"})
    return {
        "exchange": code, "name": ex.name, "timezone": ex.tz, "local_time": now.isoformat(),
        "state": state, "is_open": state == "regular", "reason": reason,
        "early_close_today": early, "session_today": {k: v.isoformat() for k, v in b.items()} if b else None,
        "next_open": nxt_open.isoformat(), "next_close": nxt_close.isoformat() if nxt_close else None,
        "seconds_to_next_open": max(0.0, (nxt_open - now).total_seconds()) if state != "regular" else 0.0,
        "upcoming_closures": upcoming[:6], "note": ex.note,
    }


def all_status(at: datetime | None = None) -> list[dict[str, Any]]:
    return [status(c, at) for c in EXCHANGES]
