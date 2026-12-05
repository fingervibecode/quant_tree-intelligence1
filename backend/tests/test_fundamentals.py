from __future__ import annotations

import pytest

from app.providers.fundamentals import compute_fundamentals, quarterly_series, ttm


def _q(start: str, end: str, val: float, form: str = "10-Q") -> dict:
    return {"start": start, "end": end, "val": val, "form": form, "filed": end}


ROWS = [
    _q("2025-01-01", "2025-03-31", 10), _q("2025-04-01", "2025-06-30", 20), _q("2025-07-01", "2025-09-30", 30),
    _q("2025-01-01", "2025-12-31", 100, "10-K"),  # annual only: Q4 must be derived = 40
    _q("2026-01-01", "2026-03-31", 50),
]


def test_q4_is_derived_from_annual_and_flagged() -> None:
    qs = quarterly_series(ROWS)
    q4 = next(q for q in qs if q["end"] == "2025-12-31")
    assert q4["val"] == 40 and q4["derived"] is True
    assert [q["val"] for q in qs] == [10, 20, 30, 40, 50]


def test_ttm_sums_last_four_contiguous_quarters() -> None:
    t = ttm(quarterly_series(ROWS))
    assert t is not None and t["value"] == 20 + 30 + 40 + 50 and t["includes_derived_quarter"]


def test_ttm_refuses_non_contiguous_quarters() -> None:
    gappy = [_q("2024-01-01", "2024-03-31", 1), _q("2025-01-01", "2025-03-31", 1), _q("2025-04-01", "2025-06-30", 1),
             _q("2025-07-01", "2025-09-30", 1)]
    assert ttm(quarterly_series(gappy)) is None
    assert ttm(quarterly_series(ROWS[:2])) is None


def test_compute_fundamentals_never_invents_estimates() -> None:
    facts = {"entityName": "Test Corp", "facts": {
        "us-gaap": {
            "Revenues": {"units": {"USD": ROWS}},
            "NetIncomeLoss": {"units": {"USD": [dict(r, val=r["val"] / 10) for r in ROWS]}},
            "EarningsPerShareDiluted": {"units": {"USD/shares": [dict(r, val=4.0 if r["form"] == "10-K" else 1.0) for r in ROWS]}},
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": "2026-04-15", "val": 1_000}]}}},
    }}
    out = compute_fundamentals(facts, price=40.0)
    m = out["metrics"]
    assert m["revenue_ttm"]["value"] == 140
    assert m["net_margin_ttm"]["value"] == pytest.approx(0.1)
    assert m["pe_ttm"]["value"] == pytest.approx(10.0)  # 40 / (4 x 1.0)
    assert m["market_cap_computed"]["value"] == 40_000
    assert m["forward_pe"] is None and m["analyst_estimates"] is None
    assert "forward_pe" in out["unavailable"]
    assert m["free_cash_flow_ttm"] is None  # no cash-flow tags -> unavailable, not zero
