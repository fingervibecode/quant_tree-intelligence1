from __future__ import annotations

import numpy as np
import pytest

from app.ml.core import (
    PlattCalibrator,
    binary_metrics,
    brier,
    combine,
    ece,
    log_loss,
    optimize_weights,
    psi,
    reliability_curve,
    walk_forward,
)


def test_scores_on_known_values() -> None:
    y = np.array([1, 0, 1, 0])
    p = np.array([0.9, 0.1, 0.8, 0.3])
    assert brier(y, p) == pytest.approx((0.01 + 0.01 + 0.04 + 0.09) / 4)
    assert log_loss(y, np.full(4, 0.5)) == pytest.approx(np.log(2))
    assert log_loss(np.array([1]), np.array([0.0])) < 20  # clipped, finite


def test_ece_zero_for_perfect_calibration() -> None:
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 1, 200_000)
    y = (rng.uniform(0, 1, p.size) < p).astype(float)
    assert ece(y, p) < 0.01
    assert ece(y, np.clip(p + 0.2, 0, 1)) > 0.1


def test_binary_metrics_reports_skill_vs_base_rate() -> None:
    y = np.array([1, 1, 0, 0] * 50)
    m = binary_metrics(y, np.full(y.size, 0.5))
    assert m["brier_skill_vs_base_rate"] == pytest.approx(0.0)
    assert m["roc_auc"] == pytest.approx(0.5)
    assert binary_metrics(np.ones(10), np.full(10, 0.7))["roc_auc"] is None  # single class -> undefined, not invented
    assert len(reliability_curve(y, np.linspace(0.01, 0.99, y.size))) > 0


def test_platt_calibrator_fixes_overconfidence() -> None:
    rng = np.random.default_rng(1)
    true_p = rng.uniform(0.2, 0.8, 20_000)
    y = (rng.uniform(size=true_p.size) < true_p).astype(int)
    raw = 1 / (1 + np.exp(-3 * np.log(true_p / (1 - true_p))))  # overconfident scores
    cal = PlattCalibrator().fit(raw[:10_000], y[:10_000]).transform(raw[10_000:])
    assert ece(y[10_000:], cal) < ece(y[10_000:], raw[10_000:])


def test_walk_forward_is_expanding_and_embargoed() -> None:
    groups = np.repeat(np.arange(100), 3)
    folds = list(walk_forward(groups, n_folds=5, min_train_frac=0.5, embargo_groups=2))
    assert len(folds) == 5
    prev_train = 0
    for f in folds:
        tr, te = set(groups[f.train]), set(groups[f.test])
        assert max(tr) + 2 < min(te)  # embargo gap of 2 groups, train strictly before test
        assert len(f.train) >= prev_train
        prev_train = len(f.train)
    tested = np.concatenate([f.test for f in folds])
    assert len(np.unique(tested)) == len(tested)  # no observation tested twice
    with pytest.raises(ValueError):
        list(walk_forward(np.arange(4), n_folds=5))


def test_optimize_weights_prefers_informative_model_and_stays_on_simplex() -> None:
    rng = np.random.default_rng(2)
    p_true = rng.uniform(0.1, 0.9, 5000)
    y = (rng.uniform(size=p_true.size) < p_true).astype(float)
    w = optimize_weights({"good": p_true, "noise": np.full(p_true.size, 0.5)}, y, shrink=0.2)
    assert sum(w.values()) == pytest.approx(1.0)
    assert min(w.values()) >= 0.1 - 1e-9  # shrinkage floor = 0.2 / 2
    assert w["good"] > w["noise"]


def test_combine_flags_disagreement() -> None:
    agree = combine({"a": 0.6, "b": 0.62}, {"a": 1, "b": 1})
    assert agree["p_up"] == pytest.approx(0.61) and not agree["uncertain"]
    assert agree["p_down"] == pytest.approx(1 - agree["p_up"])
    split = combine({"a": 0.9, "b": 0.2}, {"a": 1, "b": 1})
    assert split["uncertain"]
    assert sum(c["weight"] for c in split["contributions"].values()) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        combine({"a": 0.5}, {"b": 1})


def test_psi_detects_shift() -> None:
    rng = np.random.default_rng(3)
    base = rng.normal(0, 1, 5000)
    assert psi(base, rng.normal(0, 1, 2000)) < 0.05
    assert psi(base, rng.normal(1.5, 1, 2000)) > 0.25
    assert np.isnan(psi(base[:10], base[:10]))
