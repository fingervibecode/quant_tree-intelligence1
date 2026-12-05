"""Model zoo for binary P(UP) research.

Gradient boosting (XGBoost / LightGBM) uses the logistic objective, i.e. it learns the additive log-odds model
    ln(P_UP / P_DOWN) = F0 + eta * sum_m f_m(x)
with F0 the base log-odds, f_m regression trees and eta the learning rate.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.core import PlattCalibrator, log_loss
from app.ml.crypto_features import FEATURES, statistical_p_up
from app.services.regime import REGIMES

warnings.filterwarnings("ignore", message=".*does not have valid feature names.*")

MODEL_NAMES = ["xgboost", "lightgbm", "random_forest", "logistic", "volatility_regime", "momentum", "statistical"]
MODEL_LABELS = {
    "xgboost": "Gradient Boosting (XGBoost)",
    "lightgbm": "Gradient Boosting (LightGBM)",
    "random_forest": "Random Forest",
    "logistic": "Logistic Regression (baseline)",
    "volatility_regime": "Volatility Regime Model",
    "momentum": "Momentum Model",
    "statistical": "Statistical Baseline (driftless random walk)",
}

XGB_GRID = [
    {"n_estimators": 300, "max_depth": 3, "learning_rate": 0.05, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 5},
    {"n_estimators": 200, "max_depth": 4, "learning_rate": 0.05, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 10},
    {"n_estimators": 400, "max_depth": 2, "learning_rate": 0.05, "subsample": 0.9, "colsample_bytree": 0.9, "min_child_weight": 5},
]
LGB_GRID = [
    {"n_estimators": 300, "num_leaves": 15, "learning_rate": 0.05, "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "min_child_samples": 50},
    {"n_estimators": 200, "num_leaves": 31, "learning_rate": 0.05, "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "min_child_samples": 100},
]


def _regime_interactions(X: pd.DataFrame) -> np.ndarray:
    z = X["z_dist"].to_numpy()
    cols = [z] + [z * X[f"regime_{r}"].to_numpy() for r in REGIMES] + [X[f"regime_{r}"].to_numpy() for r in REGIMES]
    return np.column_stack(cols)


def _momentum_cols(X: pd.DataFrame) -> np.ndarray:
    return X[["z_dist", "mom_15m", "mom_1h", "trend_t"]].to_numpy()


@dataclass
class FittedModel:
    name: str
    est: Any
    calibrator: PlattCalibrator | None = None
    params: dict[str, Any] = field(default_factory=dict)

    def raw(self, X: pd.DataFrame) -> np.ndarray:
        if self.name == "statistical":
            return statistical_p_up(X["z_dist"].to_numpy())
        if self.name == "volatility_regime":
            return np.asarray(self.est.predict_proba(_regime_interactions(X))[:, 1])
        if self.name == "momentum":
            return np.asarray(self.est.predict_proba(_momentum_cols(X))[:, 1])
        return np.asarray(self.est.predict_proba(X[FEATURES])[:, 1])

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        p = self.raw(X)
        return self.calibrator.transform(p) if self.calibrator is not None else p


def _make(name: str, params: dict[str, Any]) -> Any:
    if name == "xgboost":
        return xgb.XGBClassifier(objective="binary:logistic", eval_metric="logloss", tree_method="hist", n_jobs=2,
                                 random_state=7, **params)
    if name == "lightgbm":
        return lgb.LGBMClassifier(objective="binary", random_state=7, verbose=-1, n_jobs=2, **params)
    if name == "random_forest":
        return RandomForestClassifier(n_estimators=300, max_depth=8, min_samples_leaf=40, n_jobs=2, random_state=7)
    if name == "logistic":
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=2000))
    if name in ("volatility_regime", "momentum"):
        return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
    raise ValueError(name)


def _fit_est(name: str, params: dict[str, Any], X: pd.DataFrame, y: np.ndarray) -> Any:
    est = _make(name, params)
    if name == "volatility_regime":
        est.fit(_regime_interactions(X), y)
    elif name == "momentum":
        est.fit(_momentum_cols(X), y)
    else:
        est.fit(X[FEATURES], y)
    return est


def fit_model(name: str, X: pd.DataFrame, y: np.ndarray, tune: bool = True) -> FittedModel:
    """Fit on the first 80% (time-ordered) and calibrate on the last 20%. Tree models are tuned over a small
    grid by calibration-slice log loss (no test data touched)."""
    if name == "statistical":
        return FittedModel(name, None)
    n = len(X)
    cut = int(n * 0.8)
    Xa, ya, Xc, yc = X.iloc[:cut], y[:cut], X.iloc[cut:], y[cut:]
    grid = XGB_GRID if name == "xgboost" else LGB_GRID if name == "lightgbm" else [{}]
    if not tune:
        grid = grid[:1]
    best: FittedModel | None = None
    best_ll = np.inf
    for params in grid:
        fm = FittedModel(name, _fit_est(name, params, Xa, ya), params=params)
        raw = fm.raw(Xc)
        cal = PlattCalibrator().fit(raw, yc) if name in ("xgboost", "lightgbm", "random_forest") else None
        fm.calibrator = cal
        ll = log_loss(yc, fm.predict(Xc))
        if ll < best_ll:
            best, best_ll = fm, ll
    assert best is not None
    best.params = dict(best.params, calibration_slice_log_loss=best_ll)
    return best


def feature_importance(models: dict[str, FittedModel]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for name, fm in models.items():
        if name in ("xgboost", "lightgbm", "random_forest"):
            imp = np.asarray(fm.est.feature_importances_, dtype=float)
        elif name == "logistic":
            imp = np.abs(fm.est[-1].coef_[0])
        else:
            continue
        s = imp.sum() or 1.0
        out[name] = {f: float(v / s) for f, v in sorted(zip(FEATURES, imp, strict=True), key=lambda t: -t[1])}
    return out
