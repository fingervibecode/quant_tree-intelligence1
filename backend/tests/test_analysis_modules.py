"""Signals, chart analysis, VIX analytics, assistant/glossary and news intelligence."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.db import session_scope
from app.models import NewsItem
from app.reliability import utcnow
from app.services import assistant, chart_analysis, news_intel, signals, vix
from tests.test_agent import trend_df


# ------------------------------------------------------------------ signals
def test_metrics_and_score_bounds() -> None:
    up, down = trend_df(seed=4), trend_df(drift=-0.002, seed=5)
    mu, md = signals.metrics(up), signals.metrics(down)
    assert mu["trend"] == "uptrend" and md["trend"] == "downtrend"
    su, sd = signals.score(mu), signals.score(md)
    assert 0 <= sd["score"] < su["score"] <= 1
    assert su["completeness"] == pytest.approx(1.0)
    assert {f["name"] for f in su["factors"]} >= {"trend", "momentum", "rsi", "macd", "volume", "volatility"}
    assert all(f["explanation"] for f in su["factors"])
    assert mu["support"] == sorted(mu["support"], reverse=True) and all(x < mu["price"] for x in mu["support"])


def test_metrics_need_history() -> None:
    with pytest.raises(ValueError):
        signals.metrics(trend_df(n=10))


def test_news_tone_is_bounded_adjustment() -> None:
    m = signals.metrics(trend_df(seed=4))
    base = signals.score(m)["score"]
    assert abs(signals.score(m, 1.0)["score"] - base) <= 0.0500001
    assert abs(signals.score(m, -5.0)["score"] - base) <= 0.0500001


# ------------------------------------------------------------------ chart analysis
def frame(closes: list[float], spread: float = 0.5, volume: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=len(closes), freq="h", tz="UTC")
    c = np.array(closes, dtype=float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + spread, "low": np.minimum(o, c) - spread, "close": c,
                         "volume": np.full(len(c), volume)}, index=idx)


def zigzag(points: list[float], steps: int = 6) -> list[float]:
    out: list[float] = []
    for a, b in zip(points, points[1:], strict=False):
        out += list(np.linspace(a, b, steps, endpoint=False))
    return [*out, points[-1]]


def test_swings_labels_and_bullish_structure() -> None:
    df = frame(zigzag([100, 110, 104, 116, 108, 122, 113, 128, 120]))
    sw = chart_analysis.swings(df, 3)
    labels = [s["label"] for s in sw if s["label"]]
    assert "HH" in labels and "HL" in labels and "LL" not in labels
    assert chart_analysis.trend_from_swings(sw)["trend"] == "bullish"
    breaks = chart_analysis.structure_breaks(df, sw, 3, "1h")
    assert breaks and all(b["direction"] == "bullish" for b in breaks)
    assert breaks[0]["type"] == "BOS"


def test_choch_after_trend_reversal() -> None:
    df = frame(zigzag([100, 110, 104, 116, 108, 122, 112, 117, 100, 106, 90]))
    sw = chart_analysis.swings(df, 3)
    breaks = chart_analysis.structure_breaks(df, sw, 3, "1h")
    assert any(b["type"] == "CHOCH" and b["direction"] == "bearish" for b in breaks)


def test_fair_value_gap_detected_and_state() -> None:
    closes = [100.0] * 10 + [100, 106, 112] + [113] * 10
    df = frame(closes, spread=0.2)
    gaps = chart_analysis.fvgs(df, "1h")
    bull = [g for g in gaps if g["direction"] == "bullish"]
    assert bull and bull[0]["low"] < bull[0]["high"] and bull[0]["state"] == "open"


def test_volume_profile_and_unavailable_volume() -> None:
    df = frame(zigzag([100, 110, 100, 110, 100]), volume=50.0)
    va = chart_analysis.volume_analysis(df, "1h")
    assert va["available"] and va["value_area_low"] <= va["poc"] <= va["value_area_high"]
    assert va["vwap"] and len(va["profile"]) == 30
    df0 = frame(zigzag([100, 110, 100]), volume=0.0)
    assert chart_analysis.volume_analysis(df0, "1d")["available"] is False


def test_liquidity_is_labeled_estimated_and_equal_highs() -> None:
    df = frame(zigzag([100, 110, 103, 110.05, 104, 108]))
    sw = chart_analysis.swings(df, 3)
    liq = chart_analysis.liquidity(df, sw, atr=1.0, tf="1h")
    assert any(e["type"] == "equal_highs" for e in liq["equal_levels"])
    assert all(p["basis"] == "estimated" for p in liq["pools"])


def test_analyze_full_output_has_basis_and_notes() -> None:
    df = trend_df(n=200, seed=7)
    out = chart_analysis.analyze(df, "1d")
    for key in ("structure", "support_resistance", "trendlines", "liquidity", "smc", "patterns", "volume", "data_notes"):
        assert key in out
    objs = (out["support_resistance"] + out["smc"]["fair_value_gaps"] + out["smc"]["order_blocks"] + out["patterns"]
            + out["structure"]["breaks"])
    assert all(o["basis"] in ("observed", "estimated") and o["timeframe"] == "1d" and o["explanation"] for o in objs)
    assert any("order-book" in n for n in out["data_notes"])
    with pytest.raises(ValueError):
        chart_analysis.analyze(df.head(10), "1d")


def test_candle_patterns_engulfing() -> None:
    idx = pd.date_range("2026-01-01", periods=25, freq="D", tz="UTC")
    o = np.r_[np.linspace(120, 101, 23), [100.0, 97.5]]
    c = np.r_[np.linspace(119, 100, 23), [98.0, 101.0]]
    df = pd.DataFrame({"open": o, "close": c, "high": np.maximum(o, c) + 0.2, "low": np.minimum(o, c) - 0.2,
                       "volume": 1.0}, index=idx)
    pats = chart_analysis.candle_patterns(df, "1d")
    assert any(p["type"] == "bullish_engulfing" for p in pats)


# ------------------------------------------------------------------ VIX
def test_regimes() -> None:
    assert vix.regime_of(11)["name"] == "very_low"
    assert vix.regime_of(18)["name"] == "normal"
    assert vix.regime_of(27)["name"] == "high"
    assert vix.regime_of(45)["sizing_multiplier"] == 0.0


def _daily(values: np.ndarray, start: str = "2018-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=len(values), tz="UTC")
    return pd.DataFrame({"open": values, "high": values * 1.01, "low": values * 0.99, "close": values,
                         "volume": 0.0}, index=idx)


def test_conditional_base_rates_and_overview(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(0)
    n = 1600
    vixv = np.clip(18 + np.cumsum(rng.normal(0, 0.6, n)) * 0.2 + rng.normal(0, 1, n), 10, 60)
    spx = 3000 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    data = {"^VIX|1d": _daily(vixv), "^GSPC|1d": _daily(spx), "^VIX3M|1d": _daily(vixv[-500:] + 1.5),
            "^VVIX|1d": _daily(np.full(500, 90.0)), "^VIX|5m": _daily(vixv[-50:])}
    br = vix.conditional_base_rates(_daily(vixv)["close"], _daily(spx)["close"], float(vixv[-1]))
    assert br["available"] and br["n_days"] > 20 and "caveat" in br

    async def fake_series(symbol: str, interval: str, rng_: str, ttl: float) -> pd.DataFrame:  # noqa: ARG001
        return data[f"{symbol}|{interval}"]

    async def fake_quote(sym: str, max_age: float = 20.0) -> dict[str, Any]:  # noqa: ARG001
        return {"price": float(vixv[-1]), "change_24h_pct": 5.0, "source": "test", "quality": "delayed",
                "freshness": {"status": "fresh"}}

    monkeypatch.setattr(vix, "_series", fake_series)
    monkeypatch.setattr(vix.market, "equity_quote", fake_quote)
    import asyncio

    o = asyncio.run(vix.overview())
    assert o["current"] == pytest.approx(vixv[-1], abs=1e-3)
    assert o["change_pct"] == pytest.approx(0.05)
    assert o["term_structure"]["state"] in ("contango", "backwardation")
    assert o["assessment"]["facts"] and o["assessment"]["uncertainty"]
    assert "not a prediction" in o["disclaimer"]
    assert o["history"] and o["intraday"]


# ------------------------------------------------------------------ assistant
def test_explain_glossary_and_aliases() -> None:
    e = assistant.explain("FVG", "professional")
    assert e["topic"] == "fvg" and e["text"] == e["professional"]
    e2 = assistant.explain("bullish_engulfing")
    assert e2["title"] == "Bullish Engulfing" and e2["how"] and e2["why"] and e2["limits"]
    assert assistant.explain("inside_bar")["title"].startswith("Candlestick")
    assert assistant.explain("equal_highs")["topic"] == "equal_highs"
    with pytest.raises(KeyError):
        assistant.explain("nonexistent-thing")
    assert len(assistant.topics()) >= 15


async def test_ask_without_ai_key_returns_glossary() -> None:
    r = await assistant.ask("What is the VIX?")
    assert r["ai_enabled"] is False and r["answer"] is None and r["glossary_matches"]
    with pytest.raises(ValueError):
        await assistant.ask("   ")


# ------------------------------------------------------------------ news intelligence
def test_news_intelligence_groups_and_dedupes() -> None:
    now = utcnow()
    with session_scope() as s:
        for i, (h, cats, cluster) in enumerate([
            ("Fed holds rates steady", ["federal_reserve", "interest_rates"], "c1"),
            ("Fed holds rates steady, Powell says", ["federal_reserve"], "c1"),
            ("CPI inflation cools", ["inflation"], "c2"),
            ("Nvidia earnings beat", ["earnings"], "c3"),
        ]):
            s.add(NewsItem(url=f"https://example.org/{i}", headline=h, source="Test", feed="t",
                           published_at=now - timedelta(hours=1), retrieved_at=now, region="us", categories=cats,
                           assets=[], tickers=["NVDA"] if "Nvidia" in h else [], raw_summary="", summary=h,
                           summary_method="extractive", ai_analysis=None, story_type="report", event_tags=[],
                           sentiment={"compound": 0.1}, relevance=0.5, volatility_relevance=0.2,
                           time_sensitivity="high", confidence=0.5, is_breaking=False, cluster_id=cluster))
    out = news_intel.intelligence(24)
    assert out["unique_stories"] == 3
    themes = {t["theme"]: t for t in out["themes"]}
    assert themes["federal_reserve"]["count"] == 1
    assert themes["inflation"]["count"] == 1 and themes["earnings"]["count"] == 1
    assert "priced" in out["priced_in_note"]
