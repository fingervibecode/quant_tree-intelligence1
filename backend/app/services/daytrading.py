"""DAY TRADING engine: liquid instruments only, several independent confirmations, explicit invalidation.

Data: Yahoo chart endpoint 1m / 5m / 60m bars (delayed ~15 min, includes pre-market) and stored daily bars.
What is NOT available from free data and is therefore never shown as if it were: live bid/ask quotes, Level-2 order
book depth and individual large orders. Costs use an ASSUMED typical spread per dollar-volume tier (labelled as an
assumption) and a documented square-root market-impact model for slippage.

Indicators are grouped into independent families (trend, momentum, volume, location, market); each family can
add at most one confirmation, so correlated indicators are not counted twice. No single indicator triggers a setup.
Every opportunity is labelled DAY TRADING; incomplete setups are WATCH - WAITING FOR CONFIRMATION."""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import ScanSnapshot
from app.providers.stocks import yahoo
from app.reliability import health, utcnow
from app.services import chart_analysis, confidence, events, intel_store, market, market_hours, market_regime
from app.services import decision_engine as de
from app.services import indicators as ind

NY = ZoneInfo("America/New_York")
CORE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD"]
SECTOR_ETF = {v: k for k, v in market_regime.SECTORS.items()}
SECTOR_ETF.update({"Information Technology": "XLK", "Communication": "XLC"})
FEE_BPS = 2.0
ORDER_USD = 10_000.0


def _n(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


async def _bars(symbol: str, interval: str, rng: str, prepost: bool = False) -> pd.DataFrame:
    r = await yahoo._chart(symbol, interval, rng, prepost=prepost)
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    df = pd.DataFrame({k: q.get(k, [None] * len(ts)) for k in ("open", "high", "low", "close", "volume")},
                      index=pd.DatetimeIndex([datetime.fromtimestamp(t, UTC) for t in ts]).tz_convert(NY))
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    return df[~df.index.duplicated(keep="last")]


def regular(df: pd.DataFrame) -> pd.DataFrame:
    t = df.index.hour * 60 + df.index.minute
    return df[(t >= 570) & (t < 960)]


def corwin_schultz(daily: pd.DataFrame, n: int = 20) -> float | None:  # kept for research; biased upward in volatile markets
    d = daily.tail(n + 1)
    if len(d) < 5:
        return None
    h, lo = d["high"].to_numpy(float), d["low"].to_numpy(float)
    k = 3 - 2 * math.sqrt(2)
    vals = []
    for i in range(len(d) - 1):
        if min(lo[i], lo[i + 1]) <= 0:
            continue
        beta = math.log(h[i] / lo[i]) ** 2 + math.log(h[i + 1] / lo[i + 1]) ** 2
        gamma = math.log(max(h[i], h[i + 1]) / min(lo[i], lo[i + 1])) ** 2
        alpha = (math.sqrt(2 * beta) - math.sqrt(beta)) / k - math.sqrt(gamma / k)
        s = 2 * (math.exp(alpha) - 1) / (1 + math.exp(alpha))
        vals.append(max(0.0, s))
    return float(np.mean(vals)) if vals else None


SPREAD_TIERS = [(1e9, 2.0), (300e6, 4.0), (100e6, 8.0), (20e6, 20.0), (0.0, 50.0)]  # ADV$ floor -> assumed spread (bps)


def liquidity(daily: pd.DataFrame, price: float) -> dict[str, Any]:
    dv = _n((daily["close"] * daily["volume"]).tail(20).mean())
    adv = _n(daily["volume"].tail(20).mean())
    spread_bps = next(bps for floor, bps in SPREAD_TIERS if (dv or 0) >= floor)
    if price < 10:
        spread_bps = max(spread_bps, 10.0)  # one-cent tick is a larger share of a low price
    sigma = _n(np.log(daily["close"]).diff().tail(20).std())
    impact = 0.1 * sigma * math.sqrt(ORDER_USD / dv) if sigma and dv else None
    slip_bps = spread_bps / 2 + (impact or 0) * 1e4
    if dv is None:
        status = "unknown"
    elif dv >= 500e6 and price >= 10:
        status = "excellent"
    elif dv >= 100e6 and price >= 10:
        status = "good"
    elif dv >= 20e6 and price >= 5:
        status = "moderate"
    else:
        status = "poor"
    labels = {"excellent": "Excellent liquidity", "good": "Good liquidity", "moderate": "Moderate liquidity",
              "poor": "Poor liquidity - avoid day trading", "unknown": "Liquidity unknown"}
    return {"status": status, "label": labels[status], "avg_dollar_volume_20d": dv, "avg_volume_20d": adv,
            "spread_assumed_bps": spread_bps, "spread_measured": None,
            "slippage_estimate_bps": slip_bps, "round_trip_cost_bps": 2 * (slip_bps + FEE_BPS),
            "order_size_assumed": ORDER_USD,
            "spread_note": "Live bid/ask quotes are not available from the configured free data, so the spread is NOT "
                           "measured. Costs use an assumed typical spread for this dollar-volume tier (a conservative "
                           "assumption, not a quote).",
            "order_book": {"available": False, "text": "Order-book depth and bid/ask imbalance need Level-2 market data, "
                                                      "which the configured free sources do not provide. Visible "
                                                      "order-book size would not prove genuine intent anyway (orders "
                                                      "can be cancelled)."},
            "large_orders": {"available": False, "text": "Individual large orders are not visible in this data."},
            "method": "Status from 20-day average dollar volume and price. Slippage: half the assumed spread + 0.1 x "
                      f"daily volatility x sqrt(${ORDER_USD:,.0f} / average daily dollar volume) (square-root impact model)."}


def _trend(df: pd.DataFrame) -> str:
    if len(df) < 25:
        return "unknown"
    e = ind.ema(df["close"], 20)
    slope = e.iloc[-1] - e.iloc[-4]
    c = df["close"].iloc[-1]
    if c > e.iloc[-1] and slope > 0:
        return "up"
    if c < e.iloc[-1] and slope < 0:
        return "down"
    return "flat"


def _resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    return df.resample(rule, origin="start_day", offset="9h30min").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()


def multi_timeframe(m1: pd.DataFrame, m5: pd.DataFrame, h1: pd.DataFrame, daily: pd.DataFrame) -> dict[str, Any]:
    r5 = regular(m5)
    frames = {"1m": regular(m1), "5m": r5, "15m": _resample(r5, "15min"), "30m": _resample(r5, "30min"),
              "1h": regular(h1), "4h": _resample(regular(h1), "4h"), "1d": daily}
    tr = {k: _trend(v) for k, v in frames.items()}
    up = sum(1 for v in tr.values() if v == "up")
    dn = sum(1 for v in tr.values() if v == "down")
    conflict = (tr["5m"] == "up" and tr["1d"] == "down") or (tr["5m"] == "down" and tr["1d"] == "up")
    agree = "bullish" if up >= 5 else "bearish" if dn >= 5 else "mixed"
    text = (f"{up} of 7 timeframes trend up, {dn} down."
            + (" CONFLICT: the 5-minute chart and the daily chart point in opposite directions - confidence reduced."
               if conflict else ""))
    return {"trends": tr, "agreement": agree, "conflict": conflict, "text": text, "up": up, "down": dn}


def session_levels(m5: pd.DataFrame) -> dict[str, Any]:
    days = sorted({d for d in m5.index.date})
    today = days[-1]
    t = m5[m5.index.date == today]
    reg = regular(t)
    pre = t[(t.index.hour * 60 + t.index.minute >= 240) & (t.index.hour * 60 + t.index.minute < 570)]
    prev = regular(m5[m5.index.date == days[-2]]) if len(days) > 1 else pd.DataFrame()
    out: dict[str, Any] = {"session_date": str(today), "bars_today": len(reg)}
    if len(reg):
        tp = (reg["high"] + reg["low"] + reg["close"]) / 3
        vw = (tp * reg["volume"]).cumsum() / reg["volume"].cumsum().replace(0, np.nan)
        out["vwap"] = _n(vw.iloc[-1])
        out["vwap_series"] = vw
        orb = reg.head(6)
        out["orb_high"], out["orb_low"] = _n(orb["high"].max()), _n(orb["low"].min())
        out["orb_complete"] = len(reg) >= 6
        out["session_high"], out["session_low"] = _n(reg["high"].max()), _n(reg["low"].min())
    if len(pre):
        out["premarket_high"], out["premarket_low"] = _n(pre["high"].max()), _n(pre["low"].min())
    if len(prev):
        out["pdh"], out["pdl"], out["pdc"] = _n(prev["high"].max()), _n(prev["low"].min()), _n(prev["close"].iloc[-1])
    return out


def time_of_day_rvol(m5: pd.DataFrame) -> float | None:
    reg = regular(m5)
    if reg.empty:
        return None
    days = sorted({d for d in reg.index.date})
    today = days[-1]
    cur = reg[reg.index.date == today]
    if cur.empty:
        return None
    cutoff = cur.index[-1].hour * 60 + cur.index[-1].minute
    hist = []
    for d in days[-21:-1]:
        x = reg[reg.index.date == d]
        x = x[(x.index.hour * 60 + x.index.minute) <= cutoff]
        if len(x):
            hist.append(float(x["volume"].sum()))
    if not hist or np.mean(hist) <= 0:
        return None
    return float(cur["volume"].sum() / np.mean(hist))


def indicators_panel(r5: pd.DataFrame) -> dict[str, Any]:
    c, v = r5["close"], r5["volume"]
    rsi7, rsi14, rsi21 = ind.rsi(c, 7), ind.rsi(c, 14), ind.rsi(c, 21)
    macd = ind.macd(c)
    bb = ind.bollinger(c)
    atr5 = ind.atr(r5)
    r = rsi14.dropna()
    stoch = ((r - r.rolling(14).min()) / (r.rolling(14).max() - r.rolling(14).min())).iloc[-1] if len(r) > 20 else np.nan
    tp = (r5["high"] + r5["low"] + c) / 3
    mf = tp * v
    pos = mf.where(tp > tp.shift(), 0.0).rolling(14).sum()
    neg = mf.where(tp < tp.shift(), 0.0).rolling(14).sum()
    mfi = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    obv = (np.sign(c.diff().fillna(0)) * v).cumsum()
    hi, lo = float(r5["high"].tail(78).max()), float(r5["low"].tail(78).min())
    return {"rsi7": _n(rsi7.iloc[-1]), "rsi14": _n(rsi14.iloc[-1]), "rsi21": _n(rsi21.iloc[-1]),
            "rsi14_min_6": _n(rsi14.tail(6).min()), "rsi14_prev": _n(rsi14.iloc[-2]) if len(rsi14) > 1 else None,
            "ema9": _n(ind.ema(c, 9).iloc[-1]), "ema20": _n(ind.ema(c, 20).iloc[-1]), "ema50": _n(ind.ema(c, 50).iloc[-1]),
            "macd_hist": _n(macd["hist"].iloc[-1]), "atr_5m": _n(atr5.iloc[-1]),
            "bb_upper": _n(bb["upper"].iloc[-1]), "bb_lower": _n(bb["lower"].iloc[-1]),
            "adx_5m": _n(de.adx(r5).iloc[-1]), "stoch_rsi": _n(stoch), "mfi": _n(mfi.iloc[-1]),
            "obv_slope_12": _n(obv.iloc[-1] - obv.iloc[-13]) if len(obv) > 13 else None,
            "fib_window": {"high": hi, "low": lo, "38.2%": hi - 0.382 * (hi - lo), "50%": hi - 0.5 * (hi - lo),
                           "61.8%": hi - 0.618 * (hi - lo), "basis": "last ~78 five-minute bars (about one session)"}}


def evaluate_setup(sym: str, m1: pd.DataFrame, m5: pd.DataFrame, h1: pd.DataFrame, daily: pd.DataFrame,
                   ctx: dict[str, Any]) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    r5 = regular(m5)
    price = float(m5["close"].iloc[-1])
    lv = session_levels(m5)
    vw = lv.pop("vwap_series", None)
    liq = liquidity(daily, price)
    mtf = multi_timeframe(m1, m5, h1, daily)
    ip = indicators_panel(r5)
    rvol_tod = time_of_day_rvol(m5)
    rvol_daily = _n(daily["volume"].iloc[-1] / daily["volume"].iloc[-21:-1].mean()) if len(daily) > 21 else None
    atr5 = ip["atr_5m"] or 0.0
    recent = r5.tail(8)
    checks: list[dict[str, Any]] = []

    def chk(key: str, label: str, family: str, ok: bool | None, value: str, required: bool = True) -> None:
        checks.append({"key": key, "label": label, "family": family, "passed": ok, "value": value, "required": required})

    htf_ok = mtf["trends"]["1h"] == "up" and mtf["trends"]["1d"] in ("up", "flat")
    chk("htf_trend", "Higher-timeframe trend is bullish", "trend", htf_ok,
        f"1h {mtf['trends']['1h']}, daily {mtf['trends']['1d']}")
    supports = [x for x in (lv.get("vwap"), ip["ema20"], lv.get("orb_high"), lv.get("pdh")) if x]
    near_sup = bool(supports) and any(recent["low"].min() <= s_ + 0.3 * atr5 and price >= s_ - 0.3 * atr5 for s_ in supports)
    chk("pullback_to_support", "Pullback toward support held", "location", near_sup if supports else None,
        "recent low tested VWAP / 20-EMA / opening-range high / previous-day high" if near_sup else "no recent test of support")
    rsi_ok = ip["rsi14_min_6"] is not None and 38 <= ip["rsi14_min_6"] <= 52 and (ip["rsi14"] or 0) > (ip["rsi14_min_6"] or 0) + 3
    chk("rsi_recovery", "RSI dipped to 40-50 and is recovering", "momentum", rsi_ok,
        f"RSI(14, 5m) low {ip['rsi14_min_6'] or 0:.0f} -> now {ip['rsi14'] or 0:.0f}")
    dn = recent[recent["close"] < recent["open"]]["volume"].mean()
    up_ = recent.tail(3)[recent.tail(3)["close"] > recent.tail(3)["open"]]["volume"].mean()
    vol_ok = bool(not np.isnan(dn) and not np.isnan(up_) and up_ > dn)
    chk("volume_pattern", "Volume lower on the pullback, higher on the recovery", "volume", vol_ok if not np.isnan(dn) else None,
        f"down-bar volume {dn:,.0f} vs up-bar volume {up_:,.0f}" if not (np.isnan(dn) or np.isnan(up_)) else "not enough bars")
    vwap_ok = bool(lv.get("vwap") and price > lv["vwap"] and vw is not None and len(vw) > 6 and (r5["close"].tail(6) < vw.tail(6)).any())
    above_vwap = bool(lv.get("vwap") and price > lv["vwap"])
    chk("vwap_reclaim", "Price reclaimed VWAP", "location", vwap_ok or above_vwap if lv.get("vwap") else None,
        f"price {price:.2f} vs VWAP {lv.get('vwap') or 0:.2f}" + (" (reclaimed after trading below)" if vwap_ok else ""))
    chk("liquidity", "Liquid with a narrow spread", "liquidity", liq["status"] in ("excellent", "good"), liq["label"])
    chk("relative_volume", "Healthy relative volume", "volume", rvol_tod is not None and rvol_tod >= 1.0,
        f"time-of-day RVOL {rvol_tod:.2f}x" if rvol_tod is not None else "unavailable", required=False)
    chk("market_supportive", "Broader market supportive", "market", ctx.get("market_ok"), ctx.get("market_text", ""))
    resist = sorted(x for x in (lv.get("pdh"), lv.get("premarket_high"), lv.get("session_high"),
                                *(daily_res for daily_res in ctx.get("daily_res", {}).get(sym, [])))
                    if x and x > price + 0.05 * atr5)
    stop = min(recent["low"].min(), (lv.get("vwap") or price) - 0.5 * atr5) if atr5 else None
    risk = price - stop if stop and stop < price else None
    t1 = resist[0] if resist else (price + 2 * risk if risk else None)
    t2 = price + 2 * risk if risk else None
    room = (t1 - price) / risk if risk and t1 else None
    chk("room_to_resistance", "Enough room before the next resistance", "location", room is not None and room >= 1.5,
        f"{room:.1f}R to the next resistance {t1:.2f}" if room is not None and t1 else "no clear risk/target")
    ev = ctx.get("earnings", {}).get(sym)
    ev_ok = not (ev and ev.get("days_until") is not None and 0 <= ev["days_until"] <= 1)
    chk("no_major_event", "No earnings or major event imminent", "event", ev_ok,
        f"earnings {ev['date']} ({ev['status']})" if ev else "no earnings date in the next days")
    fam_ok: dict[str, bool] = {}
    for c in checks:
        if c["passed"]:
            fam_ok[c["family"]] = True
    independent = len(fam_ok)
    req = [c for c in checks if c["required"]]
    passed_req = [c for c in req if c["passed"]]
    unknown = [c for c in req if c["passed"] is None]
    costs_bps = liq["round_trip_cost_bps"]
    rr = (t2 - price) / risk if risk and t2 else None
    quality = round(100 * len(passed_req) / len(req)) if req else 0
    if mtf["conflict"]:
        quality = max(0, quality - 15)
    if liq["status"] == "poor":
        status, label = "avoid", "NO TRADE - POOR LIQUIDITY"
    elif ctx.get("session_state") != "regular":
        status, label = "closed", "MARKET CLOSED - SETUP SHOWN FOR THE LAST SESSION"
    elif len(passed_req) == len(req) and rr is not None and rr >= 2 and not mtf["conflict"]:
        status, label = "confirmed", "CONFIRMED SETUP"
    elif len(passed_req) >= (0.85 if (ctx.get("regime") or {}).get("key") in ("bear", "high_vol") else 0.7) * len(req) \
            and not unknown:
        status, label = "potential", "POTENTIAL OPPORTUNITY"
    elif len(passed_req) >= 0.4 * len(req):
        status, label = "watch", "WATCH - WAITING FOR CONFIRMATION"
    else:
        status, label = "no_trade", "NO TRADE"
    try:
        ca = chart_analysis.analyze(r5.tail(300), "5m") if len(r5) > 60 else {}
        pats = [{"name": p.get("name"), "bias": p.get("bias"), "status": p.get("status"), "bars_ago": p.get("bars_ago"),
                 "explanation": p.get("explanation")} for p in (ca.get("patterns") or []) if (p.get("bars_ago") or 99) <= 24][:8]
        struct = (ca.get("structure") or {}).get("trend")
    except Exception as e:  # noqa: BLE001
        health.failure("daytrading:chart", e, kind="job", symbol=sym)
        pats, struct = [], None
    orb_state = None
    if lv.get("orb_complete") and lv.get("orb_high"):
        orb_state = ("above opening range (breakout)" if price > lv["orb_high"] else
                     "below opening range (breakdown)" if price < (lv.get("orb_low") or 0) else "inside opening range")
    missing = [c["label"] for c in req if not c["passed"]]
    prob = confidence.from_tactics("trend_pullback", sym, "15m") if sym in ctx.get("tactics_assets", set()) else \
        {"available": False, "text": confidence.INSUFFICIENT, "reason": "No tested intraday history for this instrument."}
    return {
        "symbol": sym, "horizon": "day_trading", "label_horizon": "DAY TRADING", "price": price,
        "status": status, "status_label": label, "setup_quality": quality, "independent_confirmations": independent,
        "checks": checks, "missing": missing, "multi_timeframe": mtf, "levels": {k: v for k, v in lv.items()},
        "indicators": ip, "rvol_time_of_day": rvol_tod, "rvol_daily": rvol_daily, "liquidity": liq,
        "plan": {"entry": f"Above {max(price, recent['high'].tail(2).max()):.2f} (high of the last bars) once all checks pass",
                 "confirmation": "A 5-minute close above the trigger with volume above the pullback's volume, price "
                                 "holding above VWAP.",
                 "invalidation": f"A 5-minute close below {stop:.2f}" if stop else "n/a",
                 "stop": stop, "target_1": t1, "target_2": t2, "risk_reward": rr, "room_to_resistance_r": room,
                 "estimated_costs_bps": costs_bps,
                 "cost_in_r": (costs_bps / 1e4 * price) / risk if risk else None},
        "patterns": pats, "structure_5m": struct, "opening_range": orb_state,
        "statistical_probability": prob,
        "data": "Yahoo chart bars (delayed about 15 minutes); daily bars stored locally.",
    }


def universe(extra: int = 6) -> list[str]:
    syms = list(CORE)
    with session_scope() as s:
        rows = s.scalars(select(ScanSnapshot).where(ScanSnapshot.error.is_(None))).all()
        liquid = []
        for r in rows:
            m = r.metrics or {}
            if (m.get("avg_dollar_volume_20") or 0) >= 300e6 and (m.get("price") or 0) >= 10 and r.symbol not in syms:
                liquid.append((r.symbol, m.get("rvol") or 0))
    syms += [s for s, _ in sorted(liquid, key=lambda x: -x[1])[:extra]]
    return syms


async def _context(symbols: list[str]) -> dict[str, Any]:
    st = market_hours.status(market_hours.PRIMARY_US)
    regime = await market_regime.detect()
    out: dict[str, Any] = {"session_state": st["state"], "regime": regime.get("regime"), "earnings": {}, "daily_res": {}}
    texts = []
    ok = True
    for idx in ("SPY", "QQQ"):
        try:
            m5 = await _bars(idx, "5m", "5d")
            lv = session_levels(m5)
            px = float(m5["close"].iloc[-1])
            above = bool(lv.get("vwap") and px > lv["vwap"])
            chg = (px / lv["pdc"] - 1) if lv.get("pdc") else None
            out[idx] = {"price": px, "vwap": lv.get("vwap"), "above_vwap": above, "change": chg, "trend_5m": _trend(regular(m5))}
            texts.append(f"{idx} {'above' if above else 'below'} VWAP ({chg:+.2%} today)" if chg is not None else idx)
            ok = ok and above
        except Exception as e:  # noqa: BLE001
            health.failure("daytrading:context", e, kind="feed", symbol=idx)
            ok = False
    rk = (regime.get("regime") or {}).get("key")
    if rk in ("bear",):
        ok = False
        texts.append("bear-market regime")
    out["market_ok"] = ok
    out["market_text"] = "; ".join(texts) + (f"; regime: {(regime.get('regime') or {}).get('label')}" if regime else "")
    today = datetime.now(NY).date().isoformat()
    out["macro_today"] = [e for e in events.macro_events(1) if (e.get("date") or "")[:10] == today]
    for sym in symbols:
        if sym in ("SPY", "QQQ"):
            continue
        try:
            out["earnings"][sym] = await events.next_earnings(sym)
        except Exception:  # noqa: BLE001
            out["earnings"][sym] = None
        d = market.load_candles(sym, "1d")
        if len(d) > 60:
            from app.services import signals

            out["daily_res"][sym] = signals.swing_levels(d)["resistance"]
    from app.services import tactics

    out["tactics_assets"] = {d["asset"] for d in tactics.DATASETS if "15m" in d["tfs"]}
    out["suitability_intraday"] = regime.get("strategy_suitability_intraday")
    return out


async def scan(force: bool = False) -> dict[str, Any]:
    if not force:
        hit = intel_store.latest("daytrading", max_age_s=1200)
        if hit:
            return hit
    syms = universe()
    ctx = await _context(syms)
    items, errors = [], []
    for sym in syms:
        try:
            m5 = await _bars(sym, "5m", "1mo", prepost=True)
            m1 = await _bars(sym, "1m", "1d")
            h1 = await _bars(sym, "60m", "3mo")
            daily = market.load_candles(sym, "1d")
            if len(daily) < 30:
                await market.sync_equity_candles(sym, "1d")
                daily = market.load_candles(sym, "1d")
            if m5.empty or len(daily) < 30:
                errors.append(f"{sym}: insufficient data")
                continue
            items.append(await asyncio.to_thread(evaluate_setup, sym, m1, m5, h1, daily, ctx))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{sym}: {e}"[:160])
            health.failure("daytrading", e, kind="feed", symbol=sym)
    rank = {"confirmed": 5, "potential": 4, "watch": 3, "closed": 2, "no_trade": 1, "avoid": 0}
    items.sort(key=lambda x: (rank[x["status"]], x["setup_quality"]), reverse=True)
    st = market_hours.status(market_hours.PRIMARY_US)
    secs_left = None
    if st["state"] == "regular" and st.get("next_close"):
        secs_left = (datetime.fromisoformat(st["next_close"]) - datetime.now(UTC)).total_seconds()
    conf = [x for x in items if x["status"] == "confirmed"]
    out = {
        "generated_at": utcnow().isoformat(), "session": {"state": st["state"], "seconds_to_close": secs_left,
                                                          "next_open": st.get("next_open"), "reason": st.get("reason")},
        "market": {k: ctx.get(k) for k in ("SPY", "QQQ", "market_ok", "market_text", "regime", "macro_today",
                                           "suitability_intraday")},
        "opportunities": items, "errors": errors,
        "message": None if conf else ("NO TRADE - CURRENT MARKET CONDITIONS DO NOT PROVIDE A SUFFICIENTLY STRONG "
                                      "OPPORTUNITY." if ctx.get("session_state") == "regular" else
                                      "Market closed: setups below are based on the last session and are not live."),
        "evidence_note": ("Historical evidence: in the tactics research, intraday (15m / 1h) long strategies were "
                          "mostly unprofitable after costs. Day trading is the hardest horizon; QTI therefore "
                          "requires every check to pass and shows WAIT far more often than not."),
        "universe_rule": "Core liquid ETFs/large caps plus scanner stocks with >= $300M average daily dollar volume "
                         "and price >= $10. Illiquid small caps are never proposed for day trading.",
    }
    intel_store.save("daytrading", out)
    return intel_store.latest("daytrading") or out
