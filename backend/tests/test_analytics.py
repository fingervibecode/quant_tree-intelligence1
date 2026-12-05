from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.ml.crypto_features import FEATURES, build_frame, p_above_strike, statistical_p_up
from app.services import indicators as ind
from app.services.regime import REGIMES, describe_current, regime_frame
from tests.conftest import bars_frame, make_bars


def test_rsi_bounds_and_extremes() -> None:
    up = pd.Series(np.linspace(100, 200, 60))
    down = pd.Series(np.linspace(200, 100, 60))
    assert ind.rsi(up).iloc[-1] > 99
    assert ind.rsi(down).iloc[-1] < 1
    r = ind.rsi(pd.Series(np.random.default_rng(1).normal(0, 1, 500).cumsum() + 100)).dropna()
    assert r.between(0, 100).all()


def test_sma_ema_macd_bollinger_atr() -> None:
    s = pd.Series(np.arange(1, 41, dtype=float))
    assert ind.sma(s, 5).iloc[-1] == pytest.approx(38.0)
    assert ind.ema(pd.Series([5.0] * 30), 10).iloc[-1] == pytest.approx(5.0)
    m = ind.macd(pd.Series([10.0] * 60))
    assert m.iloc[-1].abs().max() == pytest.approx(0.0)
    bb = ind.bollinger(s)
    last = bb.iloc[-1]
    assert last.iloc[0] != last.iloc[-1]  # upper and lower bands differ
    df = bars_frame(make_bars(100))
    a = ind.atr(df).dropna()
    assert (a > 0).all()


def test_full_panel_has_no_lookahead() -> None:
    """Indicators at bar t must not change when future bars are appended."""
    df = bars_frame(make_bars(400, seed=3))
    p1 = ind.full_panel(df.iloc[:300], 252)
    p2 = ind.full_panel(df, 252)
    pd.testing.assert_frame_equal(p1, p2.iloc[:300], check_exact=False, rtol=1e-9)


def test_regime_frame_labels_are_known() -> None:
    df = bars_frame(make_bars(3000, seed=4))
    rf = regime_frame(df["close"])
    labels = set(rf["regime"].dropna().unique())
    assert labels and labels <= set(REGIMES)
    cur = describe_current(rf)
    assert cur["regime"] in REGIMES


def test_regime_needs_history() -> None:
    rf = regime_frame(bars_frame(make_bars(20))["close"])
    assert describe_current(rf)["regime"] is None


def test_statistical_baseline() -> None:
    assert statistical_p_up(np.array([0.0]))[0] == pytest.approx(0.5)
    assert p_above_strike(100, 100, 0.002, 30) == pytest.approx(0.5)
    assert p_above_strike(101, 100, 0.002, 30) > 0.9
    assert p_above_strike(100, 101, 0.002, 0) == 0.0  # expired: deterministic


def test_build_frame_targets_and_no_lookahead() -> None:
    df = bars_frame(make_bars(2000, seed=5))
    fr = build_frame(df)
    assert set(FEATURES) <= set(fr.columns)
    assert ((fr["tau_min"] > 0) & (fr["tau_min"] < 60)).all()
    # Target = settlement close above the window's reference open
    assert ((fr["y"] == 1) == (fr["settle_price"] > fr["ref"])).all()
    # Features for early rows are identical whether or not later bars exist
    fr_short = build_frame(df.iloc[:1500])
    common = fr_short.index.intersection(fr.index)[:200]
    cols = [c for c in FEATURES if not c.startswith("regime_")]
    pd.testing.assert_frame_equal(fr_short.loc[common, cols], fr.loc[common, cols], check_exact=False, rtol=1e-9)
