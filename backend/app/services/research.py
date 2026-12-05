"""Event studies (news vs. price behaviour) and cross-asset correlation research.

Event study: for each qualifying news item, returns and realized volatility are measured on stored 5m bars in a
pre-window and post-window around the publication time (aligned to the next bar boundary). Abnormal return =
post-window return minus the expected return (zero-drift) scaled by the pre-window volatility (z-score).
Aggregate CAR significance uses a cross-sectional t-test. Caveats: publication timestamps are the publisher's,
stories overlap (confounding), and correlation is not causation."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import select

from app.db import session_scope
from app.models import NewsItem
from app.providers.macro import fred_series
from app.reliability import as_utc, utcnow
from app.services import market

CAVEATS = [
    "Association only: price changes around a headline may be caused by other news, flows, or chance.",
    "Publication timestamps come from publishers' feeds and can lag the actual information release.",
    "Overlapping events share the same price moves (confounding); results are not independent.",
    "Small samples produce wide confidence intervals.",
]


def event_window_stats(c5: pd.DataFrame, t0: pd.Timestamp, pre: int = 12, post: int = 12) -> dict[str, Any] | None:
    """pre/post in 5m bars. t0 aligned to the first bar opening at or after publication."""
    idx = c5.index
    pos = idx.searchsorted(t0.ceil("5min"))
    if pos - pre < 1 or pos + post > len(idx):
        return None
    win = c5.iloc[pos - pre - 1 : pos + post]
    # Require contiguous bars (no missing data inside the window)
    if (win.index[-1] - win.index[0]) != pd.Timedelta(minutes=5 * (len(win) - 1)):
        return None
    lr = np.log(win["close"]).diff().dropna()
    pre_r, post_r = lr.iloc[:pre], lr.iloc[pre:]
    sd = float(pre_r.std(ddof=1))
    car = float(post_r.sum())
    return {
        "pre_return": float(pre_r.sum()), "post_return": car, "pre_vol": sd, "post_vol": float(post_r.std(ddof=1)),
        "car_z": car / (sd * math.sqrt(post)) if sd > 0 else float("nan"),
        "volume_ratio": float(c5["volume"].iloc[pos : pos + post].mean() / max(1e-12, c5["volume"].iloc[pos - pre : pos].mean())),
        "path": [float(x) for x in np.cumsum(lr.to_numpy()) - float(pre_r.sum())],
    }


def event_study(asset: str = "BTC", min_relevance: float = 0.4, days: int = 14, category: str | None = None,
                pre: int = 12, post: int = 12) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    c5 = market.load_candles(asset, "5m", since=since - timedelta(hours=3))
    if c5.empty:
        return {"asset": asset, "events": 0, "note": "no stored 5m candles"}
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since, NewsItem.relevance >= min_relevance)
                         .order_by(NewsItem.published_at)).all()
        items = [(r.id, r.headline, r.source, r.url, as_utc(r.published_at), r.categories, r.assets, r.sentiment,
                  r.cluster_id, r.event_tags) for r in rows]
    seen_clusters: set[str] = set()
    events: list[dict[str, Any]] = []
    for nid, h, src, url, pub, cats, assets, sent, cid, tags in items:
        if "publish_time_unknown" in (tags or []):
            continue
        if category and category not in cats:
            continue
        if asset not in assets and "crypto" not in cats and category is None:
            continue
        if cid in seen_clusters:
            continue  # first report of a story only
        seen_clusters.add(cid)
        st = event_window_stats(c5, pd.Timestamp(pub), pre, post)
        if st is None:
            continue
        events.append({"news_id": nid, "headline": h, "source": src, "url": url, "published_at": pub.isoformat(),  # type: ignore[union-attr]
                       "sentiment": (sent or {}).get("label"), **st})
    out: dict[str, Any] = {"asset": asset, "window_bars": {"pre": pre, "post": post, "bar": "5m"},
                           "events": len(events), "caveats": CAVEATS, "items": events[-100:]}
    if len(events) >= 5:
        z = np.array([e["car_z"] for e in events if e["car_z"] == e["car_z"]])
        absz = np.abs(z)
        t, p = stats.ttest_1samp(z, 0.0)
        out["aggregate"] = {
            "mean_car_z": float(z.mean()), "t_stat": float(t), "p_value": float(p),
            "mean_abs_car_z": float(absz.mean()),
            "note": "Under no effect and correct vol scaling, mean |z| would be about 0.80.",
            "mean_vol_ratio_post_pre": float(np.nanmean([e["post_vol"] / e["pre_vol"] for e in events if e["pre_vol"] > 0])),
            "avg_path": np.mean([e["path"] for e in events], axis=0).tolist(),
        }
        for lab in ("positive", "negative", "neutral"):
            zz = np.array([e["car_z"] for e in events if e["sentiment"] == lab and e["car_z"] == e["car_z"]])
            if len(zz) >= 3:
                out.setdefault("by_sentiment", {})[lab] = {"n": len(zz), "mean_car_z": float(zz.mean())}
    else:
        out["aggregate"] = None
        out["note"] = "Fewer than 5 usable events; news history accumulates while the app runs."
    return out


# ---------------------------------------------------------------- cross-asset correlation
PAIRS = [("BTC", "COIN"), ("BTC", "MSTR"), ("^NDX", "NVDA"), ("^NDX", "AAPL"), ("^NDX", "MSFT"), ("DGS10", "^NDX"),
         ("^VIX", "^GSPC"), ("GC=F", "^GSPC"), ("BTC", "^NDX")]


async def daily_series(sym: str) -> pd.Series:
    if sym in ("DGS10",):
        obs = await fred_series(sym)
        s = pd.Series({pd.Timestamp(d.date()): v for d, v in obs})
        return s.diff().rename(sym)  # yield changes (pp), not returns
    if sym in ("BTC", "ETH", "SOL"):
        res = await market.live_candles(sym, "1d", "crypto", limit=800)
    else:
        res = await market.live_candles(sym, "1d", "equity", limit=800)
    closes = pd.Series({pd.Timestamp(b.ts.date()): b.close for b in res["bars"]})
    return np.log(closes).diff().rename(sym)


async def correlations(window: int = 60, symbols: list[str] | None = None) -> dict[str, Any]:
    syms = symbols or sorted({s for p in PAIRS for s in p})
    series: dict[str, pd.Series] = {}
    errors: dict[str, str] = {}
    for s in syms:
        try:
            series[s] = await daily_series(s)
        except Exception as e:  # noqa: BLE001
            errors[s] = str(e)[:160]
    if len(series) < 2:
        return {"error": "insufficient data", "errors": errors}
    # Align on common dates (equity trading days); crypto weekend returns are dropped, not merged.
    df = pd.concat(series.values(), axis=1, join="inner").dropna()
    df = df.iloc[-750:]
    corr = df.corr()
    rolling: dict[str, Any] = {}
    for a, b in PAIRS:
        if a in df and b in df:
            rc = df[a].rolling(window).corr(df[b]).dropna()
            n = len(df)
            r = float(corr.loc[a, b])
            ci = _fisher_ci(r, n)
            rolling[f"{a}~{b}"] = {"full_period": r, "ci95": ci, "n": n,
                                   "latest_rolling": float(rc.iloc[-1]) if len(rc) else None,
                                   "series": [{"t": i.date().isoformat(), "r": float(v)} for i, v in rc.iloc[-250:].items()]}
    return {
        "label": "Historical correlation of daily returns (yields: daily changes). Correlation is not causation.",
        "window": window, "start": df.index[0].date().isoformat(), "end": df.index[-1].date().isoformat(),
        "n_days": len(df), "matrix": {"symbols": list(corr.columns), "values": corr.round(4).values.tolist()},
        "pairs": rolling, "errors": errors,
        "sources": {"crypto": "Coinbase daily candles", "equities": "Yahoo chart (delayed, unofficial)", "DGS10": "FRED"},
    }


def _fisher_ci(r: float, n: int) -> list[float] | None:
    if n < 10 or abs(r) >= 1:
        return None
    z = math.atanh(r)
    se = 1 / math.sqrt(n - 3)
    return [math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)]
