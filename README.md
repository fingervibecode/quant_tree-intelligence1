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
| **Research system** (decision engine v2) | Loss forensics, plus a **decision engine v2** with six pre-registered quality gates and new exits. It was accepted only after improving expectancy and drawdown on a 2023+ hold-out period. **Company research** from SEC filings covers financial health, management changes, binding contracts vs news-reported deals, news intelligence, and **smart money & insider activity** (Form 4 with 10b5-1, 13D/13G). It also includes **bottom-reversal** classification near historical lows, a 10-category **opportunity quality score** (not a probability) with **High-Conviction**, **Long-Term** and **Day Trading** pages, a market-regime banner, an earnings/event calendar, three-level grouped alerts, probability shown only with ≥100 observations and a 95% CI, prediction-accuracy tracking, structured loss lessons and benchmarks. See [docs/RESEARCH.md](docs/RESEARCH.md) |
| **11SKILL intelligence center** | Eleven trading skills adapted from [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT). They analyse stocks, ETFs and funds (SEC N-PORT holdings). A consensus engine counts correlated evidence once, vetoes critical risks and never lets one skill create a buy candidate. Separate day-trading and long-term rankings, beginner explanations per skill, and paper-prediction accuracy with hold-out rule validation. See [docs/11SKILL.md](docs/11SKILL.md) |
| **VIX Intelligence** | A **six-level risk meter** (very low to extreme, from the VIX level, its change, percentile, term structure, S&P 500 trend, breadth, realized volatility, volatility expansion and economic events) with **historical analogs** (S&P 500 after similar readings at 1 week, 1 month and 3 months, with n and base rates). The VIX level, regime, percentiles, VIX3M term structure, VVIX, VIX vs S&P 500, long-term history with key levels, base rates of past S&P returns by VIX regime, an **"Is this a good time to buy?"** panel (VIX level, direction and speed, S&P 500 trend, breadth, headline tone → attractive / improving / neutral / elevated risk / unfavorable, with an outlook and a buying strategy) and a "What does this mean for my portfolio?" panel for the simulated portfolio |
| **Market Scanner** | About 7,600 US-listed stocks from SEC EDGAR, scanned in rotating batches, with filters for sector, market cap, liquidity, volatility, performance, trend, RSI, 200-day average and relative volume |
| **AI Buy Opportunities** | A recommendation center with an **AI Opportunity Score 0-100** (technical setup, momentum, relative valuation, fundamentals, volume, news, risk/reward, market conditions; every contribution explained; not a probability), six classes from Strong to Avoid, "Why buy this stock right now?" in 10 questions, **relative value analysis** (P/E, P/S, P/B, EV/EBITDA, FCF yield vs the company's own point-in-time history and sector peers, from SEC filings), "Is this a smart opportunity right now?" with short-term vs long-term verdicts, and preserved analysis history. Discoveries go to the watchlist with a notification and are re-assessed as conditions change. Nothing is **ever** bought automatically |
| **Tactics** (strategy research) | 23 rule-based strategies in five families (trend, momentum, mean reversion, breakout, price action: MA cross, EMA trend, ADX, pullback, RSI/MACD momentum, momentum breakout, relative strength, RSI/Bollinger/VWAP reversion, overextension, opening-range and PDH/PDL breakouts, S/R, volume and volatility breakouts, liquidity sweep, FVG, order block, BOS, CHOCH, flags). Each one is backtested on US stocks, index ETFs, gold, Solana, BTC and ETH on 1d/1h/15m bars with **walk-forward out-of-sample validation**, costs, next-bar fills and no look-ahead. It reports win rate, profit factor, expectancy, drawdown, Sharpe, holding time, streaks, sample size, test period and reliability, plus a breakdown by session, volatility, trend, volume and VIX. A live scanner shows **Current tactic opportunities** (forming / waiting / confirmed / invalidated) with **"What should I do?"** steps: WAIT, WATCH, CONFIRMATION REQUIRED, PAPER TRADE OPPORTUNITY, INVALIDATED or NO TRADE. Confirmed setups are forward-tested on new bars |
| **Solana / Gold intelligence** | Price, market cap and supply (CoinGecko), multi-timeframe technicals, Solana network TPS (public RPC), perp funding, relative strength vs BTC, news and catalysts. For gold: measured drivers (DXY, 10Y yield, TIPS real yield, breakevens, S&P 500 correlations, central-bank and geopolitics headlines) and a measured check of whether gold actually rose when the VIX was high. Both end in a transparent factor-by-factor answer to "Is it an opportunity right now?" |
| **Top 3 Hot Stocks** | A multi-factor ranking (relative strength, momentum, volume, patterns, structure, breakout distance, fundamentals, catalysts and news, sector momentum, valuation, market, downside risk) with published weights and steps. It shows fewer than three stocks when fewer qualify, adds qualifiers to the watchlist and never buys |
| **What the AI has learned** | A post-trade review of every closed simulated trade (MFE/MAE, volume confirmation, regime change, premature entry, pattern failure, risk management). It also shows recurring mistakes, the best and worst strategies and market conditions, deterioration and forward-test results. Rule-change proposals are versioned and validated on unseen trades against the original, and they are **never applied automatically**. Historical trades are never rewritten |
| **Advanced Chart Analysis** | Timeframes 1m to 1W, with swing structure (HH/HL, BOS/CHOCH), support and resistance zones, trendlines, fair value gaps, order blocks and breakers, premium/discount, VWAP and a volume profile. **Pattern recognition**: 12 candlestick patterns, 20 chart patterns (head and shoulders, double/triple tops and bottoms, triangles, flags, wedges, rectangles, cup and handle) and structure events (BOS, CHOCH, trend reversal, consolidation, breakout, false breakout), each with status, confidence, levels and the confirmation still needed, plus an overall interpretation that states conflicts. A **liquidity map** (swing highs/lows, equal highs/lows, PDH/PDL, PWH/PWL, stop clusters) with per-layer toggles, swept status and "Where is the price most likely to seek liquidity?". Every pattern, zone, metric and signal has an "Explain" panel |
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
| `QTI_AGENT_*` | Paper agent capital, interval and risk limits (see [docs/AGENT.md](docs/AGENT.md)). `QTI_AGENT_ENGINE_VERSION` = `v2` (default) or `v1`; `QTI_AGENT_EARNINGS_BLACKOUT_DAYS` (default 5) |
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
- [Research system, decision engine v2, day trading, long-term and alerts](docs/RESEARCH.md)
- [11SKILL intelligence center: eleven adapted trading skills, consensus engine, stock/ETF/fund discovery](docs/11SKILL.md)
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
- Strategy backtests use free delayed data (Yahoo, Coinbase): intraday history is 60 days for 15m and 730 days for 1h, so many intraday results have small samples and are labelled "insufficient" or "limited". The "best market" per strategy is the best of many tests, so its edge is overstated (multiple-testing bias). Only the forward test is an independent check. Single-stock results carry survivorship bias. News-driven days cannot be tagged historically.
- Every price chart has an RSI panel. RSI 70/30 are shown as zones, never as automatic signals.
- Scanner coverage builds up over time: it takes several hours after the first start to scan the whole universe.

## License

[MIT](LICENSE). The software is provided as is, without warranty. It is not investment advice.
