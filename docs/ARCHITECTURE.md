# Architecture

```
 Browser (Next.js dashboard)  ── HTTPS/JSON ──>  FastAPI  /api/*
                                                   │
             ┌─────────────────────────────────────┼──────────────────────────────┐
             │ providers/ (read-only, public)      │ services/                    │ ml/
             │  crypto: Coinbase → Kraken fallback │  market (fallback, cache,    │  crypto_features (no look-ahead)
             │  OKX perp (funding, OI, basis)      │   freshness labels)          │  models: XGB, LGBM, RF, logistic,
             │  stocks: Yahoo chart (delayed),     │  indicators, regime          │   vol-regime, momentum, statistical
             │   Finnhub (optional key)            │  quant (turnover score, fee) │  core: walk-forward, Platt, ECE,
             │  SEC EDGAR XBRL, FRED CSV           │  montecarlo, backtest        │   ensemble weights, PSI drift
             │  BLS/BEA ICS, Fed, ECB calendars    │  paper (simulated only)      │  registry: versions, promotion,
             │  Kalshi public markets              │  research (event study, corr)│   rollback
             │  RSS/Atom news feeds                │  calendar                    │  stock_engine (3-class)
             └──────────────┬──────────────────────┴──────────────┬───────────────┘
                            │ http.py: retry + backoff + jitter,  │
                            │ circuit breaker, throttle, TTL cache │
                            ▼                                      ▼
                  reliability.HealthRegistry ──> error_events table, /api/system
                            │
                   scheduler (DB-leased jobs) ── PostgreSQL / SQLite (candles, news, events,
                                                 predictions, model versions, paper accounts)
```

## Data-quality contract
Every quote and series carries `source`, `as_of`, `retrieved_at` and a `quality` of
`live | delayed | historical | cached | simulated | unavailable`. When every provider fails, the API returns the
last good value labeled `cached`/`stale`, or a 503. It never returns an invented number. The UI shows the label
next to the number and flags anything older than its freshness budget as `STALE`.

## Prediction lifecycle (crypto hourly research contract)
1. 5-minute bars are synced incrementally. Only completed bars are stored. Gaps are counted, never filled.
2. `build_frame` creates one row per 5-minute decision point, using only information available at that time.
3. `train` runs a purged expanding walk-forward (5 folds, 1-window embargo) and fits seven models. Tree models are
   Platt-calibrated on the last 20% of each training fold. Ensemble weights are fitted on nested out-of-sample
   predictions (simplex, shrunk toward equal).
4. The version is registered. The first version of a family is activated automatically. Later versions are
   candidates and are promoted only by an explicit call, gated by the shared-holdout rules in `registry.PROMOTION_RULES`.
5. `predict` serves the active version. If the newest bar belongs to an already-settled window, the response is
   flagged `window_closed` and not logged. Fresh predictions are logged once.
6. `resolve_predictions` attaches realized outcomes from stored bars. `model_health` compares live Brier with
   validation Brier and checks PSI feature drift.

## Safety boundaries
- There is no order-placement code path anywhere. Paper trading only mutates rows in this app's database.
- Kalshi, exchanges and brokers are accessed only through public read-only market-data endpoints.
- Secrets are read from environment variables on the server only.
