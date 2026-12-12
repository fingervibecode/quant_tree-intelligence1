"""Liquidity map, relative valuation, VIX buy environment and the opportunity score (no network)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.services import chart_analysis, liquidity, opportunity, scanner, signals, valuation, vix
from tests.test_agent import trend_df
from tests.test_patterns import path


# ------------------------------------------------------------------ liquidity
def _liq(df: pd.DataFrame, tf: str = "1d", trend: str | None = None) -> dict[str, Any]:
    return liquidity.build(df, tf, chart_analysis.swings(df, 3), trend)


def test_equal_highs_untapped_and_stop_cluster() -> None:
    df = path([(20, 120), (6, 112), (6, 120), (6, 113), (6, 120), (6, 112), (4, 116)])
    out = _liq(df)
    eq = [z for z in out["zones"] if z["layer"] == "equal_highs"]
    assert eq and eq[0]["status"] == "untapped" and eq[0]["side"] == "buy" and eq[0]["touches"] >= 3
    sc = [z for z in out["zones"] if z["layer"] == "stop_cluster"]
    assert sc and "not observed orders" in sc[0]["explanation"]
    assert all(z["basis"] == "estimated" for z in out["zones"])
    assert "order-book" in out["note"]
    assert all(5 <= z["strength"] <= 95 for z in out["zones"])


def test_swept_vs_broken_status() -> None:
    swept = path([(20, 120), (8, 110), (6, 116)])
    last = swept.index[-1]
    poke = pd.DataFrame({"open": [116.0], "high": [121.5], "low": [115.8], "close": [117.0], "volume": [1e6]},
                        index=[last + pd.offsets.BDay()])
    z = [z for z in _liq(pd.concat([swept, poke]))["zones"] if z["layer"] == "swing_high" and z["level"] == pytest.approx(120.3)]
    assert z and z[0]["status"] == "swept"
    broken = pd.DataFrame({"open": [116.0], "high": [123.0], "low": [115.8], "close": [122.5], "volume": [1e6]},
                          index=[last + pd.offsets.BDay()])
    z2 = [z for z in _liq(pd.concat([swept, broken]))["zones"] if z["layer"] == "swing_high" and z["level"] == pytest.approx(120.3)]
    assert z2 and z2[0]["status"] == "broken"


def test_previous_day_and_week_levels_on_intraday_bars() -> None:
    days = pd.date_range("2026-11-30", periods=4, freq="B", tz="UTC")
    idx = pd.DatetimeIndex([d + pd.Timedelta(hours=14, minutes=30) + k * pd.Timedelta(minutes=30)
                            for d in days for k in range(13)])
    rng = np.random.default_rng(2)
    c = 100 + np.cumsum(rng.normal(0, 0.3, len(idx)))
    df = pd.DataFrame({"open": c, "close": c + 0.05, "high": c + 0.4, "low": c - 0.4, "volume": 1e5}, index=idx)
    out = _liq(df, "30m")
    layers = {z["layer"] for z in out["zones"]}
    assert {"pdh", "pdl"} <= layers
    days = sorted({t.tz_convert("America/New_York").date() for t in df.index})
    prev = df[[t.tz_convert("America/New_York").date() == days[-2] for t in df.index]]
    pdh = next(z for z in out["zones"] if z["layer"] == "pdh")
    assert pdh["level"] == pytest.approx(prev["high"].max())


def test_liquidity_targets_respect_trend_and_say_no_probability() -> None:
    df = path([(20, 120), (8, 110), (8, 118), (6, 112)])
    t = _liq(df, trend="bullish")["targets"]
    assert t["best_above"] and t["best_below"]
    assert "not a probability" in t["method"] and t["reasons"]


def test_chart_analysis_includes_new_modules() -> None:
    out = chart_analysis.analyze(trend_df(n=220, seed=9), "1d")
    assert "zones" in out["liquidity"] and "targets" in out["liquidity"]
    assert "interpretation" in out["pattern_analysis"]


# ------------------------------------------------------------------ valuation
def _q_rows(tag_val: float, start: date, quarters: int, filed_lag: int = 40, restate_last: bool = False) -> list[dict]:
    rows = []
    s = start
    for _ in range(quarters):
        e = s + timedelta(days=90)
        rows.append({"start": s.isoformat(), "end": e.isoformat(), "val": tag_val, "form": "10-Q",
                     "filed": (e + timedelta(days=filed_lag)).isoformat(), "accn": f"a{e}"})
        s = e + timedelta(days=1)
    if restate_last:  # a later filing restating an old quarter must not leak back in time
        r = dict(rows[2])
        r.update(val=tag_val * 10, filed=(date.fromisoformat(r["end"]) + timedelta(days=700)).isoformat(), accn="later")
        rows.append(r)
    return rows


def _facts() -> dict[str, Any]:
    start = date(2018, 1, 1)
    ni = _q_rows(1e9, start, 36, restate_last=True)
    rev = _q_rows(5e9, start, 36)
    eq = [{"end": (start + timedelta(days=91 * k + 90)).isoformat(), "val": 2e10, "form": "10-Q",
           "filed": (start + timedelta(days=91 * k + 130)).isoformat(), "accn": f"e{k}"} for k in range(36)]
    shares = []
    for k in range(36):
        end = start + timedelta(days=91 * k + 90)
        shares.append({"end": end.isoformat(), "val": 1e9 if end < date(2022, 6, 1) else 2e9,
                       "filed": (end + timedelta(days=40)).isoformat(), "accn": f"s{k}"})
    return {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": ni}}, "Revenues": {"units": {"USD": rev}},
                                  "StockholdersEquity": {"units": {"USD": eq}}},
                      "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": shares}}}}}


def _closes(end_price: float) -> pd.Series:
    idx = pd.date_range("2018-06-01", "2026-12-01", freq="B", tz="UTC")
    s = pd.Series(50.0, index=idx)
    s.iloc[-25:] = end_price
    return s


def test_split_adjusted_shares() -> None:
    sh = valuation.split_adjusted_shares(_facts())
    assert all(x["val"] == pytest.approx(2e9) for x in sh)  # pre-split counts restated to today's basis
    assert sh[0]["split_factor"] == 2


def test_point_in_time_ignores_later_restatement() -> None:
    qs = valuation.quarters(_facts()["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"])
    assert all(q["val"] == 1e9 for q in qs)


def test_ytd_cash_flow_quarters_are_derived() -> None:
    rows = [{"start": "2025-01-01", "end": e, "val": v, "filed": f, "form": "10-Q"} for e, v, f in
            [("2025-03-31", 10.0, "2025-05-01"), ("2025-06-30", 25.0, "2025-08-01"), ("2025-09-30", 45.0, "2025-11-01"),
             ("2025-12-31", 70.0, "2026-02-01")]]
    qs = valuation.quarters(rows)
    assert [q["val"] for q in qs] == [10.0, 15.0, 20.0, 25.0]
    assert valuation.ttm_at(qs, date(2026, 3, 1)) == 70.0
    assert valuation.ttm_at(qs, date(2025, 12, 31)) is None  # Q4 not filed yet: no look-ahead


def test_valuation_expensive_after_rerating_and_cheap_after_derating() -> None:
    h = valuation.history(_facts(), _closes(100.0))
    assert h["pe"].dropna().iloc[0] == pytest.approx(25.0, rel=0.05)
    rich = valuation.assess(h, None, "TEST")
    assert rich["label"] == "relatively_expensive" and rich["score"] >= 80
    assert rich["metrics"]["ev_ebitda"]["status"] == "unavailable"
    assert rich["forward_pe"]["available"] is False
    cheap = valuation.assess(valuation.history(_facts(), _closes(30.0)), None, "TEST")
    assert cheap["label"] == "relatively_cheap"
    assert "Sector comparison unavailable" in " ".join(cheap["explanation"])


def test_price_drop_alone_is_not_cheap() -> None:
    f = _facts()
    # earnings collapse together with the price: multiples stay high -> not cheap
    for r in f["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"]:
        if r["end"] > "2026-01-01":
            r["val"] = 0.2e9
    h = valuation.history(f, _closes(30.0))
    out = valuation.assess(h, None, "TEST")
    assert out["label"] not in ("relatively_cheap", "below_average")


def test_sector_comparison_needs_three_peers() -> None:
    h = valuation.history(_facts(), _closes(50.0))
    few = valuation.assess(h, {"pe": {"median": 20.0, "n": 2}})
    assert "sector_median" not in few["metrics"]["pe"]
    ok = valuation.assess(h, {"pe": {"median": 20.0, "n": 5}})
    assert ok["metrics"]["pe"]["vs_sector"] == pytest.approx(25 / 20 - 1, rel=0.05)


def test_no_data_is_reported_not_invented() -> None:
    out = valuation.assess(pd.DataFrame())
    assert out["available"] is False and out["label"] == "insufficient_data"


# ------------------------------------------------------------------ VIX buy environment
def _o(regime: str, v: float, trend: str, ch5: float = 0.0, z: float = 0.0, ts: str = "contango") -> dict[str, Any]:
    return {"regime": {"name": regime}, "current": v, "trend": trend, "change_5d": ch5, "daily_change_zscore": z,
            "term_structure": {"state": ts}, "phase": "stable"}


def _spx(up: bool) -> pd.Series:
    x = np.linspace(4000, 5000, 300) if up else np.linspace(5000, 4000, 300)
    return pd.Series(x, index=pd.date_range("2025-01-01", periods=300, freq="B"))


def test_buy_environment_attractive_vs_unfavorable() -> None:
    good = vix.buy_environment(_o("low", 14, "falling", -0.2), _spx(True), {"equal_weight_vs_cap_weight_20d": 0.02},
                               {"average_tone": 0.2, "n": 50, "hours": 72})
    assert good["assessment"] == "attractive" and good["outlook"] == "bullish"
    assert good["strategy"]["key"] == "gradual_accumulation"
    bad = vix.buy_environment(_o("high", 30, "rising", 0.4, 2.5, "backwardation"), _spx(False),
                              {"equal_weight_vs_cap_weight_20d": -0.02}, None)
    assert bad["assessment"] == "unfavorable" and bad["outlook"] == "bearish"
    assert bad["strategy"]["key"] == "avoid_new_exposure"


def test_low_vix_is_not_an_automatic_buy() -> None:
    r = vix.buy_environment(_o("very_low", 11, "rising", 0.25), _spx(False), {}, None)
    assert r["assessment"] not in ("attractive", "improving")
    assert any("not a buy signal" in s["text"] for s in r["signals"])
    assert any("not an automatic" in p for p in r["principles"])


def test_high_vix_with_falling_direction_can_be_improving() -> None:
    spx = _spx(True)
    spx.iloc[-40:] = spx.iloc[-40:] * np.linspace(1.0, 0.86, 40)
    spx.iloc[-8:] = spx.iloc[-8:] * np.linspace(1.0, 1.12, 8)
    r = vix.buy_environment(_o("elevated", 23, "falling", -0.18), spx, {"equal_weight_vs_cap_weight_20d": 0.02}, None)
    assert r["assessment"] in ("improving", "neutral", "attractive")
    assert r["assessment"] != "unfavorable"


def test_key_levels_are_measured_from_the_sample() -> None:
    vc = pd.Series([15.0] * 80 + [25.0] * 20, index=pd.date_range("2026-01-01", periods=100, freq="B"))
    lv = {x["level"]: x for x in vix.key_levels(vc)}
    assert lv[20.0]["pct_days_below"] == pytest.approx(0.8)
    assert lv[40.0]["last_close_above"] is None


# ------------------------------------------------------------------ opportunity score
def _inputs(df: pd.DataFrame, val_score: float | None, env_score: float = 1.0, **metric_overrides: Any) -> dict[str, Any]:
    m = {**signals.metrics(df), **metric_overrides}
    sc = signals.score(m)
    base = scanner.build_analysis("TEST", m, sc, [], None, None, {})
    val = ({"available": True, "score": val_score, "label_text": "x", "fundamental_risks": []} if val_score is not None
           else {"available": False, "reason": "no SEC data"})
    env = {"score": env_score, "assessment": "neutral", "assessment_text": "Neutral market environment",
           "outlook": "neutral"}
    return {"symbol": "TEST", "metrics": m, "score": sc, "chart": chart_analysis.analyze(df.tail(300), "1d"),
            "valuation": val, "environment": env, "news": [], "tone": None, "fundamentals": None,
            "levels": base["levels"], "catalyst": {"kind": "unavailable", "text": "n/a"}, "rank": None,
            "return_distribution": opportunity.return_distribution(df)}


def test_score_bounds_components_and_explanations() -> None:
    x = _inputs(trend_df(seed=4), 30.0)
    ev = opportunity.evaluate(x)
    assert 0 <= ev["score"] <= 100 and ev["class"] in opportunity.CLASSES
    assert sum(c["contribution"] for c in ev["components"]) == pytest.approx(ev["raw_score"], abs=0.5)
    assert all(c["detail"] and c["label"] for c in ev["components"])
    assert "not a probability" in ev["disclaimer"]
    q = opportunity.why_now(x, ev)
    assert [i["n"] for i in q] == list(range(1, 11)) and all(i["answer"] for i in q)
    fin = opportunity.final_assessment(x, ev)
    for k in ("overall", "direction", "main_reasons", "supporting_patterns", "liquidity", "relative_valuation",
              "entry_area", "invalidation", "risk_reward", "main_risks", "confirmation_needed", "short_term", "long_term"):
        assert k in fin


def test_expensive_stock_is_flagged_overvalued_even_in_uptrend() -> None:
    ev = opportunity.evaluate(_inputs(trend_df(seed=4), 92.0))
    assert ev["class"] == "overvalued"


def test_downtrend_is_avoid() -> None:
    ev = opportunity.evaluate(_inputs(trend_df(seed=5, drift=-0.002), 20.0))
    assert ev["class"] == "avoid"


def test_rising_price_alone_does_not_score_higher() -> None:
    df = trend_df(seed=4)
    normal = opportunity.evaluate(_inputs(df, 50.0))
    chased = opportunity.evaluate(_inputs(df, 50.0, rsi14=82.0, ret_20d=0.35))
    assert chased["score"] < normal["score"] and len(chased["extension_flags"]) == 2
    assert chased["class"] != "strong"


def test_missing_valuation_is_dropped_and_reported() -> None:
    ev = opportunity.evaluate(_inputs(trend_df(seed=4), None))
    assert "Relative valuation" in ev["missing_components"] and ev["completeness"] < 1


# ------------------------------------------------------------------ API
def test_intelligence_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.services.market import NoDataError

    async def fake_assess(symbol: str, refresh: bool = False) -> dict[str, Any]:
        if symbol == "NONE":
            raise NoDataError("no bars")
        return {"symbol": symbol, "evaluation": {"score": 61.0, "class": "moderate"}, "ten_point": {"big": True},
                "refreshed": refresh}

    async def fake_value(symbol: str) -> dict[str, Any]:
        return {"available": False, "reason": "no SEC data", "symbol": symbol}

    monkeypatch.setattr(opportunity, "assess", fake_assess)
    monkeypatch.setattr(valuation, "relative_value", fake_value)
    with TestClient(create_app()) as c:
        r = c.get("/api/opportunity/aapl?refresh=true")
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["symbol"] == "AAPL" and j["refreshed"] is True and "ten_point" not in j
        assert c.get("/api/opportunity/NONE").status_code == 503
        h = c.get("/api/opportunity/AAPL/history").json()
        assert h["symbol"] == "AAPL" and isinstance(h["items"], list)
        assert c.get("/api/opportunity/AAPL/history?limit=0").status_code == 422
        assert c.get("/api/valuation/msft").json() == {"available": False, "reason": "no SEC data", "symbol": "MSFT"}
        e = c.get("/api/explain/double_top").json()
        assert e["how"] and e["why"] and e["limits"]
