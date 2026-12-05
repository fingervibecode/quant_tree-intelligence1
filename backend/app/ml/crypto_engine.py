"""Training, walk-forward validation, ensemble weighting, live prediction, drift and model-health for the
crypto hourly-settlement research models."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.ml import registry
from app.ml.core import binary_metrics, combine, optimize_weights, psi, reliability_curve, walk_forward
from app.ml.crypto_features import FEATURES, WINDOW_MIN, build_frame, p_above_strike
from app.ml.models import MODEL_LABELS, MODEL_NAMES, FittedModel, feature_importance, fit_model
from app.models import BookSnapshot, PredictionLog
from app.reliability import as_utc, health, utcnow
from app.services import market
from app.services.regime import describe_current, liquidity_state

MIN_SAMPLES = 3000
_train_locks: dict[str, asyncio.Lock] = {}


def family(asset: str) -> str:
    return f"crypto_{asset.upper()}_1h"


class InsufficientData(RuntimeError):
    pass


def _fit_all(X: pd.DataFrame, y: np.ndarray, tune: bool) -> dict[str, FittedModel]:
    return {name: fit_model(name, X, y, tune=tune) for name in MODEL_NAMES}


def train(asset: str, candles: pd.DataFrame | None = None, n_folds: int = 5) -> dict[str, Any]:
    """CPU-bound: run in a worker thread."""
    asset = asset.upper()
    c5 = candles if candles is not None else market.load_candles(asset, "5m")
    if c5.empty:
        raise InsufficientData(f"no stored 5m candles for {asset}; run a data sync first")
    frame = build_frame(c5)
    if len(frame) < MIN_SAMPLES:
        raise InsufficientData(f"{len(frame)} labeled samples for {asset}; need >= {MIN_SAMPLES}")
    frame = frame.sort_values("decision_time")
    X = frame[FEATURES + ["regime"]].reset_index(drop=True)
    y = frame["y"].to_numpy()
    groups = frame["window_start"].astype("int64").to_numpy()

    oos: dict[str, np.ndarray] = {m: np.full(len(y), np.nan) for m in MODEL_NAMES}
    fold_ids = np.full(len(y), -1)
    for k, fold in enumerate(walk_forward(groups, n_folds=n_folds)):
        models = _fit_all(X.iloc[fold.train], y[fold.train], tune=True)
        for name, fm in models.items():
            oos[name][fold.test] = fm.predict(X.iloc[fold.test])
        fold_ids[fold.test] = k
    mask = fold_ids >= 0
    per_model = {m: binary_metrics(y[mask], oos[m][mask]) for m in MODEL_NAMES}

    # Nested ensemble evaluation: fold k uses weights learned only from folds < k.
    ens = np.full(len(y), np.nan)
    for k in range(1, n_folds):
        prev, cur = (fold_ids >= 0) & (fold_ids < k), fold_ids == k
        w = optimize_weights({m: oos[m][prev] for m in MODEL_NAMES}, y[prev])
        ens[cur] = sum(w[m] * oos[m][cur] for m in MODEL_NAMES)
    emask = ~np.isnan(ens)
    ens_metrics = binary_metrics(y[emask], ens[emask])
    # Apples-to-apples: every model scored on exactly the folds the ensemble is scored on.
    same_folds = {m: binary_metrics(y[emask], oos[m][emask]) for m in MODEL_NAMES}
    b_stat = same_folds["statistical"]["brier"]
    ens_metrics["brier_skill_vs_statistical_baseline"] = 1 - ens_metrics["brier"] / b_stat if b_stat > 0 else None
    weights = optimize_weights({m: oos[m][mask] for m in MODEL_NAMES}, y[mask])

    regimes = X["regime"].to_numpy()
    by_regime: dict[str, Any] = {}
    for r in sorted({str(v) for v in regimes[emask] if isinstance(v, str)}):
        rm = emask & (regimes == r)
        if rm.sum() >= 50:
            by_regime[r] = {"ensemble": binary_metrics(y[rm], ens[rm]),
                            "statistical": binary_metrics(y[rm], oos["statistical"][rm])}

    final = _fit_all(X, y, tune=True)
    ref_sample = X[FEATURES].sample(min(3000, len(X)), random_state=1).to_numpy()
    version = f"{family(asset)}-{utcnow():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}"
    metrics = {
        "per_model": per_model, "per_model_same_folds": same_folds, "ensemble": ens_metrics, "by_regime": by_regime,
        "reliability": reliability_curve(y[emask], ens[emask]),
        "feature_importance": feature_importance(final),
        "validation": {"scheme": f"expanding walk-forward, {n_folds} folds, 1-window embargo; "
                                 "calibration on last 20% of each training set; nested ensemble weights",
                       "oos_samples": int(mask.sum()), "ensemble_oos_samples": int(emask.sum())},
        "promotion_rules": registry.PROMOTION_RULES,
    }
    path = registry.save_bundle(version, {
        "models": final, "weights": weights, "features": FEATURES, "ref_sample": ref_sample, "asset": asset,
        "oos": {"decision_time": frame["decision_time"].to_numpy()[emask], "y": y[emask], "p": ens[emask],
                "p_stat": oos["statistical"][emask], "window_start": frame["window_start"].to_numpy()[emask],
                "regime": regimes[emask], "tau_min": frame["tau_min"].to_numpy()[emask]},
    })
    start, end = frame["decision_time"].min().to_pydatetime(), frame["decision_time"].max().to_pydatetime()
    info = registry.register(family(asset), version, path, len(y), start, end, metrics, weights, FEATURES,
                             notes=f"trained on {len(y)} samples")
    health.success(f"model:{family(asset)}", kind="model", version=version)
    if info["status"] == "candidate":
        info["promotion_check"] = promotion_check(asset, version)
    return info


def promotion_check(asset: str, candidate: str) -> dict[str, Any]:
    """Compare candidate vs active on observations that are out-of-sample for BOTH models."""
    act = registry.active(family(asset))
    if act is None:
        return {"eligible": True, "reason": "no active model"}
    cand = registry.load_bundle(candidate)
    act_end = datetime.fromisoformat(act["data_end"])
    oos = cand["oos"]
    times = pd.to_datetime(oos["decision_time"], utc=True)
    shared = times > act_end + timedelta(minutes=WINDOW_MIN)
    n = int(shared.sum())
    rules = registry.PROMOTION_RULES
    if n < rules["min_shared_holdout"]:
        return {"eligible": False, "n_shared": n, "reason": f"only {n} shared out-of-sample observations "
                f"(need {rules['min_shared_holdout']}); wait for more data"}
    c5 = market.load_candles(asset, "5m")
    frame = build_frame(c5)
    frame = frame[pd.to_datetime(frame["decision_time"], utc=True).isin(times[shared])]
    act_b = registry.load_bundle(act["version"])
    p_act = _ensemble_predict(act_b, frame)
    y = frame["y"].to_numpy()
    cand_map = dict(zip(times[shared], oos["p"][shared], strict=True))
    p_cand = np.array([cand_map[t] for t in pd.to_datetime(frame["decision_time"], utc=True)])
    m_act, m_cand = binary_metrics(y, p_act), binary_metrics(y, p_cand)
    ok = (m_act["brier"] - m_cand["brier"] >= rules["min_brier_improvement"]) and m_cand["ece"] <= rules["max_ece"]
    return {"eligible": bool(ok), "n_shared": int(len(y)), "candidate": m_cand, "active": m_act,
            "active_version": act["version"],
            "reason": "candidate beats active on shared holdout" if ok else "candidate does not meet promotion rules"}


def _ensemble_predict(bundle: dict[str, Any], X: pd.DataFrame) -> np.ndarray:
    models: dict[str, FittedModel] = bundle["models"]
    w = bundle["weights"]
    return np.asarray(sum(w[m] * models[m].predict(X) for m in models if m in w))


def _recent_frame(asset: str) -> pd.DataFrame:
    since = utcnow() - timedelta(days=4)
    c5 = market.load_candles(asset, "5m", since=since)
    if len(c5) < 300:
        raise InsufficientData(f"only {len(c5)} recent 5m bars stored for {asset}")
    return build_frame(c5, with_target=False)


def _book_context(asset: str) -> dict[str, Any]:
    with session_scope() as s:
        rows = s.execute(
            select(BookSnapshot.ts, BookSnapshot.spread_bps, BookSnapshot.imbalance, BookSnapshot.bid_depth,
                   BookSnapshot.ask_depth).where(BookSnapshot.symbol == asset)
            .order_by(BookSnapshot.ts.desc()).limit(1500)
        ).all()
    if not rows:
        return {"available": False, "note": "no order-book snapshots recorded yet"}
    last = rows[0]
    liq = liquidity_state(last.spread_bps, last.bid_depth + last.ask_depth,
                          [r.spread_bps for r in rows[1:]], [r.bid_depth + r.ask_depth for r in rows[1:]])
    return {"available": True, "as_of": as_utc(last.ts).isoformat(), "spread_bps": last.spread_bps,  # type: ignore[union-attr]
            "imbalance": last.imbalance, "liquidity": liq,
            "used_in_model": False,
            "note": "Order-book features are recorded live and shown for context; not yet a model input "
                    "(no historical book data from free providers)."}


def predict(asset: str, log: bool = True) -> dict[str, Any]:
    asset = asset.upper()
    act = registry.active(family(asset))
    if act is None:
        raise InsufficientData(f"no trained model for {asset}")
    bundle = registry.load_bundle(act["version"])
    frame = _recent_frame(asset)
    row = frame.iloc[[-1]]
    models: dict[str, FittedModel] = bundle["models"]
    probs = {m: float(fm.predict(row)[0]) for m, fm in models.items()}
    ens = combine(probs, bundle["weights"])
    dt = pd.Timestamp(row["decision_time"].iloc[0]).to_pydatetime()
    win_end = pd.Timestamp(row["window_end"].iloc[0]).to_pydatetime()
    regime_df = frame[["regime", "vol_pct", "trend_t"]]
    reg = describe_current(_regime_view(asset), _book_context(asset).get("liquidity"))
    age = (utcnow() - dt).total_seconds()
    window_closed = win_end <= utcnow()
    m = act["metrics"]
    out = {
        "asset": asset, "model_version": act["version"], "trained_at": act["created_at"],
        "decision_time": dt.isoformat(), "settlement_time": win_end.isoformat(),
        "minutes_to_settlement": float(row["tau_min"].iloc[0]),
        "reference_price": float(row["ref"].iloc[0]), "price_at_decision": float(row["price"].iloc[0]),
        "contract": f"{asset} closes the current UTC hour above its opening price (research definition)",
        **ens,
        "models": {k: {"label": MODEL_LABELS[k], **v} for k, v in ens["contributions"].items()},
        "historical_reliability": {k: {"brier": v["brier"], "log_loss": v["log_loss"], "roc_auc": v["roc_auc"],
                                       "ece": v["ece"]} for k, v in m.get("per_model_same_folds", m["per_model"]).items()},
        "ensemble_validation": m["ensemble"],
        "calibration_curve": m["reliability"],
        "regime": reg, "regime_series_tail": regime_df.tail(1).to_dict("records"),
        "order_book": _book_context(asset),
        "data_age_seconds": age,
        # A prediction whose settlement time has passed must never be shown as current.
        "data_status": "window_closed" if window_closed else ("fresh" if age < 900 else "stale"),
        "status_note": ("The latest completed bar belongs to a window that has already settled; the next decision "
                        "point is after the first 5-minute bar of the new hour closes.") if window_closed else None,
        "disclaimer": "Research probability estimate from historical patterns. Not a forecast guarantee or advice.",
    }
    if log and out["data_status"] == "fresh":
        _log_prediction(family(asset), act["version"], dt, win_end, out["reference_price"], out["p_up"],
                        str(reg.get("regime")))
    return out


def _regime_view(asset: str) -> pd.DataFrame:
    from app.services.regime import regime_frame

    c5 = market.load_candles(asset, "5m", since=utcnow() - timedelta(days=10))
    return regime_frame(c5["close"])


def _log_prediction(fam: str, version: str, ts: datetime, settle: datetime, ref: float, p: float, regime: str) -> None:
    with session_scope() as s:
        exists = s.scalar(select(PredictionLog.id).where(PredictionLog.family == fam, PredictionLog.ts == ts))
        if not exists:
            s.add(PredictionLog(family=fam, version=version, ts=ts, settle_at=settle, reference_price=ref, p_up=p,
                                regime=regime))


def resolve_predictions(asset: str) -> int:
    """Attach realized outcomes to logged predictions whose settlement bar is stored."""
    fam = family(asset)
    c5 = market.load_candles(asset, "5m", since=utcnow() - timedelta(days=8))
    if c5.empty:
        return 0
    n = 0
    with session_scope() as s:
        pend = s.scalars(select(PredictionLog).where(PredictionLog.family == fam, PredictionLog.outcome.is_(None),
                                                     PredictionLog.settle_at < utcnow())).all()
        for p in pend:
            last_bar = pd.Timestamp(as_utc(p.settle_at)) - pd.Timedelta(minutes=5)
            if last_bar in c5.index:
                close = float(c5.loc[last_bar, "close"])
                if close != p.reference_price:
                    p.outcome = int(close > p.reference_price)
                    n += 1
            elif as_utc(p.settle_at) < utcnow() - timedelta(days=2):  # type: ignore[operator]
                p.outcome = -1  # unresolvable (missing settlement bar): excluded from scoring, not guessed
    return n


def model_health(asset: str) -> dict[str, Any]:
    asset = asset.upper()
    fam = family(asset)
    act = registry.active(fam)
    if act is None:
        return {"asset": asset, "status": "no_model"}
    out: dict[str, Any] = {"asset": asset, "family": fam, "version": act["version"], "trained_at": act["created_at"],
                           "data_end": act["data_end"], "validation": act["metrics"]["ensemble"]}
    with session_scope() as s:
        rows = s.execute(select(PredictionLog.p_up, PredictionLog.outcome, PredictionLog.ts)
                         .where(PredictionLog.family == fam, PredictionLog.outcome.in_([0, 1]))
                         .order_by(PredictionLog.ts.desc()).limit(500)).all()
    if len(rows) >= 30:
        y = np.array([r.outcome for r in rows], dtype=float)
        p = np.array([r.p_up for r in rows])
        live = binary_metrics(y, p)
        out["live"] = live
        degraded = live["brier"] > act["metrics"]["ensemble"]["brier"] + 0.02
        out["performance_drift"] = {"degraded": bool(degraded), "live_brier": live["brier"],
                                    "validation_brier": act["metrics"]["ensemble"]["brier"]}
    else:
        out["live"] = {"n": len(rows), "note": "fewer than 30 resolved live predictions"}
        out["performance_drift"] = None
    try:
        bundle = registry.load_bundle(act["version"])
        recent = _recent_frame(asset).tail(288)
        ref = bundle["ref_sample"]
        feats = {f: psi(ref[:, i], recent[f].to_numpy()) for i, f in enumerate(FEATURES) if not f.startswith("regime_")}
        valid = {k: v for k, v in feats.items() if v == v}
        worst = max(valid.values()) if valid else float("nan")
        out["feature_drift"] = {"psi": valid, "max_psi": worst,
                                "status": "drift" if worst > 0.25 else "moderate" if worst > 0.1 else "stable"}
    except Exception as e:  # noqa: BLE001
        out["feature_drift"] = {"status": "unknown", "error": str(e)[:200]}
    age_h = (utcnow() - datetime.fromisoformat(act["data_end"])).total_seconds() / 3600
    status = "healthy"
    if (out.get("performance_drift") or {}).get("degraded") or out["feature_drift"].get("status") == "drift":
        status = "degraded"
    if age_h > 24 * 7:
        status = "stale" if status == "healthy" else status
    out["status"] = status
    out["model_age_hours"] = age_h
    return out


async def train_async(asset: str) -> dict[str, Any]:
    lock = _train_locks.setdefault(asset, asyncio.Lock())
    if lock.locked():
        raise RuntimeError(f"training already running for {asset}")
    async with lock:
        return await asyncio.to_thread(train, asset)


def strike_context(asset: str) -> dict[str, Any]:
    """Features + active bundle loaded once, then reused for many strikes."""
    frame = _recent_frame(asset)
    act = registry.active(family(asset))
    return {"row": frame.iloc[[-1]].copy(), "bundle": registry.load_bundle(act["version"]) if act else None}


def strike_probability(asset: str, price: float, strike: float, close_time: datetime,
                       ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    """P(price at close_time > strike). Uses the ensemble when the horizon is inside the training distribution
    (<= 60 min), otherwise only the driftless statistical model (flagged)."""
    tau = (close_time - utcnow()).total_seconds() / 60
    ctx = ctx or strike_context(asset)
    row = ctx["row"].copy()
    sigma = float(row["vol_1d"].iloc[0])
    p_stat = p_above_strike(price, strike, sigma, tau)
    if 0 < tau < WINDOW_MIN:
        bundle = ctx["bundle"]
        if bundle:
            row["dist_ref"] = np.log(price / strike)
            row["tau_min"] = tau
            row["z_dist"] = row["dist_ref"] / (sigma * np.sqrt(tau / 5))
            probs = {m: float(fm.predict(row)[0]) for m, fm in bundle["models"].items()}
            ens = combine(probs, bundle["weights"])
            return {"p": ens["p_up"], "method": "ensemble", "uncertain": ens["uncertain"],
                    "disagreement": ens["disagreement_std"], "tau_min": tau, "p_statistical": p_stat}
    return {"p": p_stat, "method": "statistical_only (horizon outside model training range)", "uncertain": True,
            "disagreement": None, "tau_min": tau, "p_statistical": p_stat}


def now() -> datetime:
    return datetime.now(UTC)
