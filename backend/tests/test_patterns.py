"""Pattern recognition engine on synthetic OHLCV series with a known geometry (no network)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.services import patterns
from tests.test_agent import trend_df


def path(waypoints: list[tuple[int, float]], start: float = 100.0, noise: float = 0.0, seed: int = 1,
         wick: float = 0.3, volume: float = 1e6) -> pd.DataFrame:
    """Piecewise-linear closes through (bars, target) legs; opens = previous close; small symmetric wicks."""
    closes = [start]
    for bars, target in waypoints:
        closes += list(np.linspace(closes[-1], target, bars + 1)[1:])
    c = np.array(closes)
    if noise:
        c = c + np.random.default_rng(seed).normal(0, noise, len(c))
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range("2025-01-02", periods=len(c), freq="B", tz="UTC")
    return pd.DataFrame({"open": o, "close": c, "high": np.maximum(o, c) + wick, "low": np.minimum(o, c) - wick,
                         "volume": volume}, index=idx)


def candles(rows: list[tuple[float, float, float, float]], lead: list[tuple[int, float]] | None = None,
            start: float = 120.0) -> pd.DataFrame:
    """A lead-in path followed by explicit (open, high, low, close) candles."""
    base = path(lead or [(30, 100.0)], start=start)
    last = base.index[-1]
    idx = pd.date_range(last + pd.offsets.BDay(), periods=len(rows), freq="B", tz="UTC")
    extra = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1e6)
    return pd.concat([base, extra])


def found(df: pd.DataFrame, typ: str, tf: str = "1d") -> list[dict[str, Any]]:
    return [p for p in patterns.detect_all(df, tf)["items"] if p["type"] == typ]


REQUIRED = {"name", "type", "category", "bias", "status", "timeframe", "t", "detected_at", "confidence", "levels",
            "explanation", "confirmation", "basis", "topic"}


# ------------------------------------------------------------------ candlesticks
def test_bullish_engulfing_after_decline() -> None:
    df = candles([(100.5, 100.8, 98.8, 99.0), (98.7, 101.6, 98.5, 101.4)])
    hits = found(df, "bullish_engulfing")
    assert hits and hits[0]["bias"] == "bullish" and hits[0]["category"] == "candlestick"
    assert hits[0]["status"] == "awaiting_confirmation" and "close above" in hits[0]["confirmation"]


def test_bearish_engulfing_after_rise() -> None:
    df = candles([(119.5, 121.2, 119.3, 121.0), (121.3, 121.5, 118.5, 118.8)], lead=[(30, 120.0)], start=100.0)
    assert found(df, "bearish_engulfing")


def test_hammer_and_shooting_star() -> None:
    hammer = candles([(100.2, 100.6, 95.5, 100.5)])
    assert found(hammer, "hammer")
    star = candles([(120.2, 125.0, 120.0, 120.6)], lead=[(30, 120.0)], start=100.0)
    assert found(star, "shooting_star")
    assert not found(star, "hammer")  # context matters: the same shape after a rise is not a hammer


def test_inverted_hammer_and_doji() -> None:
    inv = candles([(100.2, 104.5, 100.0, 100.5)])
    assert found(inv, "inverted_hammer")
    doji = candles([(100.0, 102.0, 98.0, 100.05)])
    d = found(doji, "doji")
    assert d and d[0]["bias"] == "neutral"


def test_morning_and_evening_star() -> None:
    ms = candles([(102.0, 102.2, 97.9, 98.0), (97.8, 98.2, 97.2, 97.6), (97.8, 101.5, 97.7, 101.2)])
    assert found(ms, "morning_star")
    es = candles([(118.0, 122.1, 117.9, 122.0), (122.2, 122.8, 121.9, 122.4), (122.1, 122.2, 118.4, 118.6)],
                 lead=[(30, 118.0)], start=100.0)
    assert found(es, "evening_star")


def test_piercing_line_and_dark_cloud() -> None:
    pl = candles([(102.0, 102.1, 98.0, 98.2), (97.5, 101.0, 97.3, 100.8)])
    assert found(pl, "piercing_line")
    dc = candles([(118.0, 122.1, 117.9, 122.0), (122.6, 122.8, 119.4, 119.6)], lead=[(30, 118.0)], start=100.0)
    assert found(dc, "dark_cloud_cover")


def test_three_soldiers_and_crows() -> None:
    ws = candles([(100.0, 101.6, 99.9, 101.5), (101.0, 103.1, 100.9, 103.0), (102.5, 104.6, 102.4, 104.5)])
    assert found(ws, "three_white_soldiers")
    bc = candles([(120.0, 120.1, 118.4, 118.5), (119.0, 119.1, 116.9, 117.0), (117.5, 117.6, 115.4, 115.5)],
                 lead=[(30, 120.0)], start=100.0)
    assert found(bc, "three_black_crows")


def test_candle_confirmation_and_failure() -> None:
    ok = candles([(100.5, 100.8, 98.8, 99.0), (98.7, 101.6, 98.5, 101.4), (101.5, 103.0, 101.3, 102.8)])
    assert found(ok, "bullish_engulfing")[0]["status"] == "confirmed"
    bad = candles([(100.5, 100.8, 98.8, 99.0), (98.7, 101.6, 98.5, 101.4), (101.0, 101.1, 97.0, 97.5)])
    assert found(bad, "bullish_engulfing")[0]["status"] == "failed"


# ------------------------------------------------------------------ chart patterns
def test_double_top_confirmed_on_neckline_break() -> None:
    df = path([(40, 130), (10, 118), (10, 130), (14, 112)])
    hits = found(df, "double_top")
    assert hits, [p["type"] for p in patterns.detect_all(df, "1d")["items"]]
    h = hits[0]
    assert h["bias"] == "bearish" and h["status"] == "confirmed"
    assert any(lv["label"] == "neckline" and lv["price"] == pytest.approx(118, abs=0.5) for lv in h["levels"])
    assert set(h) >= REQUIRED


def test_double_bottom_developing_then_invalidated() -> None:
    dev = path([(40, 70), (10, 82), (10, 70), (6, 76)])
    d = found(dev, "double_bottom")
    assert d and d[0]["status"] == "developing" and d[0]["bias"] == "bullish"
    fail = path([(40, 70), (10, 82), (10, 70), (6, 76), (12, 64)])
    f = found(fail, "double_bottom")
    assert f and f[0]["status"] == "failed"


def test_double_top_requires_prior_uptrend() -> None:
    # the two equal peaks come after a DECLINE: there is no uptrend to reverse, so it is not a double top
    after_decline = path([(30, 100), (6, 106), (8, 98), (6, 106), (10, 94)], start=130.0)
    assert not found(after_decline, "double_top")


def test_triple_top() -> None:
    df = path([(40, 130), (10, 120), (10, 130), (10, 120), (10, 130), (14, 112)])
    assert found(df, "triple_top")


def test_head_and_shoulders_and_inverse() -> None:
    hs = path([(30, 120), (8, 110), (12, 130), (12, 110), (8, 120), (15, 100)])
    h = found(hs, "head_and_shoulders")
    assert h and h[0]["status"] in ("confirmed", "objective_reached") and h[0]["invalidation"] == pytest.approx(130, abs=0.5)
    ihs = path([(30, 80), (8, 90), (12, 70), (12, 90), (8, 80), (15, 100)], start=100.0)
    assert found(ihs, "inverse_head_and_shoulders")


def test_ascending_triangle_breakout() -> None:
    df = path([(25, 120), (8, 110), (8, 120), (6, 113), (6, 120), (4, 116), (4, 120), (2, 118), (6, 127)])
    hits = found(df, "ascending_triangle")
    assert hits and hits[0]["bias"] == "bullish" and hits[0]["status"] == "confirmed"


def test_descending_triangle_developing() -> None:
    df = path([(25, 80), (8, 90), (8, 80), (6, 87), (6, 80), (4, 84), (4, 80), (4, 82)], start=100.0)
    hits = found(df, "descending_triangle")
    assert hits and hits[0]["bias"] == "bearish"


def test_bull_and_bear_flag() -> None:
    bull = path([(30, 100), (6, 115), (8, 112.5), (5, 119)], noise=0.05)
    b = found(bull, "bull_flag")
    assert b and b[0]["status"] == "confirmed", [p["type"] for p in patterns.detect_all(bull, "1d")["items"]]
    bear = path([(30, 100), (6, 85), (8, 87.5), (5, 81)], noise=0.05)
    assert found(bear, "bear_flag")


def test_rising_and_falling_wedge() -> None:
    rw = path([(25, 110), (6, 104), (8, 116), (5, 112), (6, 120), (4, 117.5), (4, 122), (3, 120.5)])
    fw = path([(25, 90), (6, 96), (8, 84), (5, 88), (6, 80), (4, 82.5), (4, 78), (3, 79.5)])
    kinds_r = {p["type"] for p in patterns.detect_all(rw, "1d")["items"]}
    kinds_f = {p["type"] for p in patterns.detect_all(fw, "1d")["items"]}
    assert "rising_wedge" in kinds_r, kinds_r
    assert "falling_wedge" in kinds_f, kinds_f


def test_cup_and_handle() -> None:
    legs = [(20, 120)] + [(3, 120 - 20 * np.sin(np.pi * k / 10)) for k in range(1, 11)] + [(4, 116), (4, 124)]
    df = path(legs, start=100.0)
    hits = found(df, "cup_and_handle")
    assert hits and hits[0]["bias"] == "bullish", [p["type"] for p in patterns.detect_all(df, "1d")["items"]]


# ------------------------------------------------------------------ structure
def test_hh_hl_and_breakout_with_volume() -> None:
    df = path([(10, 104), (5, 101), (10, 108), (5, 105), (10, 112), (5, 109), (8, 115)], noise=0.02)
    assert found(df, "hh_hl")
    rng = path([(40, 120), (30, 120)], noise=0.4, seed=3)
    last = rng.index[-1]
    brk = pd.DataFrame({"open": [120.5], "high": [125.5], "low": [120.3], "close": [125.0], "volume": [5e6]},
                       index=[last + pd.offsets.BDay()])
    df2 = pd.concat([rng, brk])
    b = found(df2, "breakout")
    assert b and b[0]["bias"] == "bullish" and b[0]["status"] == "confirmed"


def test_false_breakout() -> None:
    rng = path([(40, 120), (30, 120)], noise=0.4, seed=3)
    last = rng.index[-1]
    extra = pd.DataFrame({"open": [120.5, 123.8], "high": [124.5, 124.0], "low": [120.3, 118.5],
                          "close": [124.0, 119.0], "volume": [3e6, 2e6]},
                         index=[last + pd.offsets.BDay(), last + 2 * pd.offsets.BDay()])
    fb = found(pd.concat([rng, extra]), "false_breakout")
    assert fb and fb[0]["bias"] == "bearish"


def test_consolidation() -> None:
    wide = path([(15, 120), (15, 100), (15, 120), (15, 100)], wick=2.0)
    tight = path([(25, 100.5)], start=100.0, noise=0.15, wick=0.2)
    tight.index = pd.date_range(wide.index[-1] + pd.offsets.BDay(), periods=len(tight), freq="B", tz="UTC")
    assert found(pd.concat([wide, tight]), "consolidation")


# ------------------------------------------------------------------ interpretation
def test_interpretation_reports_conflict() -> None:
    def it(bias: str, cat: str = "chart", conf: int = 70) -> dict[str, Any]:
        return {"bias": bias, "status": "confirmed", "category": cat, "confidence": conf, "bars_ago": 1, "name": bias}

    strong = patterns.interpret([it("bullish"), it("bullish"), it("bullish", "structure")], 200)
    assert strong["label"] == "strongly_bullish" and strong["conflict"] is None
    mixed = patterns.interpret([it("bullish"), it("bearish"), it("bullish", "structure"), it("bearish", "structure")], 200)
    assert mixed["label"] == "neutral" and mixed["conflict"] and "Conflicting" in mixed["conflict"]
    empty = patterns.interpret([], 200)
    assert empty["label"] == "neutral" and "No active patterns" in empty["summary"]


def test_detect_all_on_random_walks_is_well_formed() -> None:
    for seed in range(6):
        df = trend_df(n=260, seed=seed, drift=0.0005 * (seed - 3))
        for tf in ("1d", "1h"):
            r = patterns.detect_all(df, tf)
            assert r["interpretation"]["label"] in ("strongly_bullish", "moderately_bullish", "neutral",
                                                    "moderately_bearish", "strongly_bearish")
            for p in r["items"]:
                assert set(p) >= REQUIRED and 5 <= p["confidence"] <= 95 and p["timeframe"] == tf
                assert p["bias"] in ("bullish", "bearish", "neutral")
                assert p["status"] in ("developing", "awaiting_confirmation", "confirmed", "failed", "objective_reached")
                assert p["type"] in patterns.NAMES


def test_too_few_bars_warns_instead_of_guessing() -> None:
    r = patterns.detect_all(trend_df(n=20), "1d")
    assert r["items"] == [] and r["warnings"]
