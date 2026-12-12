"""Market scanner, AI stock opportunities and automatic watchlist discovery.

Universe: every company SEC lists with a ticker on NYSE / Nasdaq / Cboe (company_tickers_exchange.json) - a
provider list, not a hand-picked one. Shares outstanding come from the SEC XBRL frames API (one call for all filers),
sector from the company's SIC code (SEC submissions). Price/volume/technicals come from daily bars that the scanner
fetches in throttled rolling batches, so coverage grows over time and is always reported honestly.

Opportunities are rules-based analyses of scanned stocks. Discovery may ADD a stock to the watchlist and notify the
user; it never buys anything. The trading agent does not treat watchlist membership as a reason to buy.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select

from app.config import get_settings
from app.db import session_scope
from app.models import (
    Notification,
    Opportunity,
    ScanSnapshot,
    UniverseSymbol,
    UserSetting,
    Watchlist,
    WatchlistInfo,
)
from app.providers.base import validate_bars
from app.providers.fundamentals import _headers as sec_headers
from app.providers.http import fetch
from app.providers.stocks import normalize_symbol, stock_candles
from app.reliability import as_utc, health, utcnow
from app.services import market, signals

SEC_EXCHANGE_TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_FRAMES = "https://data.sec.gov/api/xbrl/frames/dei/EntityCommonStockSharesOutstanding/shares/{period}.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
LISTED = {"NYSE", "Nasdaq", "CBOE"}
WATCHLIST_LIMIT = 60
DISCOVERY_SCORE = 0.75
DISCOVERY_OPP_SCORE = 62.0  # opportunity score (0-100) needed for automatic watchlist discovery
OPPORTUNITY_SCORE = 0.66


# ------------------------------------------------------------------ sector from SIC
SIC_RANGES: list[tuple[int, int, str]] = [
    (100, 999, "Materials"), (1000, 1299, "Materials"), (1300, 1399, "Energy"), (1400, 1499, "Materials"),
    (1500, 1799, "Industrials"), (2000, 2199, "Consumer Staples"), (2200, 2399, "Consumer Discretionary"),
    (2400, 2499, "Materials"), (2500, 2599, "Consumer Discretionary"), (2600, 2699, "Materials"),
    (2700, 2799, "Communication Services"), (2800, 2829, "Materials"), (2830, 2836, "Health Care"),
    (2840, 2844, "Consumer Staples"), (2845, 2899, "Materials"), (2900, 2999, "Energy"), (3000, 3399, "Materials"),
    (3400, 3569, "Industrials"), (3570, 3579, "Information Technology"), (3580, 3599, "Industrials"),
    (3600, 3699, "Information Technology"), (3700, 3719, "Consumer Discretionary"), (3720, 3799, "Industrials"),
    (3800, 3840, "Information Technology"), (3841, 3851, "Health Care"), (3852, 3899, "Information Technology"),
    (3900, 3999, "Consumer Discretionary"), (4000, 4799, "Industrials"), (4800, 4899, "Communication Services"),
    (4900, 4999, "Utilities"), (5000, 5199, "Industrials"), (5200, 5399, "Consumer Discretionary"),
    (5400, 5499, "Consumer Staples"), (5500, 5911, "Consumer Discretionary"), (5912, 5912, "Consumer Staples"),
    (5913, 5999, "Consumer Discretionary"), (6000, 6499, "Financials"), (6500, 6599, "Real Estate"),
    (6700, 6797, "Financials"), (6798, 6798, "Real Estate"), (6799, 6799, "Financials"),
    (7000, 7299, "Consumer Discretionary"), (7300, 7369, "Industrials"), (7370, 7379, "Information Technology"),
    (7380, 7399, "Industrials"), (7800, 7999, "Communication Services"), (8000, 8099, "Health Care"),
    (8100, 8999, "Industrials"), (9995, 9995, "Shell Companies"),
]


def sector_for_sic(sic: int | None) -> str | None:
    if sic is None:
        return None
    for lo, hi, name in SIC_RANGES:
        if lo <= sic <= hi:
            return name
    return "Other"


# ------------------------------------------------------------------ universe
async def refresh_universe() -> dict[str, Any]:
    d = await fetch("sec", SEC_EXCHANGE_TICKERS, headers=sec_headers(), cache_ttl=12 * 3600)
    fields = d["fields"]
    idx = {f: i for i, f in enumerate(fields)}
    rows = [r for r in d["data"] if r[idx["exchange"]] in LISTED and r[idx["ticker"]]]
    added = 0
    with session_scope() as s:
        have = {u.symbol: u for u in s.scalars(select(UniverseSymbol)).all()}
        for r in rows:
            sym = str(r[idx["ticker"]]).upper().replace(".", "-")[:16]
            if sym in have:
                u = have[sym]
                u.name, u.exchange, u.cik = str(r[idx["name"]])[:256], str(r[idx["exchange"]]), int(r[idx["cik"]])
            else:
                s.add(UniverseSymbol(symbol=sym, name=str(r[idx["name"]])[:256], exchange=str(r[idx["exchange"]]),
                                     cik=int(r[idx["cik"]])))
                have[sym] = None  # type: ignore[assignment]
                added += 1
    shares = await refresh_shares()
    with session_scope() as s:
        row = s.get(UserSetting, "universe.refreshed_at")
        if row is None:
            s.add(UserSetting(key="universe.refreshed_at", value=utcnow().isoformat()))
        else:
            row.value = utcnow().isoformat()
    health.success("feed:universe", kind="feed", symbols=len(rows))
    return {"symbols": len(rows), "added": added, "shares": shares}


async def refresh_universe_if_due(max_age_days: float = 6.0) -> dict[str, Any]:
    from datetime import datetime

    with session_scope() as s:
        row = s.get(UserSetting, "universe.refreshed_at")
        last = datetime.fromisoformat(row.value) if row and row.value else None
    if last and utcnow() - last < timedelta(days=max_age_days):
        return {"skipped": f"universe refreshed {last.isoformat()}"}
    return await refresh_universe()


def _recent_quarters(n: int = 3) -> list[str]:
    today = utcnow().date()
    q = (today.month - 1) // 3 + 1
    y = today.year
    out = []
    for _ in range(n + 1):
        q -= 1
        if q == 0:
            q, y = 4, y - 1
        out.append(f"CY{y}Q{q}I")
    return out


async def refresh_shares() -> dict[str, Any]:
    """Shares outstanding for all filers from the SEC frames API (latest reported quarter wins)."""
    by_cik: dict[int, tuple[float, str]] = {}
    used = []
    for period in reversed(_recent_quarters()):  # oldest first, so newer overwrite
        try:
            d = await fetch("sec", SEC_FRAMES.format(period=period), headers=sec_headers(), cache_ttl=24 * 3600)
        except Exception as e:  # noqa: BLE001 - a missing (future) frame returns 404
            health.failure("feed:sec_frames", e, kind="feed", period=period)
            continue
        used.append(period)
        for row in d.get("data", []):
            if row.get("val"):
                by_cik[int(row["cik"])] = (float(row["val"]), str(row.get("end", "")))
    n = 0
    with session_scope() as s:
        for u in s.scalars(select(UniverseSymbol).where(UniverseSymbol.cik.is_not(None))):
            hit = by_cik.get(int(u.cik))  # type: ignore[arg-type]
            if hit:
                u.shares_outstanding, u.shares_as_of = hit
                n += 1
    return {"periods": used, "matched": n}


async def enrich_sector(symbol: str) -> None:
    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        cik = u.cik if u else None
        if u is None or u.sic is not None or cik is None:
            return
    d = await fetch("sec", SEC_SUBMISSIONS.format(cik=cik), headers=sec_headers(), cache_ttl=7 * 24 * 3600)
    sic = int(d["sic"]) if str(d.get("sic") or "").isdigit() else None
    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        if u is not None:
            u.sic, u.sic_description, u.sector = sic, (d.get("sicDescription") or "")[:128], sector_for_sic(sic)
            u.updated_at = utcnow()


def search_universe(q: str, limit: int = 20) -> list[dict[str, Any]]:
    q = q.strip()
    if not q:
        return []
    with session_scope() as s:
        ql = q.upper()
        rows = s.scalars(select(UniverseSymbol).where(or_(UniverseSymbol.symbol.like(f"{ql}%"),
                                                          func.upper(UniverseSymbol.name).like(f"%{ql}%")))
                         .limit(200)).all()
        rows = sorted(rows, key=lambda u: (u.symbol != ql, not u.symbol.startswith(ql), -(u.shares_outstanding or 0)))
        return [{"symbol": u.symbol, "name": u.name, "exchange": u.exchange, "sector": u.sector} for u in rows[:limit]]


# ------------------------------------------------------------------ scanning
async def scan_symbol(symbol: str) -> dict[str, Any]:
    """Fetch ~2y of daily bars, store completed bars, compute metrics + score, save the snapshot."""
    raw, src = await stock_candles(symbol, "1d", "2y")
    done = market.completed(raw, "1d", market.EQUITY_DAY_SESSION_SECONDS)
    bars, _ = validate_bars(done, "1d")
    if bars:
        market.upsert_candles(symbol, "1d", bars, src)
    df = market.load_candles(symbol, "1d", limit=600)
    if len(df) < 30:
        raise ValueError(f"only {len(df)} daily bars available")
    m = signals.metrics(df)
    from app.services.agent import news_tone

    tone, _ = news_tone(symbol)
    sc = signals.score(m, tone) if len(df) >= 60 else None
    with session_scope() as s:
        snap = s.get(ScanSnapshot, symbol)
        if snap is None:
            snap = ScanSnapshot(symbol=symbol, as_of=df.index[-1].to_pydatetime(), price=m["price"])
            s.add(snap)
        snap.as_of, snap.price, snap.scanned_at, snap.error = df.index[-1].to_pydatetime(), m["price"], utcnow(), None
        snap.metrics = {**m, "score_detail": sc}
        snap.score = sc["score"] if sc else None
    return {"symbol": symbol, "metrics": m, "score": sc}


def _mark_error(symbol: str, err: str) -> None:
    with session_scope() as s:
        snap = s.get(ScanSnapshot, symbol)
        if snap is None:
            s.add(ScanSnapshot(symbol=symbol, as_of=utcnow(), price=0.0, error=err[:256], scanned_at=utcnow()))
        else:
            snap.error, snap.scanned_at = err[:256], utcnow()


def next_batch(n: int) -> list[str]:
    """Watchlist first (if not scanned today), then never-scanned symbols by size, then the oldest scans."""
    cutoff = utcnow() - timedelta(hours=20)
    with session_scope() as s:
        scanned = {r.symbol: as_utc(r.scanned_at) for r in s.scalars(select(ScanSnapshot)).all()}
        wl = [w.symbol for w in s.scalars(select(Watchlist)).all()
              if not w.symbol.startswith("^") and "=" not in w.symbol]
        uni = s.execute(select(UniverseSymbol.symbol, UniverseSymbol.shares_outstanding)).all()
    out = [x for x in wl if scanned.get(x) is None or scanned[x] < cutoff]  # type: ignore[operator]
    never = sorted((u for u in uni if u.symbol not in scanned), key=lambda u: -(u.shares_outstanding or 0))
    out += [u.symbol for u in never if u.symbol not in out]
    old = sorted((sym for sym, t in scanned.items() if t < cutoff and sym not in out), key=lambda x: scanned[x])  # type: ignore[arg-type,return-value,operator]
    out += old
    return out[:n]


async def scan_batch(n: int | None = None) -> dict[str, Any]:
    with session_scope() as s:
        if not s.scalar(select(UniverseSymbol.symbol).limit(1)):
            await refresh_universe()
    batch = next_batch(n or get_settings().scanner_batch_size)
    ok, failed = 0, {}
    for sym in batch:
        try:
            await scan_symbol(sym)
            ok += 1
        except Exception as e:  # noqa: BLE001 - recorded on the snapshot and in the job result
            failed[sym] = f"{type(e).__name__}: {e}"[:160]
            _mark_error(sym, failed[sym])
        try:
            await enrich_sector(sym)
        except Exception as e:  # noqa: BLE001
            health.failure("feed:sec_submissions", e, kind="feed", symbol=sym)
    if batch and ok == 0:
        raise RuntimeError(f"scanner: every symbol failed, e.g. {list(failed.items())[:2]}")
    opp = await refresh_opportunities()
    return {"scanned": ok, "failed": failed, "opportunities": opp}


def coverage() -> dict[str, Any]:
    with session_scope() as s:
        total = s.scalar(select(func.count()).select_from(UniverseSymbol)) or 0
        scanned = s.scalar(select(func.count()).select_from(ScanSnapshot).where(ScanSnapshot.error.is_(None))) or 0
        errors = s.scalar(select(func.count()).select_from(ScanSnapshot).where(ScanSnapshot.error.is_not(None))) or 0
        fresh = s.scalar(select(func.count()).select_from(ScanSnapshot).where(
            ScanSnapshot.error.is_(None), ScanSnapshot.scanned_at >= utcnow() - timedelta(days=2))) or 0
        last = s.scalar(select(func.max(ScanSnapshot.scanned_at)))
    return {"universe": total, "scanned": scanned, "scanned_last_48h": fresh, "errors": errors,
            "last_scan": as_utc(last).isoformat() if last else None,  # type: ignore[union-attr]
            "source": "SEC company_tickers_exchange (NYSE/Nasdaq/Cboe listings) + Yahoo daily bars (delayed)",
            "note": "The scanner works through the universe in throttled batches; unscanned symbols have no metrics yet."}


SORTABLE = {"score", "market_cap", "ret_1d", "ret_5d", "ret_20d", "ret_60d", "rvol", "vol_20d_ann", "avg_dollar_volume_20",
            "rsi14", "price", "dist_from_high_52w", "avg_volume_20"}


def query(*, q: str = "", sector: str | None = None, min_cap: float | None = None, max_cap: float | None = None,
          min_avg_volume: float | None = None, min_vol: float | None = None, max_vol: float | None = None,
          min_ret_20d: float | None = None, max_ret_20d: float | None = None, trend: str | None = None,
          rsi_min: float | None = None, rsi_max: float | None = None, above_sma50: bool | None = None,
          above_sma200: bool | None = None, min_rvol: float | None = None, min_price: float | None = None,
          sort: str = "score", desc: bool = True, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    if sort not in SORTABLE:
        raise ValueError(f"sort must be one of {sorted(SORTABLE)}")
    with session_scope() as s:
        rows = s.execute(select(ScanSnapshot, UniverseSymbol).join(UniverseSymbol, UniverseSymbol.symbol == ScanSnapshot.symbol,
                                                                   isouter=True).where(ScanSnapshot.error.is_(None))).all()
        items = []
        for snap, u in rows:
            m = snap.metrics or {}
            cap = (u.shares_outstanding * snap.price) if (u and u.shares_outstanding) else None
            items.append({"symbol": snap.symbol, "name": u.name if u else None, "exchange": u.exchange if u else None,
                          "sector": u.sector if u else None, "industry": u.sic_description if u else None,
                          "price": snap.price, "market_cap": cap, "score": snap.score,
                          "as_of": as_utc(snap.as_of).isoformat(), "scanned_at": as_utc(snap.scanned_at).isoformat(),  # type: ignore[union-attr]
                          **{k: m.get(k) for k in ("ret_1d", "ret_5d", "ret_20d", "ret_60d", "rvol", "vol_20d_ann",
                                                   "avg_volume_20", "avg_dollar_volume_20", "rsi14", "trend", "sma50",
                                                   "sma200", "dist_from_high_52w", "atr_pct")}})
    ql = q.strip().upper()

    def ok(i: dict[str, Any]) -> bool:  # noqa: C901, PLR0911
        if ql and not (i["symbol"].startswith(ql) or ql in (i["name"] or "").upper()):
            return False
        if sector and i["sector"] != sector:
            return False
        if min_cap is not None and (i["market_cap"] is None or i["market_cap"] < min_cap):
            return False
        if max_cap is not None and (i["market_cap"] is None or i["market_cap"] > max_cap):
            return False
        if min_avg_volume is not None and (i["avg_volume_20"] or 0) < min_avg_volume:
            return False
        if min_vol is not None and (i["vol_20d_ann"] is None or i["vol_20d_ann"] < min_vol):
            return False
        if max_vol is not None and (i["vol_20d_ann"] is None or i["vol_20d_ann"] > max_vol):
            return False
        if min_ret_20d is not None and (i["ret_20d"] is None or i["ret_20d"] < min_ret_20d):
            return False
        if max_ret_20d is not None and (i["ret_20d"] is None or i["ret_20d"] > max_ret_20d):
            return False
        if trend and i["trend"] != trend:
            return False
        if rsi_min is not None and (i["rsi14"] is None or i["rsi14"] < rsi_min):
            return False
        if rsi_max is not None and (i["rsi14"] is None or i["rsi14"] > rsi_max):
            return False
        if above_sma50 is not None and (i["sma50"] is None or (i["price"] > i["sma50"]) != above_sma50):
            return False
        if above_sma200 is not None and (i["sma200"] is None or (i["price"] > i["sma200"]) != above_sma200):
            return False
        if min_rvol is not None and (i["rvol"] is None or i["rvol"] < min_rvol):
            return False
        return not (min_price is not None and i["price"] < min_price)

    hits = [i for i in items if ok(i)]
    hits.sort(key=lambda i: (i[sort] is None, -(i[sort] or 0) if desc else (i[sort] or 0)))
    sectors = sorted({i["sector"] for i in items if i["sector"]})
    return {"total": len(hits), "items": hits[offset:offset + limit], "sectors": sectors, "coverage": coverage()}


# ------------------------------------------------------------------ opportunities (10-point analysis)
def build_analysis(symbol: str, m: dict[str, Any], sc: dict[str, Any], news: list[dict[str, Any]], tone: float | None,
                   fundamentals: dict[str, Any] | None, info: dict[str, Any] | None) -> dict[str, Any]:
    price, atr = m["price"], m.get("atr14") or 0.0
    sup, res = m.get("support") or [], m.get("resistance") or []
    stop = min(price - 2 * atr, (sup[0] - 0.25 * atr) if sup else price - 2 * atr)
    risk = price - stop
    t1 = res[0] if res and res[0] > price + 0.5 * atr else price + 2 * risk
    t2 = price + 3 * risk
    entry_lo = max(sup[0], price - 0.75 * atr) if sup else price - 0.75 * atr
    top = sorted([f for f in sc["factors"] if f.get("sub_score") is not None], key=lambda f: f.get("contribution", 0),
                 reverse=True)
    weak = [f for f in sc["factors"] if f.get("sub_score") is not None and f["sub_score"] < 0.5]
    fm = (fundamentals or {}).get("metrics") or {}

    def fv(k: str) -> Any:
        v = fm.get(k)
        return v.get("value") if isinstance(v, dict) else None

    fund_facts = []
    if fundamentals and fundamentals.get("available"):
        for label, key, pct in (("Revenue growth YoY", "revenue_growth_yoy", True), ("Net margin TTM", "net_margin_ttm", True),
                                ("Gross margin TTM", "gross_margin_ttm", True), ("P/E TTM", "pe_ttm", False),
                                ("Free cash flow TTM", "free_cash_flow_ttm", False)):
            v = fv(key)
            if v is not None:
                fund_facts.append(f"{label}: {v:.1%}" if pct else f"{label}: {v:,.2f}")
    catalysts = [n for n in news if n.get("story_type") != "opinion"][:4]
    return {
        "symbol": symbol, "generated_at": utcnow().isoformat(), "score": sc["score"], "price": price, "as_of": m["as_of"],
        "points": [
            {"n": 1, "title": "Why it is interesting", "kind": "interpretation",
             "items": [f["explanation"] for f in top[:3]]},
            {"n": 2, "title": "Technical analysis", "kind": "fact",
             "items": [f"Trend: {m.get('trend')}", f"RSI(14): {m['rsi14']:.0f}" if m.get("rsi14") else "RSI n/a",
                       f"Support: {', '.join(f'{x:.2f}' for x in sup) or 'none identified'}",
                       f"Resistance: {', '.join(f'{x:.2f}' for x in res) or 'none above price (near highs)'}",
                       f"20-day return {m['ret_20d']:+.1%}" if m.get("ret_20d") is not None else "20-day return n/a",
                       f"Volatility (20d, annualized) {m['vol_20d_ann']:.0%}" if m.get("vol_20d_ann") else "Volatility n/a"]},
            {"n": 3, "title": "Fundamental analysis", "kind": "fact",
             "items": fund_facts or ["SEC fundamentals unavailable for this symbol (ETF, foreign filer or not yet loaded)."]},
            {"n": 4, "title": "News analysis", "kind": "fact" if news else "unavailable",
             "items": ([f"{n['headline']} - {n['source']}" for n in news[:4]] +
                       ([f"Average headline tone {tone:+.2f} (lexicon tone, not a price signal)"] if tone is not None else []))
             or ["No recent headlines mentioning this company in the ingested feeds."]},
            {"n": 5, "title": "What would invalidate the idea", "kind": "estimate",
             "items": [f"Daily close below {stop:.2f} (stop level)",
                       f"Close below the 50-day average ({m['sma50']:.2f})" if m.get("sma50") else "Trend reversal",
                       *(f"Weak factor: {f['explanation']}" for f in weak[:2])]},
            {"n": 6, "title": "Potential entry zone", "kind": "estimate",
             "items": [f"{entry_lo:.2f} - {price:.2f} (nearest support / 0.75 ATR below last close)"]},
            {"n": 7, "title": "Exit scenarios", "kind": "estimate",
             "items": [f"Target 1: {t1:.2f}" + (" (nearest resistance)" if res and t1 == res[0] else " (2R)"),
                       f"Target 2: {t2:.2f} (3R)", f"Stop: {stop:.2f}"]},
            {"n": 8, "title": "Stop-loss", "kind": "estimate",
             "items": [f"{stop:.2f} ({(stop / price - 1):+.1%}): below 2 ATR ({atr:.2f}) and the nearest support"]},
            {"n": 9, "title": "Risk / reward", "kind": "estimate",
             "items": [f"To target 1: {(t1 - price) / risk:.1f}R" if risk > 0 else "n/a",
                       f"To target 2: {(t2 - price) / risk:.1f}R" if risk > 0 else "n/a"]},
            {"n": 10, "title": "Expected time horizon", "kind": "estimate",
             "items": ["Swing horizon of roughly 2-8 weeks: the analysis uses daily bars and multi-week momentum."]},
        ],
        "levels": {"entry_low": entry_lo, "entry_high": price, "stop": stop, "target_1": t1, "target_2": t2,
                   "risk_reward_t1": (t1 - price) / risk if risk > 0 else None},
        "catalysts": catalysts,
        "risks": [f["explanation"] for f in weak] + ["Data is delayed and daily; intraday moves are not considered.",
                                                     "Scores are heuristics, not probabilities of profit."],
        "company": info or {},
        "legend": {"fact": "observed data", "estimate": "computed level from rules", "interpretation": "rules-based reading"},
        "disclaimer": "Research analysis for a simulated environment, not investment advice.",
    }


async def analyze_symbol(symbol: str, with_fundamentals: bool = True) -> dict[str, Any]:
    from app.providers.fundamentals import fundamentals as sec_fundamentals
    from app.services.agent import news_tone

    symbol = normalize_symbol(symbol)
    res = await scan_symbol(symbol)
    try:
        await enrich_sector(symbol)
    except Exception as e:  # noqa: BLE001 - sector is optional; record and continue
        health.failure("feed:sec_submissions", e, kind="feed", symbol=symbol)
    if res["score"] is None:
        raise ValueError(f"{symbol}: not enough history to analyze")
    tone, news = news_tone(symbol, hours=24 * 7)
    fund = None
    if with_fundamentals:
        try:
            fund = await sec_fundamentals(symbol, res["metrics"]["price"])
        except Exception as e:  # noqa: BLE001
            fund = {"available": False, "reason": str(e)[:200]}
    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        info = {"name": u.name, "exchange": u.exchange, "sector": u.sector, "industry": u.sic_description,
                "market_cap": (u.shares_outstanding or 0) * res["metrics"]["price"] or None} if u else {}
    return build_analysis(symbol, res["metrics"], res["score"], news, tone, fund, info)


async def refresh_opportunities(max_new: int = 4, max_reassess: int = 3) -> dict[str, Any]:
    from app.services import opportunity as opp_mod

    since = utcnow() - timedelta(days=3)
    with session_scope() as s:
        snaps = s.scalars(select(ScanSnapshot).where(ScanSnapshot.score >= OPPORTUNITY_SCORE, ScanSnapshot.scanned_at >= since,
                                                     ScanSnapshot.error.is_(None)).order_by(ScanSnapshot.score.desc()).limit(25)).all()
        top = [(x.symbol, x.score) for x in snaps]
        active = {o.symbol: o.id for o in s.scalars(select(Opportunity).where(Opportunity.status == "active"))}
        # invalidate opportunities whose score fell clearly
        for o in s.scalars(select(Opportunity).where(Opportunity.status == "active")):
            snap = s.get(ScanSnapshot, o.symbol)
            if snap is None or snap.score is None or snap.score < OPPORTUNITY_SCORE - 0.08:
                o.status, o.updated_at = "invalidated", utcnow()
            elif utcnow() - as_utc(o.created_at) > timedelta(days=21):  # type: ignore[operator]
                o.status = "expired"
        due = [o.symbol for o in s.scalars(select(Opportunity).where(Opportunity.status == "active")
                                           .order_by(Opportunity.updated_at)).all()
               if utcnow() - as_utc(o.updated_at) > timedelta(hours=20)][:max_reassess]  # type: ignore[operator]
    created = discovered = reassessed = 0
    for sym, sc in top:
        if sym in active or created >= max_new:
            continue
        try:
            full = await opp_mod.assess(sym)
        except Exception as e:  # noqa: BLE001
            health.failure("opportunities", e, kind="analysis", symbol=sym)
            continue
        a = {**full["ten_point"], "opportunity": opp_mod.compact(full), "first_price": full["price"],
             "first_class": full["evaluation"]["class"]}
        with session_scope() as s:
            s.add(Opportunity(symbol=sym, score=sc, analysis=a))
        created += 1
        ev = full["evaluation"]
        if ev["class"] in ("strong", "moderate") and ev["score"] >= DISCOVERY_OPP_SCORE:
            discovered += int(discover(sym, a))
    for sym in due:
        try:
            reassessed += int(await reassess(sym))
        except Exception as e:  # noqa: BLE001
            health.failure("opportunities", e, kind="analysis", symbol=sym)
    upd = update_watchlist_status()
    return {"created": created, "discovered": discovered, "reassessed": reassessed, "candidates": len(top),
            "watchlist_updates": upd}


async def reassess(symbol: str) -> bool:
    """Recompute an active opportunity; notify when its recommendation class changes. Never trades."""
    from app.services import opportunity as opp_mod

    full = await opp_mod.assess(symbol, refresh=True)
    new_cls, new_txt = full["evaluation"]["class"], full["evaluation"]["class_text"]
    changed = False
    with session_scope() as s:
        o = s.scalars(select(Opportunity).where(Opportunity.symbol == symbol, Opportunity.status == "active")).first()
        if o is None:
            return False
        old = ((o.analysis or {}).get("opportunity") or {}).get("evaluation", {}).get("class")
        first_price = (o.analysis or {}).get("price")
        o.analysis = {**full["ten_point"], "opportunity": opp_mod.compact(full), "first_price": first_price,
                      "first_class": ((o.analysis or {}).get("first_class") or old)}
        o.updated_at = utcnow()
        if old and old != new_cls:
            changed = True
            s.add(Notification(kind="opportunity", title=f"{symbol}: recommendation changed to {new_txt}",
                               body=f"Previously {opp_mod.CLASSES.get(old, old)}. {full['evaluation']['class_reason']} "
                                    "(No order was placed.)", link=f"/opportunities?symbol={symbol}"))
        info = s.get(WatchlistInfo, symbol)
        if info is not None and info.source == "ai_discovery":
            info.analysis = o.analysis
            if changed:
                info.status_note = f"Recommendation now: {new_txt} (score {full['evaluation']['score']:.0f})."
                info.updated_at = utcnow()
    return True


def discover(symbol: str, analysis: dict[str, Any]) -> bool:
    """Add a strong opportunity to the watchlist (never buys). Returns True when added."""
    with session_scope() as s:
        if s.get(Watchlist, symbol) is not None:
            return False
        if (s.scalar(select(func.count()).select_from(Watchlist)) or 0) >= WATCHLIST_LIMIT:
            return False
        opp = analysis.get("opportunity") or {}
        why = next((q["answer"] for q in opp.get("why_now", []) if q["n"] == 1), None)
        reason = "; ".join(why or analysis["points"][0]["items"])
        if opp.get("evaluation"):
            reason = f"{opp['evaluation']['class_text']} (score {opp['evaluation']['score']:.0f}/100). " + reason
        s.add(Watchlist(symbol=symbol, kind="equity"))
        s.add(WatchlistInfo(symbol=symbol, source="ai_discovery", reason=reason, analysis=analysis,
                            added_price=analysis["price"], last_score=analysis["score"], status="watching"))
        s.add(Notification(kind="watchlist", title=f"{symbol} added to watchlist by AI discovery",
                           body=f"{reason} (No order was placed.)",
                           link=f"/opportunities?symbol={symbol}"))
    return True


def update_watchlist_status() -> int:
    n = 0
    with session_scope() as s:
        for w in s.scalars(select(WatchlistInfo)).all():
            snap = s.get(ScanSnapshot, w.symbol)
            if snap is None or snap.score is None:
                continue
            stop = ((w.analysis or {}).get("levels") or {}).get("stop")
            prev = w.status
            if stop and snap.price < stop:
                w.status, w.status_note = "invalidated", f"Price {snap.price:.2f} closed below the analysis stop {stop:.2f}."
            elif w.last_score is not None and snap.score >= w.last_score + 0.05:
                w.status, w.status_note = "strengthening", f"Score rose to {snap.score:.2f} from {w.last_score:.2f}."
            elif w.last_score is not None and snap.score is not None and snap.score <= w.last_score - 0.05:
                w.status, w.status_note = "weakening", f"Score fell to {snap.score:.2f} from {w.last_score:.2f}."
            if w.status != prev:
                w.updated_at = utcnow()
                n += 1
                s.add(Notification(kind="watchlist", title=f"{w.symbol}: {w.status}", body=w.status_note,
                                   link="/watchlist"))
    return n


def opportunities(status: str = "active", limit: int = 50) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(Opportunity).where(Opportunity.status == status).order_by(Opportunity.score.desc())
                         .limit(limit)).all()
        out = []
        for o in rows:
            snap = s.get(ScanSnapshot, o.symbol)
            u = s.get(UniverseSymbol, o.symbol)
            m = (snap.metrics if snap else {}) or {}
            out.append({"id": o.id, "symbol": o.symbol, "status": o.status, "score": o.score,
                        "created_at": as_utc(o.created_at).isoformat(), "analysis": o.analysis,  # type: ignore[union-attr]
                        "name": u.name if u else None, "sector": u.sector if u else None,
                        "industry": u.sic_description if u else None,
                        "price": snap.price if snap else None, "ret_1d": m.get("ret_1d"), "volume": m.get("volume"),
                        "avg_volume_20": m.get("avg_volume_20"), "trend": m.get("trend"), "rsi14": m.get("rsi14"),
                        "vol_20d_ann": m.get("vol_20d_ann"), "support": m.get("support"), "resistance": m.get("resistance"),
                        "market_cap": (u.shares_outstanding * snap.price) if (u and u.shares_outstanding and snap) else None,
                        "current_score": snap.score if snap else None,
                        "opp_score": ((o.analysis or {}).get("opportunity") or {}).get("evaluation", {}).get("score"),
                        "opp_class": ((o.analysis or {}).get("opportunity") or {}).get("evaluation", {}).get("class"),
                        "opp_class_text": ((o.analysis or {}).get("opportunity") or {}).get("evaluation", {}).get("class_text"),
                        "valuation_label": (((o.analysis or {}).get("opportunity") or {}).get("valuation") or {}).get("label_text"),
                        "first_price": (o.analysis or {}).get("first_price") or (o.analysis or {}).get("price"),
                        "updated_at": as_utc(o.updated_at).isoformat()})  # type: ignore[union-attr]
        out.sort(key=lambda r: -(r["opp_score"] if r["opp_score"] is not None else r["score"] * 100))
        return out


def watchlist_details() -> list[dict[str, Any]]:
    with session_scope() as s:
        out = []
        for w in s.scalars(select(Watchlist).order_by(Watchlist.added_at)).all():
            info = s.get(WatchlistInfo, w.symbol)
            snap = s.get(ScanSnapshot, w.symbol)
            out.append({"symbol": w.symbol, "kind": w.kind, "added_at": as_utc(w.added_at).isoformat(),  # type: ignore[union-attr]
                        "source": info.source if info else "manual", "reason": info.reason if info else "",
                        "status": info.status if info else "watching", "status_note": info.status_note if info else "",
                        "added_price": info.added_price if info else None,
                        "analysis": info.analysis if info else None,
                        "score": snap.score if snap else None, "price": snap.price if snap else None})
        return out
