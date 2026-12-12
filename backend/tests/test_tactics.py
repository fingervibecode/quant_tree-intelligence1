"""Strategy engine: no look-ahead, long/short symmetry, metrics, walk-forward bookkeeping, live states, learning."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.services import strategies as st
from app.services import tactics
from app.services.strategy_features import Feats, mirror


def _walk(n: int = 1500, seed: int = 3, freq: str = "D") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0003, 0.012, n)
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.002, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.004, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.004, n)))
    v = rng.integers(1_000_000, 3_000_000, n).astype(float)
    idx = pd.date_range("2018-01-01", periods=n, freq=freq, tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)


def test_library_complete_and_documented() -> None:
    cats = {s.category for s in st.LIBRARY}
    assert {"Trend following", "Momentum", "Mean reversion", "Breakout", "Price action"} <= cats
    assert len(st.LIBRARY) >= 20
    for s in st.LIBRARY:
        for field in (s.what, s.why, s.fails, s.recognize, s.confirm, s.entry, s.exit_text):
            assert field and len(field) > 10, s.key
        assert s.variants and s.stop_atr > 0


@pytest.mark.parametrize("key", [s.key for s in st.LIBRARY if not s.intraday_only])
def test_no_lookahead(key: str) -> None:
    """Signals up to bar i must not change when future bars are removed."""
    df = _walk(700)
    s = st.BY_KEY[key]
    bench = _walk(700, seed=9)["close"] if s.needs_bench else None
    full = st.entries(s.build(Feats(df, "1d", "equity", bench), s.variants[0]))
    cut = 560
    part = st.entries(s.build(Feats(df.iloc[:cut], "1d", "equity", bench.iloc[:cut] if bench is not None else None), s.variants[0]))
    assert np.array_equal(full[:cut - 3], part[:cut - 3])  # pivots confirm k=3 bars later, both sides of the cut agree before it


def test_mirror_symmetry() -> None:
    df = _walk(400)
    m = mirror(df)
    assert np.allclose(m["high"], -df["low"]) and np.allclose(m["low"], -df["high"]) and np.allclose(m["close"], -df["close"])
    assert (m["high"] >= m["low"]).all()


def test_simulate_fills_next_open_and_costs() -> None:
    df = _walk(600)
    f = Feats(df, "1d", "equity")
    s = st.BY_KEY["rsi_reversion"]
    trades = st.simulate(f, s.build(f, s.variants[0]), s, "long", 0.001)
    assert trades
    sig = st.entries(s.build(f, s.variants[0]))
    for t in trades:
        assert sig[t.entry_i]  # entry_i is the signal bar (closed); the fill is the next bar's open
        assert t.entry == pytest.approx(df["open"].iloc[t.entry_i + 1])
        assert t.net == pytest.approx(t.gross - 0.002)
        assert t.exit_i >= t.entry_i


def test_metrics_values() -> None:
    T = st.Trade
    trades = [T("long", 0, 1, 100, 110, 0.10, 0.10, 1.0, 2, "target"), T("long", 2, 3, 100, 95, -0.05, -0.05, -0.5, 1, "stop"),
              T("long", 4, 5, 100, 104, 0.04, 0.04, 0.4, 3, "exit")]
    m = st.metrics(trades, 1.0)
    assert m["n"] == 3
    assert m["win_rate"] == pytest.approx(2 / 3)
    assert m["profit_factor"] == pytest.approx(0.14 / 0.05)
    assert m["expectancy"] == pytest.approx(0.03)
    assert m["max_consec_losses"] == 1
    assert st.reliability(10) == "insufficient" and st.reliability(50) == "limited" and st.reliability(150) == "adequate"


def test_research_walk_forward_is_out_of_sample() -> None:
    df = _walk(1500)
    res = st.research(df, "1d", "equity", [st.BY_KEY["rsi_reversion"], st.BY_KEY["ma_cross"]])
    assert len(res) == 2
    for r in res:
        assert r["oos_start"] > r["period_start"]
        for side in r["sides"].values():
            assert side["fold_count"] == 4
            for e in side["equity"]:
                assert e["t"] >= r["oos_start"]
            assert side["reliability"] in ("insufficient", "limited", "adequate")


def test_live_evaluation_statuses() -> None:
    df = _walk(400)
    f = Feats(df, "1d", "equity")
    for s in st.LIBRARY:
        if s.intraday_only or s.needs_bench:
            continue
        live = tactics.evaluate_live(f, s, "long", s.variants[0])
        assert live["status"] in ("none", "forming", "waiting", "confirmed")
        assert all("name" in c and "met" in c for c in live["conditions"])


def test_card_never_upgrades_negative_evidence() -> None:
    df = _walk(400)
    f = Feats(df, "1d", "equity")
    s = st.BY_KEY["ema_trend"]
    live = {"status": "confirmed", "conditions": [{"name": "x", "kind": "trigger", "met": True, "detail": ""}], "bars_since_signal": 0}
    bad = {"n": 120, "win_rate": 0.4, "profit_factor": 0.8, "expectancy": -0.002, "reliability": "adequate"}
    card = tactics._card("TEST", "equity", "1d", "unit", df, f, s, "long", live, bad, None, None)
    assert card["action"] == "WAIT"
    assert card["evidence_quality"] == "negative"
    card2 = tactics._card("TEST", "equity", "1d", "unit", df, f, s, "long", live, None, None, None)
    assert card2["action"] == "WAIT" and card2["evidence_quality"] == "untested"


def test_persist_marks_invalidated_and_logs_signal() -> None:
    df = _walk(400)
    f = Feats(df, "1d", "equity")
    s = st.BY_KEY["ema_trend"]
    live = {"status": "waiting", "conditions": [], "bars_since_signal": None}
    c = tactics._card("TEST", "equity", "1d", "unit", df, f, s, "long", live, None, None, None)
    tactics._persist([c])
    tactics._persist([c | {"status": "none"}])
    items = tactics.opportunities()["items"]
    assert items and items[0]["status"] == "invalidated"
    conf = c | {"status": "confirmed", "bars_since_signal": 0}
    tactics._persist([conf])
    assert len(tactics.forward_signals()) == 1
    tactics._persist([conf])  # same bar: no duplicate signal
    assert len(tactics.forward_signals()) == 1


def test_jsonable_handles_numpy() -> None:
    out = st.jsonable({"a": np.int64(3), "b": np.float64("nan"), "c": [np.bool_(True), np.float32(1.5)]})
    assert out == {"a": 3, "b": None, "c": [True, 1.5]}
