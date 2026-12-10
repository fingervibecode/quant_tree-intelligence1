from datetime import UTC, date, datetime

from app.services import market_hours as mh


def test_easter_known_dates() -> None:
    assert mh.easter(2024) == date(2024, 3, 31)
    assert mh.easter(2025) == date(2025, 4, 20)
    assert mh.easter(2026) == date(2026, 4, 5)


def test_us_holidays_2026() -> None:
    h = mh.us_equity_holidays(2026)
    expected = {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
                date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25)}
    assert set(h) == expected  # July 4 2026 is a Saturday -> observed Friday July 3


def test_saturday_new_year_not_observed_on_friday() -> None:
    assert date(2021, 12, 31) not in mh.us_equity_holidays(2021)
    assert not any(d.month == 1 and d.day in (1, 3) for d in mh.us_equity_holidays(2022) if d.month == 1 and d.day < 4)


def test_early_closes_2026() -> None:
    e = mh.us_equity_early_closes(2026)
    assert date(2026, 11, 27) in e and date(2026, 12, 24) in e
    assert date(2026, 7, 3) not in e  # it's a full holiday that year


def test_sessions() -> None:
    def st(y: int, mo: int, d: int, h: int, mi: int = 0) -> dict:
        return mh.status("XNYS", datetime(y, mo, d, h, mi, tzinfo=UTC))

    assert st(2026, 12, 10, 15)["state"] == "regular"  # 10:00 New York
    assert st(2026, 12, 10, 13)["state"] == "pre"  # 08:00
    assert st(2026, 12, 10, 22)["state"] == "post"  # 17:00
    assert st(2026, 12, 11, 2)["state"] == "closed"  # 21:00 ET Thursday night
    sat = st(2026, 12, 12, 16)
    assert sat["state"] == "closed" and sat["reason"] == "weekend"
    assert sat["next_open"].startswith("2026-12-14T09:30")
    hol = st(2026, 12, 25, 16)
    assert hol["state"] == "closed" and "Christmas" in hol["reason"]
    early = st(2026, 11, 27, 18, 30)  # 13:30 ET on an early-close day
    assert early["state"] == "post" and early["early_close_today"]
    assert st(2026, 11, 27, 17)["state"] == "regular"  # 12:00 ET


def test_dst_transition_uses_exchange_timezone() -> None:
    # Summer (EDT, UTC-4): 13:30 UTC is 09:30 ET -> open.
    assert mh.status("XNYS", datetime(2026, 7, 7, 13, 30, tzinfo=UTC))["state"] == "regular"
    # Winter (EST, UTC-5): 13:30 UTC is 08:30 ET -> pre-market.
    assert mh.status("XNYS", datetime(2026, 1, 6, 13, 30, tzinfo=UTC))["state"] == "pre"


def test_other_exchanges() -> None:
    assert mh.status("XLON", datetime(2026, 12, 10, 10, tzinfo=UTC))["state"] == "regular"
    assert mh.status("XETR", datetime(2026, 12, 24, 10, tzinfo=UTC))["state"] == "closed"
    assert len(mh.all_status()) == len(mh.EXCHANGES)
