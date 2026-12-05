"""ML utilities shared by crypto and equity research models: scoring, calibration, purged walk-forward splits,
validation-based ensemble weighting and drift statistics."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import minimize
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

EPS = 1e-6


def clip(p: np.ndarray) -> np.ndarray:
    return np.clip(p, EPS, 1 - EPS)


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = clip(p)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error with equal-width bins."""
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    tot = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            tot += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(tot)


def reliability_curve(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.sum() >= 5:
            out.append({"bin_mid": float((edges[b] + edges[b + 1]) / 2), "mean_pred": float(p[m].mean()),
                        "observed": float(y[m].mean()), "n": int(m.sum())})
    return out


def binary_metrics(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    base = float(y.mean()) if len(y) else 0.5
    b = brier(y, p)
    b_ref = brier(y, np.full_like(p, base))
    try:
        auc = float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else None
    except ValueError:
        auc = None
    return {
        "n": int(len(y)), "brier": b, "log_loss": log_loss(y, p), "roc_auc": auc, "ece": ece(y, p),
        "accuracy": float(((p >= 0.5).astype(int) == y).mean()) if len(y) else None,
        "base_rate": base, "brier_skill_vs_base_rate": (1 - b / b_ref) if b_ref > 0 else None,
    }


class PlattCalibrator:
    """Logistic calibration on the logit of raw scores."""

    def __init__(self) -> None:
        self.lr = LogisticRegression(C=1e4)  # weak regularization: essentially plain Platt scaling

    @staticmethod
    def _logit(p: np.ndarray) -> np.ndarray:
        p = clip(p)
        return np.log(p / (1 - p)).reshape(-1, 1)

    def fit(self, p: np.ndarray, y: np.ndarray) -> PlattCalibrator:
        self.lr.fit(self._logit(p), y)
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        return np.asarray(self.lr.predict_proba(self._logit(p))[:, 1])


@dataclass
class Fold:
    train: np.ndarray
    test: np.ndarray


def walk_forward(groups: np.ndarray, n_folds: int = 5, min_train_frac: float = 0.4, embargo_groups: int = 1) -> Iterator[Fold]:
    """Expanding-window walk-forward over time-ordered *groups* (e.g. settlement windows), with an embargo
    of `embargo_groups` between train and test so overlapping labels can't leak."""
    uniq = np.unique(groups)
    n = len(uniq)
    start = int(n * min_train_frac)
    if n - start < n_folds:
        raise ValueError("not enough groups for walk-forward")
    edges = np.linspace(start, n, n_folds + 1).astype(int)
    for k in range(n_folds):
        tr_groups = uniq[: max(0, edges[k] - embargo_groups)]
        te_groups = uniq[edges[k] : edges[k + 1]]
        yield Fold(np.where(np.isin(groups, tr_groups))[0], np.where(np.isin(groups, te_groups))[0])


def optimize_weights(preds: dict[str, np.ndarray], y: np.ndarray, shrink: float = 0.2) -> dict[str, float]:
    """Weights on the probability simplex minimizing out-of-sample log loss, shrunk toward equal weights
    (reduces overfitting of the combiner itself)."""
    names = list(preds)
    P = np.column_stack([preds[k] for k in names])

    def obj(z: np.ndarray) -> float:
        w = np.exp(z - z.max())
        w /= w.sum()
        return log_loss(y, P @ w)

    res = minimize(obj, np.zeros(len(names)), method="Nelder-Mead", options={"maxiter": 2000, "xatol": 1e-4})
    w = np.exp(res.x - res.x.max())
    w /= w.sum()
    w = (1 - shrink) * w + shrink / len(names)
    return {k: float(v) for k, v in zip(names, w, strict=True)}


def combine(probs: dict[str, float], weights: dict[str, float]) -> dict[str, Any]:
    names = [k for k in probs if k in weights]
    if not names:
        raise ValueError("no overlapping models")
    w = np.array([weights[k] for k in names])
    w = w / w.sum()
    p = np.array([probs[k] for k in names])
    ens = float(p @ w)
    disagreement = float(np.sqrt(np.sum(w * (p - ens) ** 2)))
    spread = float(p.max() - p.min())
    directions = {k: ("up" if probs[k] >= 0.5 else "down") for k in names}
    return {
        "p_up": ens, "p_down": 1 - ens, "disagreement_std": disagreement, "range": spread,
        "uncertain": bool(disagreement > 0.08 or spread > 0.25 or len(set(directions.values())) > 1 and abs(ens - 0.5) < 0.05),
        "contributions": {k: {"p_up": float(probs[k]), "weight": float(weights[k] / sum(weights[n] for n in names)),
                              "weighted": float(probs[k] * weights[k] / sum(weights[n] for n in names))} for k in names},
    }


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index using training-distribution quantile bins."""
    expected = expected[~np.isnan(expected)]
    actual = actual[~np.isnan(actual)]
    if len(expected) < 50 or len(actual) < 20:
        return float("nan")
    qs = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    if len(qs) < 3:
        return 0.0
    qs[0], qs[-1] = -np.inf, np.inf
    e = np.histogram(expected, qs)[0] / len(expected)
    a = np.histogram(actual, qs)[0] / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))
