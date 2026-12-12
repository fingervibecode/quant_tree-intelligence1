"""TACTICS: research runs over many assets/timeframes, the live tactic opportunity finder and forward tracking.

Nothing here places orders. A 'confirmed' setup is tracked forward on new bars with the strategy's tested exits so the
live behaviour of each strategy can be compared with its backtest; it is labelled as a simulated paper result."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import StrategyResult, StrategyRun, StrategyVersion, TacticSignal, TacticState, Watchlist
from app.reliability import as_utc, health, utcnow
from app.services import market, vix
from app.services import strategies as st
from app.services.strategy_features import Feats, mirror

log = logging.getLogger("qti.tactics")

TF_SECONDS = {"15m": 900, "1h": 3600, "1d": 86400}
DATASETS: list[dict[str, Any]] = [
    {"asset": "SPY", "name": "S&P 500 ETF", "cls": "etf", "group": "Major indices", "tfs": ["1d", "1h", "15m"]},
    {"asset": "QQQ", "name": "Nasdaq-100 ETF", "cls": "etf", "group": "Major indices", "tfs": ["1d", "1h", "15m"]},
    {"asset": "IWM", "name": "Russell 2000 ETF", "cls": "etf", "group": "Major indices", "tfs": ["1d"]},
    {"asset": "AAPL", "name": "Apple", "cls": "equity", "group": "US equities", "tfs": ["1d", "1h", "15m"]},
    {"asset": "NVDA", "name": "NVIDIA", "cls": "equity", "group": "US equities", "tfs": ["1d", "1h", "15m"]},
    {"asset": "MSFT", "name": "Microsoft", "cls": "equity", "group": "US equities", "tfs": ["1d", "1h"]},
    {"asset": "TSLA", "name": "Tesla", "cls": "equity", "group": "US equities", "tfs": ["1d", "1h"]},
    {"asset": "AMZN", "name": "Amazon", "cls": "equity", "group": "US equities", "tfs": ["1d"]},
    {"asset": "META", "name": "Meta Platforms", "cls": "equity", "group": "US equities", "tfs": ["1d"]},
    {"asset": "GOOGL", "name": "Alphabet", "cls": "equity", "group": "US equities", "tfs": ["1d"]},
    {"asset": "AMD", "name": "AMD", "cls": "equity", "group": "US equities", "tfs": ["1d"]},
    {"asset": "GC=F", "name": "Gold (COMEX futures)", "cls": "gold", "group": "Gold", "tfs": ["1d", "1h", "15m"]},
    {"asset": "SOL", "name": "Solana", "cls": "crypto", "group": "Solana", "tfs": ["1d", "1h", "15m"]},
    {"asset": "BTC", "name": "Bitcoin", "cls": "crypto", "group": "Other crypto", "tfs": ["1d", "1h", "15m"]},
    {"asset": "ETH", "name": "Ethereum", "cls": "crypto", "group": "Other crypto", "tfs": ["1d", "1h", "15m"]},
]
BY_ASSET = {d["asset"]: d for d in DATASETS}
GROUPS = ["US equities", "Major indices", "Gold", "Solana", "Other crypto"]


def completed_only(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Drop a still-forming last bar (daily bars are stamped at the session date)."""
    if df.empty or tf == "1d":
        return df
    if df.index[-1] + pd.Timedelta(seconds=TF_SECONDS[tf]) > pd.Timestamp.now(tz="UTC"):
        return df.iloc[:-1]
    return df


def _resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    return df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()


async def load(asset: str, tf: str, research: bool = True) -> tuple[pd.DataFrame, str]:
    """OHLCV for an asset/timeframe. Research uses the longest history the free sources provide."""
    d = BY_ASSET.get(asset, {"cls": "equity"})
    cls = d["cls"]
    ttl = 6 * 3600 if research else (240 if tf != "1d" else 1800)
    if cls == "crypto":
        if tf == "15m":
            raw = market.load_candles(asset, "5m")
            if len(raw) > 500:
                return completed_only(_resample(raw, "15min"), tf), "Coinbase 5-minute candles (stored), resampled to 15m"
        y = f"{asset}-USD"
        df = await vix._series(y, tf, "10y" if tf == "1d" else ("730d" if tf == "1h" else "60d"), ttl)
        return completed_only(df, tf), f"Yahoo Finance {y} ({tf}, delayed)"
    if tf == "1d" and cls in ("equity", "etf"):
        df = market.load_candles(asset, "1d")
        if len(df) > 500:
            df = df.copy()
            df.index = pd.DatetimeIndex(df.index.tz_convert("America/New_York").date).tz_localize("UTC")
            return df[~df.index.duplicated(keep="last")], "Yahoo Finance daily bars (stored, split-adjusted)"
    rng = "10y" if tf == "1d" else ("730d" if tf == "1h" else "60d")
    if not research and tf != "1d":
        rng = "60d" if tf == "1h" else "20d"
    if not research and tf == "1d":
        rng = "2y"
    df = await vix._series(asset, tf, rng, ttl)
    return completed_only(df, tf), f"Yahoo Finance {asset} ({tf}, delayed ~15 min)"


def _bench_symbol(asset: str) -> str | None:
    cls = BY_ASSET.get(asset, {"cls": "equity"})["cls"]
    if cls == "crypto":
        return None if asset == "BTC" else "BTC"
    return None if asset == "SPY" else "SPY"


async def _vix_daily() -> pd.Series | None:
    try:
        v = market.load_candles("^VIX", "1d")["close"]
        v.index = v.index.tz_convert("America/New_York").normalize().tz_localize(None)
        return v
    except Exception:  # noqa: BLE001
        return None


def seed_versions() -> None:
    with session_scope() as s:
        have = {(r.strategy, r.version) for r in s.scalars(select(StrategyVersion)).all()}
        for x in st.LIBRARY:
            if (x.key, x.version) not in have:
                s.add(StrategyVersion(strategy=x.key, version=x.version, status="active",
                                      params={"variants": x.variants, "stop_atr": x.stop_atr, "target_atr": x.target_atr,
                                              "max_bars": x.max_bars, "sides": list(x.sides)},
                                      reason="Initial rule set."))


# ====================================================================== research run
_running = False


async def run_research(force: bool = False) -> dict[str, Any]:
    """Backtest every strategy on every dataset (walk-forward, out-of-sample) and store the results as a new run."""
    global _running
    if _running:
        return {"status": "already running"}
    with session_scope() as s:
        last = s.scalars(select(StrategyRun).where(StrategyRun.status == "done").order_by(StrategyRun.id.desc()).limit(1)).first()
        if last and not force and last.finished_at and utcnow() - as_utc(last.finished_at) < timedelta(hours=20):  # type: ignore[operator]
            return {"status": "fresh", "run_id": last.id}
    _running = True
    seed_versions()
    with session_scope() as s:
        run = StrategyRun(status="running", engine_version=st.VERSION, notes={"costs": st.COST_NOTE})
        s.add(run)
        s.flush()
        run_id = run.id
    errors: dict[str, str] = {}
    n_rows = 0
    try:
        vx = await _vix_daily()
        cache: dict[tuple[str, str], tuple[pd.DataFrame, str]] = {}
        for d in DATASETS:
            for tf in d["tfs"]:
                try:
                    cache[(d["asset"], tf)] = await load(d["asset"], tf)
                except Exception as e:  # noqa: BLE001
                    errors[f"{d['asset']} {tf}"] = str(e)[:200]
        for b in ("SPY", "BTC"):
            for tf in ("1d", "1h", "15m"):
                if (b, tf) not in cache:
                    try:
                        cache[(b, tf)] = await load(b, tf)
                    except Exception as e:  # noqa: BLE001
                        errors[f"{b} {tf}"] = str(e)[:200]
        pooled: dict[tuple[str, str, str, str], list[float]] = {}
        for d in DATASETS:
            for tf in d["tfs"]:
                if (d["asset"], tf) not in cache:
                    continue
                df, src = cache[(d["asset"], tf)]
                bsym = _bench_symbol(d["asset"])
                bench = None
                if bsym and (bsym, tf) in cache:
                    bench = cache[(bsym, tf)][0]["close"]
                res = await asyncio.to_thread(st.research, df, tf, d["cls"], None, bench, vx)
                rows = []
                for r in res:
                    for side, x in r["sides"].items():
                        x["equity"] = x["equity"][-300:]
                        rows.append(StrategyResult(
                            run_id=run_id, strategy=r["strategy"], version=r["version"], asset=d["asset"], asset_class=d["cls"],
                            timeframe=tf, side=side, n_trades=x["oos"].get("n", 0), reliability=x["reliability"],
                            rank_score=st.score_result(x) if x["oos"].get("n", 0) >= 30 else None,
                            period_start=r["period_start"], period_end=r["period_end"], data_source=src,
                            payload=st.jsonable({**x, "oos_start": r["oos_start"], "bars": r["bars"]})))
                        pooled.setdefault((r["strategy"], tf, d["group"], side), []).extend(e["net"] for e in x["equity"])
                with session_scope() as s:
                    s.add_all(rows)
                n_rows += len(rows)
                await asyncio.sleep(0)
        # pooled results per asset group (sample = all out-of-sample trades of the group's assets)
        prow = []
        for (key, tf, group, side), nets in pooled.items():
            a = np.array(nets)
            if len(a) == 0:
                continue
            w, lo = a[a > 0].sum(), -a[a <= 0].sum()
            m = {"n": len(a), "win_rate": float((a > 0).mean()), "expectancy": float(a.mean()),
                 "profit_factor": float(w / lo) if lo > 0 else 99.0, "avg_win": float(a[a > 0].mean()) if (a > 0).any() else 0.0,
                 "avg_loss": float(a[a <= 0].mean()) if (a <= 0).any() else 0.0}
            prow.append(StrategyResult(run_id=run_id, strategy=key, version=st.VERSION, asset=group, asset_class="pooled",
                                       timeframe=tf, side=side, n_trades=len(a), reliability=st.reliability(len(a)),
                                       rank_score=None, period_start="", period_end="", data_source="pooled out-of-sample trades",
                                       payload=st.jsonable({"oos": m})))
        with session_scope() as s:
            s.add_all(prow)
            run_row = s.get(StrategyRun, run_id)
            if run_row:
                run_row.status, run_row.finished_at = "done", utcnow()
                run_row.notes = {**(run_row.notes or {}), "errors": errors, "rows": n_rows, "datasets": len(cache)}
            # keep every run's metrics; drop the bulky per-trade series of runs older than the last three
            old = [x for x in s.scalars(select(StrategyRun.id).where(StrategyRun.status == "done").order_by(StrategyRun.id.desc())).all()][3:]
            for rid in old:
                for row in s.scalars(select(StrategyResult).where(StrategyResult.run_id == rid)).all():
                    if row.payload and "equity" in row.payload:
                        row.payload = {k: v for k, v in row.payload.items() if k != "equity"}
        health.success("tactics:research", kind="job")
        return {"status": "done", "run_id": run_id, "rows": n_rows, "errors": errors}
    except Exception as e:
        health.failure("tactics:research", e, kind="job")
        with session_scope() as s:
            run_row = s.get(StrategyRun, run_id)
            if run_row:
                run_row.status, run_row.finished_at, run_row.notes = "failed", utcnow(), {**(run_row.notes or {}), "error": str(e)[:300]}
        raise
    finally:
        _running = False


def latest_run_id() -> int | None:
    with session_scope() as s:
        r = s.scalars(select(StrategyRun).where(StrategyRun.status == "done").order_by(StrategyRun.id.desc()).limit(1)).first()
        return r.id if r else None


def results(run_id: int | None = None, strategy: str | None = None) -> list[dict[str, Any]]:
    rid = run_id or latest_run_id()
    if rid is None:
        return []
    with session_scope() as s:
        q = select(StrategyResult).where(StrategyResult.run_id == rid)
        if strategy:
            q = q.where(StrategyResult.strategy == strategy)
        rows = s.scalars(q).all()
        return [{"strategy": r.strategy, "version": r.version, "asset": r.asset, "asset_class": r.asset_class,
                 "name": BY_ASSET.get(r.asset, {}).get("name", r.asset), "group": BY_ASSET.get(r.asset, {}).get("group", r.asset),
                 "timeframe": r.timeframe, "side": r.side, "n": r.n_trades, "reliability": r.reliability, "rank_score": r.rank_score,
                 "period_start": r.period_start, "period_end": r.period_end, "data_source": r.data_source,
                 "payload": r.payload if strategy else {k: v for k, v in (r.payload or {}).items() if k in ("oos", "positive_folds", "fold_count", "oos_start", "folds", "conditions")}}
                for r in rows]


def run_info(run_id: int | None = None) -> dict[str, Any] | None:
    rid = run_id or latest_run_id()
    with session_scope() as s:
        r = s.get(StrategyRun, rid) if rid else None
        running = s.scalars(select(StrategyRun).where(StrategyRun.status == "running").limit(1)).first()
        if not r:
            return {"running": bool(running) or _running} if (running or _running) else None
        return {"id": r.id, "started_at": as_utc(r.started_at).isoformat(), "finished_at": as_utc(r.finished_at).isoformat() if r.finished_at else None,  # type: ignore[union-attr]
                "status": r.status, "engine_version": r.engine_version, "notes": r.notes, "running": _running}


def overview() -> dict[str, Any]:
    """Library + best asset/timeframe per strategy (only adequately sampled out-of-sample results are ranked)."""
    res = results()
    lib = []
    for s in st.LIBRARY:
        mine = [r for r in res if r["strategy"] == s.key and r["asset_class"] != "pooled"]
        ranked = sorted([r for r in mine if r["rank_score"] is not None], key=lambda r: -r["rank_score"])
        best = ranked[0] if ranked else None
        pooled = [r for r in res if r["strategy"] == s.key and r["asset_class"] == "pooled"]
        by_tf: dict[str, list[float]] = {}
        for r in mine:
            m = r["payload"]["oos"]
            if m.get("n", 0) >= 30:
                by_tf.setdefault(r["timeframe"], []).append(m["expectancy"])
        lib.append({
            "key": s.key, "name": s.name, "category": s.category, "version": s.version, "what": s.what, "why": s.why,
            "fails": s.fails, "recognize": s.recognize, "confirm": s.confirm, "entry": s.entry, "exit": s.exit_text,
            "sides": list(s.sides), "intraday_only": s.intraday_only, "timeframes": list(s.timeframes),
            "variants": s.variants, "stop_atr": s.stop_atr, "target_atr": s.target_atr, "max_bars": s.max_bars,
            "tests": len(mine), "adequate_tests": sum(1 for r in mine if r["reliability"] == "adequate"),
            "positive_tests": sum(1 for r in mine if r["payload"]["oos"].get("n", 0) >= 30 and r["payload"]["oos"]["expectancy"] > 0),
            "sampled_tests": sum(1 for r in mine if r["payload"]["oos"].get("n", 0) >= 30),
            "best": best and {k: best[k] for k in ("asset", "name", "timeframe", "side", "n", "reliability", "period_start", "period_end", "data_source")}
            | {"oos": best["payload"]["oos"], "positive_folds": best["payload"].get("positive_folds"), "fold_count": best["payload"].get("fold_count"),
               "oos_start": best["payload"].get("oos_start")},
            "by_group": [{"group": r["asset"], "timeframe": r["timeframe"], "side": r["side"], **r["payload"]["oos"],
                          "reliability": r["reliability"]} for r in pooled],
            "by_timeframe": {k: {"mean_expectancy": float(np.mean(v)), "tests": len(v)} for k, v in by_tf.items()},
        })
    return {"run": run_info(), "strategies": lib, "datasets": DATASETS, "groups": GROUPS, "cost_note": st.COST_NOTE,
            "method": ("Walk-forward: data split into 5 time blocks; for each of blocks 2-5 the parameter variant with the best "
                       "expectancy over all earlier blocks (>= 10 trades) is chosen and only its trades in that block are counted "
                       "as out-of-sample. All headline numbers are out-of-sample, after costs. Signals use closed bars and fill at "
                       "the next open (no look-ahead). Assets are today's large, liquid names, so survivorship bias is possible "
                       "for single stocks. Samples under 30 trades are marked insufficient and never ranked. Showing the best of many "
                       "tests per strategy overstates its edge (multiple-testing bias); the forward test is the independent check."),
            "versions": versions()}


def versions(strategy: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(StrategyVersion).order_by(StrategyVersion.created_at.desc())
        if strategy:
            q = q.where(StrategyVersion.strategy == strategy)
        return [{"strategy": v.strategy, "version": v.version, "status": v.status, "params": v.params, "parent": v.parent,
                 "reason": v.reason, "evaluation": v.evaluation, "created_at": as_utc(v.created_at).isoformat()}  # type: ignore[union-attr]
                for v in s.scalars(q).all()]


def strategy_detail(key: str) -> dict[str, Any]:
    s = st.BY_KEY.get(key)
    if s is None:
        raise KeyError(key)
    ov = next(x for x in overview()["strategies"] if x["key"] == key)
    return {**ov, "results": results(strategy=key), "versions": versions(key),
            "signals": forward_signals(strategy=key, limit=50)}


# ====================================================================== live finder
ACTION = {"none": "NO TRADE", "forming": "WATCH", "waiting": "CONFIRMATION REQUIRED", "confirmed": "PAPER TRADE OPPORTUNITY",
          "invalidated": "INVALIDATED", "wait": "WAIT"}


def _evidence_index() -> dict[tuple[str, str, str, str], dict[str, Any]]:
    out: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for r in results():
        out[(r["strategy"], r["asset"], r["timeframe"], r["side"])] = r
    return out


def _evidence(ev: dict[tuple[str, str, str, str], dict[str, Any]], key: str, asset: str, tf: str, side: str, cls: str) -> dict[str, Any] | None:
    r = ev.get((key, asset, tf, side))
    if r and r["n"] >= 30:
        folds = r["payload"].get("folds") or []
        return {**r["payload"]["oos"], "reliability": r["reliability"], "positive_folds": r["payload"].get("positive_folds"),
                "fold_count": r["payload"].get("fold_count"), "basis": f"{asset} {tf} out-of-sample", "rank_score": r["rank_score"],
                "conditions": r["payload"].get("conditions"), "variant": folds[-1]["variant"] if folds else None}
    group = BY_ASSET.get(asset, {"group": "US equities" if cls == "equity" else "Major indices"})["group"]
    p = ev.get((key, group, tf, side))
    if p and p["n"] >= 30:
        return {**p["payload"]["oos"], "reliability": p["reliability"], "basis": f"pooled {group} {tf} out-of-sample", "rank_score": None}
    return None


def _evidence_quality(e: dict[str, Any] | None) -> tuple[str, float]:
    if not e:
        return "untested", 0.0
    pf, exp = e.get("profit_factor", 0), e.get("expectancy", 0)
    rel = {"adequate": 1.0, "limited": 0.6}.get(e.get("reliability", ""), 0.2)
    if exp <= 0 or pf < 1.0:
        return "negative", 0.0
    q = rel * min(1.0, (pf - 1.0) / 0.6)
    return ("positive" if pf >= 1.15 and e.get("reliability") != "insufficient" else "weak"), q


def evaluate_live(f: Feats, s: st.Strategy, side: str, p: dict[str, Any]) -> dict[str, Any]:
    rules = s.build(f, p)
    i = f.n - 1
    conds = [{"name": st.words(c.name, side), "kind": c.kind, "met": bool(c.arr[i]),
              "detail": st.words(c.text(i), side) if np.isfinite(f.c[i]) else ""} for c in rules.conds]
    setup = [c for c in conds if c["kind"] == "setup"]
    trig = [c for c in conds if c["kind"] == "trigger"]
    all_setup = all(c["met"] for c in setup)
    all_trig = all(c["met"] for c in trig)
    sig = st.entries(rules)
    recent_sig = int(np.flatnonzero(sig[-3:])[-1]) if sig[-3:].any() else None
    if all_setup and all_trig:
        status, bars_since = "confirmed", 0
    elif recent_sig is not None:
        status, bars_since = "confirmed", 2 - recent_sig
    elif all_setup and (len(setup) >= 2 or any(bool(c["met"]) for c in trig)):
        # single-filter strategies (e.g. "price above SMA50") only count as waiting once part of the trigger is present
        status, bars_since = "waiting", None
    elif len(setup) >= 2 and sum(bool(c["met"]) for c in setup) >= len(setup) / 2:
        status, bars_since = "forming", None
    else:
        status, bars_since = "none", None
    return {"status": status, "conditions": conds, "bars_since_signal": bars_since, "exit_now": bool(rules.exit[i]) if rules.exit is not None else False}


_scan_running = False


def _eval_market(asset: str, cls: str, tf: str, src: str, df: pd.DataFrame, bench: pd.Series | None,
                 ev: dict[tuple[str, str, str, str], dict[str, Any]], env: dict[str, Any] | None, vx: pd.Series | None) -> list[dict[str, Any]]:
    """CPU-bound part of the live scan (run in a worker thread so the API stays responsive)."""
    out: list[dict[str, Any]] = []
    feats = {"long": Feats(df, tf, cls, bench), "short": Feats(mirror(df), tf, cls, bench)}
    for strat in st.LIBRARY:
        if tf not in strat.timeframes or (strat.intraday_only and not feats["long"].intraday) or (strat.needs_bench and bench is None):
            continue
        for side in strat.sides:
            e = _evidence(ev, strat.key, asset, tf, side, cls)
            p = strat.variants[0]
            if e and e.get("variant"):
                p = e["variant"]
            live = evaluate_live(feats[side], strat, side, p)
            out.append(_card(asset, cls, tf, src, df, feats["long"], strat, side, live, e, env, vx))
    return out


async def scan_live(assets_extra: list[str] | None = None) -> dict[str, Any]:
    """Evaluate every strategy on current data for the research assets (+ watchlist stocks on daily bars)."""
    global _scan_running
    if _scan_running:
        return {"status": "already running"}
    _scan_running = True
    try:
        return await _scan_live(assets_extra)
    finally:
        _scan_running = False


async def _scan_live(assets_extra: list[str] | None) -> dict[str, Any]:
    seed_versions()
    ev = await asyncio.to_thread(_evidence_index)
    vx = await _vix_daily()
    env = None
    try:
        env = (await vix.overview()).get("buy_environment")
    except Exception:  # noqa: BLE001
        env = None
    jobs: list[tuple[str, str, str]] = [(d["asset"], tf, d["cls"]) for d in DATASETS for tf in d["tfs"]]
    with session_scope() as s:
        wl = [w.symbol for w in s.scalars(select(Watchlist).where(Watchlist.kind == "equity")).all()]
    for sym in (assets_extra or wl)[:40]:
        if sym not in BY_ASSET:
            jobs.append((sym, "1d", "equity"))
    found: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    frames: dict[tuple[str, str], pd.DataFrame] = {}
    for asset, tf, cls in jobs:
        try:
            df, src = await load(asset, tf, research=False)
            df = df.tail(600)
            if len(df) < 220:
                continue
            frames[(asset, tf)] = df
            bsym = _bench_symbol(asset)
            bench = None
            if bsym:
                try:
                    bench = (await load(bsym, tf, research=False))[0]["close"]
                except Exception:  # noqa: BLE001
                    bench = None
            found.extend(await asyncio.to_thread(_eval_market, asset, cls, tf, src, df, bench, ev, env, vx))
        except Exception as e:  # noqa: BLE001
            errors[f"{asset} {tf}"] = str(e)[:160]
    states = await asyncio.to_thread(_persist, found)
    await asyncio.to_thread(_resolve_signals, frames)
    health.success("tactics:live", kind="job")
    return {"evaluated": len(found), "active": sum(1 for x in states if x["status"] != "none"), "errors": errors}


def _tags_now(f: Feats, vx: pd.Series | None) -> dict[str, str]:
    t = st.tags_at(f, f.n - 1, vx)
    return t


def _card(asset: str, cls: str, tf: str, src: str, df: pd.DataFrame, f: Feats, s: st.Strategy, side: str, live: dict[str, Any],
          e: dict[str, Any] | None, env: dict[str, Any] | None, vx: pd.Series | None) -> dict[str, Any]:
    i = f.n - 1
    px, atr = float(f.c[i]), float(f.atr[i])
    sign = 1 if side == "long" else -1
    stop = px - sign * s.stop_atr * atr
    target = px + sign * s.target_atr * atr if s.target_atr else None
    tags = _tags_now(f, vx)
    unsuitable: list[str] = []
    suitable: list[str] = []
    conds_hist = (e or {}).get("conditions") or {}
    for k, v in tags.items():
        for row in conds_hist.get(k, []):
            if row["value"] == v and row["n"] >= 15:
                (unsuitable if row["expectancy"] < 0 else suitable).append(f"{v} (historical expectancy {row['expectancy']:+.2%}, n={row['n']})")
    evq, evs = _evidence_quality(e)
    met = sum(c["met"] for c in live["conditions"]) / max(1, len(live["conditions"]))
    rv = float(f.rvol[i]) if np.isfinite(f.rvol[i]) else None
    align = (tags.get("direction") == ("bullish" if side == "long" else "bearish"))
    env_pen = 0.0
    if env and cls != "crypto" and side == "long" and env.get("assessment") in ("elevated_risk", "unfavorable"):
        env_pen = 10.0 if env.get("assessment") == "elevated_risk" else 20.0
    quality = round(max(0.0, min(100.0, 40 * evs + 25 * met + (10 if rv and rv >= 1.2 else 10 * (rv or 0) / 1.2 * 0.5)
                                 + (15 if align else 5) + (10 if not unsuitable else 0) - env_pen)), 0)
    status = live["status"]
    action = ACTION[status]
    caution = []
    if status == "confirmed" and (evq in ("negative", "untested") or unsuitable or quality < 50):
        action = ACTION["wait"]
        caution.append("Signal present but the evidence or the current conditions are not supportive - waiting is the tested choice.")
    if evq == "negative":
        caution.append("This strategy lost money out-of-sample on this market after costs.")
    if evq == "untested":
        caution.append("No adequately sampled out-of-sample test exists for this market/timeframe.")
    missing = [c for c in live["conditions"] if not c["met"]]
    present = [c for c in live["conditions"] if c["met"]]
    dir_word = "Bullish" if side == "long" else "Bearish"
    steps = [
        f"Current market trend: {tags.get('direction', 'unknown')} / {tags.get('trend', 'unknown')}.",
        f"Strategy: {s.name} ({dir_word.lower()} setup) on {asset}, {tf} bars.",
        f"Current status: {action}.",
    ]
    if missing:
        steps.append("Still missing: " + "; ".join(f"{c['name']} (now: {c['detail']})" for c in missing) + ".")
    else:
        steps.append("All tested conditions are present on the last closed bar.")
    steps.append(f"Invalidation: a move through {stop:.2f} ({s.stop_atr} ATR from {px:.2f})"
                 + (" or any setup condition turning false before the trigger." if status in ("waiting", "forming") else "."))
    steps.append(f"Exit: {s.exit_text}" + (f" Target near {target:.2f}." if target else ""))
    steps.append("If the conditions are not met, do nothing. No order is placed by the app.")
    return {
        "key": f"{s.key}|{asset}|{tf}|{side}", "strategy": s.key, "strategy_name": s.name, "category": s.category, "version": s.version,
        "asset": asset, "asset_name": BY_ASSET.get(asset, {}).get("name", asset), "asset_class": cls, "timeframe": tf, "side": side,
        "bias": dir_word.lower(), "price": px, "as_of": f.idx[i].isoformat(), "data_source": src,
        "session": tags.get("session") or ("24h market" if cls == "crypto" else "daily bar"),
        "status": status, "action": action, "quality": quality, "conditions": live["conditions"], "present": [c["name"] for c in present],
        "missing": [c["name"] for c in missing], "bars_since_signal": live["bars_since_signal"],
        "rsi14": float(f.rsi14[i]) if np.isfinite(f.rsi14[i]) else None, "rvol": rv,
        "volume_confirmation": (rv is not None and rv >= 1.2), "atr": atr,
        "levels": {"reference": px, "invalidation": stop, "target": target,
                   "risk_reward": (s.target_atr / s.stop_atr) if s.target_atr else None},
        "market_condition": tags, "suitable": suitable, "unsuitable": unsuitable,
        "vix_environment": (env or {}).get("assessment_text") if cls != "crypto" else None,
        "evidence": e and {k: e.get(k) for k in ("n", "win_rate", "profit_factor", "expectancy", "expectancy_r", "max_drawdown", "reliability",
                                                    "basis", "positive_folds", "fold_count")},
        "evidence_quality": evq, "steps": steps, "caution": caution,
        "what": s.what, "exit_rule": s.exit_text,
    }


def _persist(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = utcnow()
    cards = [st.jsonable(c) for c in cards]
    out = []
    with session_scope() as s:
        existing = {x.key: x for x in s.scalars(select(TacticState)).all()}
        for c in cards:
            prev = existing.get(c["key"])
            status = c["status"]
            if status == "none" and (prev is None or prev.status == "none"):
                continue  # nothing to show or track
            if prev and prev.status in ("waiting", "confirmed") and status in ("none", "forming"):
                # a setup that was waiting/confirmed and is no longer valid is shown as invalidated (for 24h)
                px = c["price"]
                inv = (prev.payload or {}).get("levels", {}).get("invalidation")
                broke = inv is not None and ((c["side"] == "long" and px < inv) or (c["side"] == "short" and px > inv))
                if prev.status == "waiting" or broke:
                    status = "invalidated"
                    c = {**c, "status": status, "action": ACTION["invalidated"],
                         "caution": c["caution"] + [("Price moved through the invalidation level." if broke else
                                                     "A required setup condition stopped being true before the trigger.")]}
            elif prev and prev.status == "invalidated" and status in ("none", "forming") and now - as_utc(prev.since) < timedelta(hours=24):  # type: ignore[operator]
                status = "invalidated"
                c = {**c, "status": status, "action": ACTION["invalidated"]}
            if prev:
                if prev.status != status:
                    prev.since = now
                prev.status, prev.updated_at, prev.payload = status, now, c
            else:
                s.add(TacticState(key=c["key"], strategy=c["strategy"], asset=c["asset"], timeframe=c["timeframe"], side=c["side"],
                                  status=status, since=now, updated_at=now, payload=c))
            if status == "confirmed" and c["bars_since_signal"] == 0:
                t = datetime.fromisoformat(c["as_of"])
                if not s.scalars(select(TacticSignal).where(TacticSignal.key == c["key"], TacticSignal.signal_t == t)).first():
                    s.add(TacticSignal(key=c["key"], strategy=c["strategy"], version=c["version"], asset=c["asset"],
                                       asset_class=c["asset_class"], timeframe=c["timeframe"], side=c["side"], signal_t=t,
                                       reference_price=c["price"], atr=c["atr"],
                                       context={"conditions": c["conditions"], "market_condition": c["market_condition"],
                                                "quality": c["quality"], "evidence_quality": c["evidence_quality"], "action": c["action"],
                                                "rsi14": c["rsi14"], "rvol": c["rvol"]}))
            out.append(c)
    return out


def _resolve_signals(frames: dict[tuple[str, str], pd.DataFrame]) -> None:
    """Follow confirmed setups forward with the tested exits (entry = next open after the signal bar)."""
    with session_scope() as s:
        for sig in s.scalars(select(TacticSignal).where(TacticSignal.status == "open")).all():
            df = frames.get((sig.asset, sig.timeframe))
            strat = st.BY_KEY.get(sig.strategy)
            if df is None or strat is None:
                continue
            t = as_utc(sig.signal_t)
            pos = df.index.searchsorted(pd.Timestamp(t), side="right")  # first bar after the signal bar
            if pos >= len(df):
                continue
            f = Feats(df if sig.side == "long" else mirror(df), sig.timeframe, sig.asset_class)
            arr = np.zeros(f.n, bool)
            arr[pos - 1] = True
            rules = strat.build(f, strat.variants[0])
            one = st.Rules([st.Cond("signal", arr, "trigger", lambda i: "")], exit=rules.exit)
            trades = st.simulate(f, one, strat, sig.side, st.COSTS.get(sig.asset_class, 0.0005), warmup=0)
            if trades:
                tr = trades[0]
                sig.status = "win" if tr.net > 0 else "loss" if tr.net < 0 else "flat"
                sig.resolved_at = utcnow()
                sig.outcome = {"entry": abs(tr.entry), "exit": abs(tr.exit), "net": tr.net, "r": tr.r, "bars": tr.bars,
                               "reason": tr.reason, "exit_t": df.index[tr.exit_i].isoformat()}
            elif as_utc(sig.created_at) < utcnow() - timedelta(days=120):  # type: ignore[operator]
                sig.status = "expired"


def opportunities(include_none: bool = False) -> dict[str, Any]:
    with session_scope() as s:
        rows = s.scalars(select(TacticState)).all()
        cards = [r.payload | {"status": r.status, "since": as_utc(r.since).isoformat(), "updated_at": as_utc(r.updated_at).isoformat()}  # type: ignore[union-attr]
                 for r in rows if include_none or r.status != "none"]
        total = len(rows)
    order = {"confirmed": 0, "waiting": 1, "forming": 2, "invalidated": 3, "none": 4}
    cards.sort(key=lambda c: (order.get(c["status"], 9), -float(c.get("quality") or 0)))
    return {"items": cards, "evaluated": total, "counts": {k: sum(1 for c in cards if c["status"] == k) for k in order},
            "note": "Setups are evaluated on closed bars of delayed data. 'Paper trade opportunity' means every tested "
                    "condition is present now; nothing is ordered automatically."}


def forward_signals(strategy: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(TacticSignal).order_by(TacticSignal.signal_t.desc()).limit(limit)
        if strategy:
            q = q.where(TacticSignal.strategy == strategy)
        return [{"key": x.key, "strategy": x.strategy, "version": x.version, "asset": x.asset, "timeframe": x.timeframe, "side": x.side,
                 "signal_t": as_utc(x.signal_t).isoformat(), "reference_price": x.reference_price, "status": x.status,  # type: ignore[union-attr]
                 "outcome": x.outcome, "context": x.context} for x in s.scalars(q).all()]

