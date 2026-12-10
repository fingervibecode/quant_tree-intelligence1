# QUANT TREE INTELLIGENCE

An open-source **quantitative market research and paper-trading dashboard**: crypto and equity market data with
explicit data-quality labels, gradient-boosting probability models with walk-forward validation, a capital-turnover
research engine, Monte Carlo risk simulation, global news intelligence, an economic calendar and simulated
paper trading.

> **Research and education only.** This application never places real orders, never connects wallets or
> brokerage accounts and never asks for private keys. Every balance and P&L figure is **simulated**. Probability
> estimates are model outputs, not forecasts or advice.

## Features

| Area | What it does |
|---|---|
| **AI Trading Agent** (paper) | An autonomous rules-based agent that decides BUY / SELL / HOLD on US stocks every 5 minutes, only during the regular NYSE session (holiday and early-close calendar built in). It sizes positions from ATR risk, keeps a 20% cash reserve, caps position, sector and total exposure, scales down in high VIX and stops buying in extreme VIX. Every decision is logged with its factors, levels and reason. Orders go to a **simulated broker** and show as filled only after the broker confirms the fill. LIVE trading is disabled |
| **VIX Intelligence** | The VIX level, regime, percentiles, VIX3M term structure, VVIX, VIX vs S&P 500, base rates of past S&P returns by VIX regime, and a "What does this mean for my portfolio?" panel for the simulated portfolio |
| **Market Scanner** | About 7,600 US-listed stocks from SEC EDGAR, scanned in rotating batches, with filters for sector, market cap, liquidity, volatility, performance, trend, RSI, 200-day average and relative volume |
| **AI Stock Opportunities** | The strongest scanner results, each with a 10-point analysis marked fact / estimate / interpretation. Strong ones are added to the watchlist with a notification. Being on the watchlist **never** triggers a purchase |
| **Advanced Chart Analysis** | Timeframes 1m to 1W, with swing structure (HH/HL, BOS/CHOCH), support and resistance zones, trendlines, estimated liquidity pools and sweeps, fair value gaps, order blocks and breakers, premium/discount, candlestick patterns, VWAP and a volume profile, all drawn on the chart. "Explain" buttons give simple and professional explanations |
| **Portfolio / Trade History / Watchlist / AI Assistant** | Simulated KPIs, equity curve, allocation, per-stock performance, the full order log with CSV export, watchlist status tracking, and a Q&A assistant (Claude if a key is set, otherwise the built-in glossary) |
| **Market data** | Crypto quotes, order book and candles (Coinbase, with Kraken fallback). OKX perpetual funding, open interest and basis. Every value is labeled `LIVE / DELAYED / HISTORICAL / CACHED / SIMULATED` with freshness timers |
| **Stock Intelligence** | Watchlist (NVDA, AAPL, MSFT, TSLA, AMD, AMZN, META, GOOGL, PLTR, COIN, MSTR, HOOD, indices and ETFs, plus your own tickers), pre- and post-market prices, multi-timeframe charts and indicators, SEC-sourced fundamentals, company news, an earnings calendar (Finnhub key), a 3-class ML outlook and cross-asset correlations |
| **AI models** | XGBoost, LightGBM, random forest, logistic, volatility-regime, momentum and statistical baseline. Purged walk-forward validation, Platt calibration, Brier, log loss, AUC, ECE and reliability curves, validation-weighted ensemble with disagreement flags, versioning, gated promotion and rollback, PSI drift and live-performance tracking |
| **Quant engine** | `Score = ($1·p − C)/(C·τ)` against read-only Kalshi quotes, with fee, slippage and uncertainty haircuts. Monte Carlo fan charts, drawdown and ruin probabilities, sensitivity grids |
| **News intelligence** | About 30 public RSS/Atom feeds, deduplication and clustering, classification, sentiment, rumor and opinion detection, and an analysis split into *reported / inferred / uncertain*. Optional Claude summaries |
| **Economic calendar** | Official BLS and BEA release calendars, FOMC and ECB meetings, previous and actual values from FRED |
| **Research** | News event studies (CAR z-scores with caveats), a regime history, and a correlation matrix with rolling windows and Fisher confidence intervals |
| **Paper trading** | Simulated spot long and short positions, plus binary research contracts settled against stored real bars |
| **Backtesting** | A hypothetical replay of out-of-sample predictions with modeled prices and a bootstrap CI |
| **Reliability** | Retries with backoff, circuit breakers, provider fallback, DB-leased scheduler, health registry, persistent error log and a System page |

Screenshots: run the app locally and visit `/`, `/agent`, `/vix`, `/chart` and `/scanner` (there are no hosted
screenshots, so nothing here depicts data that is not real).

## Quick start (local)

Requirements: Python 3.12, Node.js 20+ (22 recommended), Git.

```powershell
git clone <your-repo-url> quant-tree-intelligence
cd quant-tree-intelligence

# Backend
cd backend
python -m venv .venv
.venv\Scripts\activate             # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy ..\.env.example .env          # optional; macOS/Linux: cp ../.env.example .env
uvicorn app.main:app --reload --port 8000

# Frontend (second terminal)
cd frontend
npm ci
npm run dev                         # http://localhost:3000
```

After this one-time setup, on Windows `.\start-local.ps1` starts both servers in their own windows and opens the
dashboard (`-Rebuild` rebuilds it after code changes). The dashboard is http://localhost:3000.

API docs are at http://localhost:8000/api/docs. On the first start the scheduler backfills about 60 days of
5-minute crypto candles and about 10 years of daily equity bars, then trains the first crypto models. This takes
roughly 15–60 minutes, depending on your connection. Until then, model pages report "not ready" instead of
showing anything invented.

### With Docker

```bash
cp .env.example .env    # set POSTGRES_PASSWORD
docker compose up --build
```

## Configuration

All configuration comes from environment variables. See [`.env.example`](.env.example). Everything is optional:

| Variable | Purpose |
|---|---|
| `QTI_DATABASE_URL` | PostgreSQL URL in production (SQLite by default locally) |
| `QTI_CORS_ORIGINS` | Allowed frontend origins |
| `QTI_SEC_USER_AGENT` | Contact string that SEC EDGAR requires for fundamentals |
| `QTI_FINNHUB_API_KEY` | Earnings calendar, profiles and analyst recommendations |
| `ANTHROPIC_API_KEY`, `QTI_ANTHROPIC_MODEL` | Optional AI news summaries (default model `claude-opus-5-5`). Without a key, rule-based analysis is used |
| `QTI_ENABLE_YAHOO`, `QTI_ENABLE_KALSHI` | Turn individual data sources on or off |
| `QTI_AGENT_*` | Paper agent capital, interval and risk limits (see [docs/AGENT.md](docs/AGENT.md)) |
| `QTI_TRADING_MODE`, `QTI_LIVE_TRADING_ENABLED` | `paper` / `false`. The live broker adapter in this build rejects every order regardless |
| `QTI_SCANNER_BATCH_SIZE`, `QTI_SCANNER_INTERVAL_SECONDS` | Scanner speed (stocks per batch, seconds between batches) |
| `NEXT_PUBLIC_API_URL` | Backend URL used by the browser. Public: never put secrets here |

Secrets stay on the server. The browser never receives API keys.

## Testing

```powershell
cd backend
ruff check app tests
mypy app
pytest -q                  # unit, API and regression tests (no network)
pytest -m network          # optional live provider contract checks

cd ..\frontend
npm run lint
npm run typecheck
npm test                   # Vitest + React Testing Library
npm run build
npx playwright install chromium
npm run e2e                # Playwright, desktop and mobile viewports
```

CI runs all of these, plus `pip-audit`, `npm audit`, a gitleaks secret scan and Docker builds. A failed check
should block deployment (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

## Deployment

The recommended split is the frontend on Vercel, the backend on Render, Railway or Fly (Docker), and managed
PostgreSQL. Step-by-step instructions, free-tier caveats (sleeping services stop data collection) and cost
estimates are in **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [AI trading agent, scanner, VIX and chart analysis](docs/AGENT.md)
- [Known issues and limitations](docs/KNOWN_ISSUES.md): read this before interpreting any metric
- [Security policy](SECURITY.md)

## Known limitations (summary)

- Equity quotes come from Yahoo's unofficial endpoint and are **delayed**.
- There are no consensus economic forecasts, analyst EPS estimates or forward P/E, because these need licensed data. They are shown as unavailable.
- Order-book features are recorded live but are not yet model inputs.
- Backtests use **modeled** prices and are hypothetical.
- Server-side fallbacks are not enabled for the optional Claude summaries; failures fall back to rule-based analysis.
- The app is single-user, with no authentication.
- The paper agent is a transparent rules engine, not a predictive model. Its simulated results say nothing about future performance.
- Liquidity pools, order blocks and similar chart objects are **estimates from price structure**. No order-book or institutional order data is used.
- Scanner coverage builds up over time: it takes several hours after the first start to scan the whole universe.

## License

[MIT](LICENSE). The software is provided as is, without warranty. It is not investment advice.
