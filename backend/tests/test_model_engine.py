"""Model registry, promotion rules and prediction-serving regressions (no real model training: fast fakes)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.ml import crypto_engine, registry
from app.ml.crypto_features import FEATURES


class ConstModel:
    def __init__(self, p: float) -> None:
        self.p = p

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.full(len(X), self.p)


def _register(fam: str, tag: str, brier: float = 0.2) -> dict[str, Any]:
    ver = f"{fam}-{tag}"
    path = registry.save_bundle(ver, {"models": {"logistic": ConstModel(0.6)}, "weights": {"logistic": 1.0}})
    metrics = {"ensemble": {"brier": brier, "log_loss": 0.6, "roc_auc": 0.6, "ece": 0.02, "accuracy": 0.6, "n": 1000},
               "per_model": {"logistic": {"brier": brier, "log_loss": 0.6, "roc_auc": 0.6, "ece": 0.02}}, "reliability": []}
    now = datetime.now(UTC)
    return registry.register(fam, ver, path, 1000, now - timedelta(days=30), now, metrics, {"logistic": 1.0}, FEATURES)


def test_first_version_auto_activates_later_ones_need_explicit_promotion() -> None:
    a = _register("fam_t", "v1")
    assert a["status"] == "active"
    b = _register("fam_t", "v2")
    assert b["status"] == "candidate"
    assert registry.active("fam_t")["version"] == a["version"]  # never silently replaced
    registry.set_active("fam_t", b["version"], reason="test")
    assert registry.active("fam_t")["version"] == b["version"]
    statuses = {v["version"]: v["status"] for v in registry.list_versions("fam_t")}
    assert statuses[a["version"]] != "active"  # old one retained for rollback, not deleted
    registry.set_active("fam_t", a["version"], reason="rollback")
    assert registry.active("fam_t")["version"] == a["version"]


def _fake_frame(window_end: datetime, decision: datetime) -> pd.DataFrame:
    row = {f: 0.0 for f in FEATURES}
    row.update({"decision_time": pd.Timestamp(decision), "window_end": pd.Timestamp(window_end),
                "window_start": pd.Timestamp(window_end - timedelta(hours=1)), "tau_min": 5.0, "ref": 100.0,
                "price": 100.5, "regime": "low_vol_sideways", "vol_pct": 0.5, "trend_t": 0.1, "vol_1d": 0.002})
    return pd.DataFrame([row])


def _patch_engine(monkeypatch: pytest.MonkeyPatch, frame: pd.DataFrame, calls: dict[str, int] | None = None) -> None:
    _register(crypto_engine.family("BTC"), "vtest")

    def recent(asset: str) -> pd.DataFrame:
        if calls is not None:
            calls["n"] += 1
        return frame

    monkeypatch.setattr(crypto_engine, "_recent_frame", recent)
    monkeypatch.setattr(crypto_engine, "_regime_view", lambda a: pd.DataFrame())
    monkeypatch.setattr(crypto_engine, "describe_current", lambda df, liq=None: {"regime": "low_vol_sideways"})
    monkeypatch.setattr(crypto_engine, "_book_context", lambda a: {"available": False})


def test_prediction_for_settled_window_is_flagged_and_not_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: just after the top of the hour the newest bar belonged to an already-settled window and was
    served (and logged) as a fresh prediction."""
    now = datetime.now(UTC)
    _patch_engine(monkeypatch, _fake_frame(window_end=now - timedelta(minutes=1), decision=now - timedelta(minutes=2)))
    out = crypto_engine.predict("BTC")
    assert out["data_status"] == "window_closed" and out["status_note"]
    from app.db import session_scope
    from app.models import PredictionLog

    with session_scope() as s:
        assert s.query(PredictionLog).count() == 0


def test_fresh_prediction_is_logged_once(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    _patch_engine(monkeypatch, _fake_frame(window_end=now + timedelta(minutes=30), decision=now - timedelta(minutes=1)))
    out = crypto_engine.predict("BTC")
    crypto_engine.predict("BTC")
    assert out["data_status"] == "fresh" and out["p_up"] == pytest.approx(0.6)
    assert out["p_down"] == pytest.approx(0.4)
    from app.db import session_scope
    from app.models import PredictionLog

    with session_scope() as s:
        assert s.query(PredictionLog).count() == 1


def test_strike_context_builds_features_once_for_many_strikes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (performance): /quant/opportunities rebuilt the feature frame for every contract."""
    now = datetime.now(UTC)
    calls = {"n": 0}
    _patch_engine(monkeypatch, _fake_frame(window_end=now + timedelta(minutes=30), decision=now), calls)
    ctx = crypto_engine.strike_context("BTC")
    near = [crypto_engine.strike_probability("BTC", 100.0, k, now + timedelta(minutes=30), ctx) for k in (99, 100, 101)]
    far = crypto_engine.strike_probability("BTC", 100.0, 100.0, now + timedelta(hours=5), ctx)
    assert calls["n"] == 1
    assert all(r["method"] == "ensemble" for r in near)
    assert far["method"].startswith("statistical_only") and far["uncertain"]


def test_predict_without_model_raises_insufficient_data() -> None:
    with pytest.raises(crypto_engine.InsufficientData):
        crypto_engine.predict("BTC")
