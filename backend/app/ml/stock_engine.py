"""Equity research models: P(positive / neutral / negative) forward return over a configurable horizon (days).

Label: forward log return over h trading days vs a neutral band of +/- 0.25 * sigma_daily * sqrt(h), with sigma
estimated from the trailing 60 days (known at decision time). Purged walk-forward (embargo = h days).
"""

from __future__ import annotations

import asyncio
import uuid
import warnings
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml import registry
from app.ml.core import walk_forward
from app.reliability import health, utcnow
from app.services import indicators as ind
from app.services import market

warnings.filterwarnings("ignore", category=UserWarning)
CLASSES = ["negative", "neutral", "positive"]
FEATURES = ["ret_1", "ret_5", "ret_20", "ret_60", "vol_20", "vol_60", "vol_ratio", "rsi14", "macd_hist_n",
            "dist_sma50", "dist_sma200", "bb_pct_b", "rel_volume", "atr_n", "dow"]
MODELS = ["xgboost", "lightgbm", "random_forest", "logistic", "baseline"]
_locks: dict[str, asyncio.Lock] = {}


def build(df: pd.DataFrame, h: int, with_target: bool = True) -> pd.DataFrame:
    c = df["close"]
    r = np.log(c).diff()
    out = pd.DataFrame(index=df.index)
    for n in (1, 5, 20, 60):
        out[f"ret_{n}"] = np.log(c / c.shift(n))
    out["vol_20"] = r.rolling(20).std()
    out["vol_60"] = r.rolling(60).std()
    out["vol_ratio"] = out["vol_20"] / out["vol_60"]
    out["rsi14"] = ind.rsi(c)
    out["macd_hist_n"] = ind.macd(c)["hist"] / c
    out["dist_sma50"] = c / ind.sma(c, 50) - 1
    out["dist_sma200"] = c / ind.sma(c, 200) - 1
    out["bb_pct_b"] = ind.bollinger(c)["pct_b"]
    out["rel_volume"] = ind.relative_volume(df["volume"])
    out["atr_n"] = ind.atr(df) / c
    out["dow"] = df.index.dayofweek.astype(float)
    if with_target:
        fwd = np.log(c.shift(-h) / c)
        band = 0.25 * out["vol_60"] * np.sqrt(h)
        out["fwd"] = fwd
        out["y"] = np.where(fwd > band, 2, np.where(fwd < -band, 0, 1)).astype(float)
        out.loc[fwd.isna(), "y"] = np.nan
        out = out.dropna(subset=["y"])
    return out.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURES)


def _make(name: str) -> Any:
    if name == "xgboost":
        return xgb.XGBClassifier(objective="multi:softprob", n_estimators=200, max_depth=3, learning_rate=0.05,
                                 subsample=0.8, colsample_bytree=0.8, min_child_weight=5, n_jobs=2, random_state=7)
    if name == "lightgbm":
        return lgb.LGBMClassifier(objective="multiclass", n_estimators=200, num_leaves=15, learning_rate=0.05,
                                  min_child_samples=30, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                                  verbose=-1, n_jobs=2, random_state=7)
    if name == "random_forest":
        return RandomForestClassifier(n_estimators=300, max_depth=6, min_samples_leaf=20, n_jobs=2, random_state=7)
    if name == "logistic":
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=3000))
    raise ValueError(name)


class Baseline:
    """Class frequencies of the training window (climatology)."""

    def fit(self, X: Any, y: np.ndarray) -> Baseline:
        self.p = np.array([(y == k).mean() for k in range(3)])
        return self

    def predict_proba(self, X: Any) -> np.ndarray:
        return np.tile(self.p, (len(X), 1))


def _fit(name: str, X: pd.DataFrame, y: np.ndarray) -> Any:
    est = Baseline() if name == "baseline" else _make(name)
    est.fit(X[FEATURES], y.astype(int))
    return est


def _proba(est: Any, X: pd.DataFrame) -> np.ndarray:
    p = np.asarray(est.predict_proba(X[FEATURES]))
    if p.shape[1] != 3:  # a class absent from the training window
        full = np.zeros((len(X), 3))
        for i, k in enumerate(est.classes_):
            full[:, int(k)] = p[:, i]
        p = full
    return np.clip(p, 1e-6, 1)


def mc_metrics(y: np.ndarray, P: np.ndarray) -> dict[str, Any]:
    Y = np.eye(3)[y.astype(int)]
    P = P / P.sum(axis=1, keepdims=True)
    try:
        auc = float(roc_auc_score(Y, P, average="macro", multi_class="ovr"))
    except ValueError:
        auc = None
    return {"n": int(len(y)), "log_loss": float(-np.mean(np.sum(Y * np.log(np.clip(P, 1e-6, 1)), axis=1))),
            "brier": float(np.mean(np.sum((P - Y) ** 2, axis=1))), "accuracy": float((P.argmax(1) == y).mean()),
            "roc_auc_ovr": auc, "class_freq": [float((y == k).mean()) for k in range(3)]}


def family(symbol: str, h: int) -> str:
    return f"stock_{symbol.upper().replace('^', 'IDX_')}_{h}d"


def train(symbol: str, h: int = 5, df: pd.DataFrame | None = None) -> dict[str, Any]:
    d = df if df is not None else market.load_candles(symbol, "1d")
    if len(d) < 400:
        raise ValueError(f"need >= 400 daily bars for {symbol}, have {len(d)}")
    data = build(d, h)
    X, y = data[FEATURES], data["y"].to_numpy()
    groups = np.arange(len(y))
    oos = {m: np.full((len(y), 3), np.nan) for m in MODELS}
    for fold in walk_forward(groups, n_folds=5, min_train_frac=0.5, embargo_groups=h):
        for m in MODELS:
            oos[m][fold.test] = _proba(_fit(m, X.iloc[fold.train], y[fold.train]), X.iloc[fold.test])
    mask = ~np.isnan(oos["baseline"][:, 0])
    per = {m: mc_metrics(y[mask], oos[m][mask]) for m in MODELS}
    inv = {m: 1 / per[m]["log_loss"] for m in MODELS}
    # Validation-based weighting: models that fail to beat the climatology baseline get zero weight.
    base_ll = per["baseline"]["log_loss"]
    w_raw = {m: (max(0.0, base_ll - per[m]["log_loss"]) if m != "baseline" else 0.0) for m in MODELS}
    if sum(w_raw.values()) <= 0:
        w_raw = {m: (1.0 if m == "baseline" else 0.0) for m in MODELS}
    tot = sum(w_raw.values())
    weights = {m: v / tot for m, v in w_raw.items()}
    ens = sum(weights[m] * oos[m][mask] for m in MODELS)
    final = {m: _fit(m, X, y) for m in MODELS}
    version = f"{family(symbol, h)}-{utcnow():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}"
    metrics = {"per_model": per, "ensemble": mc_metrics(y[mask], ens), "horizon_days": h,
               "inverse_log_loss": inv, "validation": "purged expanding walk-forward, 5 folds, embargo = horizon",
               "note": "In-sample ensemble weights; models that don't beat climatology are weighted 0."}
    path = registry.save_bundle(version, {"models": final, "weights": weights, "features": FEATURES, "h": h})
    info = registry.register(family(symbol, h), version, path, len(y), data.index.min().to_pydatetime(),
                             data.index.max().to_pydatetime(), metrics, weights, FEATURES)
    if info["status"] == "candidate":
        # Equity families are retrained on request; the new version must be explicitly promoted.
        info["note"] = "Candidate saved. Promote explicitly after reviewing validation metrics."
    health.success(f"model:{family(symbol, h)}", kind="model")
    return info


def predict(symbol: str, h: int = 5) -> dict[str, Any]:
    act = registry.active(family(symbol, h))
    if act is None:
        raise ValueError(f"no trained model for {symbol} horizon {h}d")
    b = registry.load_bundle(act["version"])
    d = market.load_candles(symbol, "1d")
    row = build(d, h, with_target=False).iloc[[-1]]
    probs = {m: _proba(est, row)[0] for m, est in b["models"].items()}
    w = b["weights"]
    ens = sum(w[m] * probs[m] for m in probs)
    ens = ens / ens.sum()
    mat = np.array([probs[m] for m in probs if w.get(m, 0) > 0] or [ens])
    disagreement = float(mat.std(axis=0).max())
    return {
        "symbol": symbol, "horizon_days": h, "as_of_bar": row.index[-1].isoformat(), "model_version": act["version"],
        "probabilities": dict(zip(CLASSES, map(float, ens), strict=True)),
        "models": {m: {"probabilities": dict(zip(CLASSES, map(float, probs[m]), strict=True)), "weight": float(w[m])}
                   for m in probs},
        "disagreement": disagreement, "uncertain": disagreement > 0.1 or float(ens.max()) < 0.45,
        "validation": act["metrics"]["ensemble"], "per_model_validation": act["metrics"]["per_model"],
        "neutral_band": "+/- 0.25 x 60d daily vol x sqrt(h)",
        "disclaimer": "Probability estimates from historical patterns; not a forecast of returns or advice.",
    }


async def train_async(symbol: str, h: int) -> dict[str, Any]:
    key = f"{symbol}:{h}"
    lock = _locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        raise RuntimeError("training already running")
    async with lock:
        await market.sync_equity_candles(symbol, "1d")
        return await asyncio.to_thread(train, symbol, h)
