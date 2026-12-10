# AI trading agent, scanner, VIX and chart analysis

Everything on this page runs on a **simulated broker**. No real orders are placed, no brokerage account is
connected, and every balance and P&L figure is simulated. Market data is Yahoo's delayed chart endpoint plus SEC
EDGAR, and each value in the UI is labeled with its source and quality.

## Trading mode

| Setting | Default | Meaning |
|---|---|---|
| `QTI_TRADING_MODE` | `paper` | Only `paper` works |
| `QTI_LIVE_TRADING_ENABLED` | `false` | Even if set to `true`, the `LiveBrokerDisabled` adapter rejects every order |

A future live mode would need, at minimum: an eligible brokerage account, server-side credentials (never in the
frontend or in git), explicit per-order confirmation, and independent risk validation. None of this exists in
this build.

## Agent cycle (`backend/app/services/agent.py`)

The scheduler runs `agent.run_cycle` every `QTI_AGENT_INTERVAL_SECONDS` (default 300 s). Each cycle:

1. **Market hours.** `market_hours.status("XNYS")` knows weekends, NYSE holidays (rule-based, including Good
   Friday and observed dates) and early closes. Outside the regular session the agent only monitors: exits that
   come due are logged as HOLD `market_closed_exit_pending` and run at the next open.
2. **Context.** It reads the VIX regime (sizing multiplier) and SPY trend. If SPY is below its 200-day average
   (risk-off), the entry threshold goes up by 0.05.
3. **Exits for open positions.** These are the stop loss (2 ATR at entry), the target (2R), a trailing stop (2.5 ATR once the
   position is up 1 ATR), or trend deterioration (the daily close is below the 50-day average with a negative MACD
   histogram while the trade is losing).
4. **Entries.** Candidates are the default watchlist plus the top scanner results. Symbols that the AI discovery
   added to the watchlist are **not** candidates just because they are on the watchlist; they must earn a score
   of their own. A symbol is bought only when no blocker applies:

| Blocker | Rule |
|---|---|
| `market_closed` | Not in the regular session |
| `paused` | The user paused the agent |
| `vix_extreme` | VIX > 35: no new positions |
| `daily_loss_limit` | Equity is down more than 3% today |
| `max_positions` / `sector_limit` | 8 positions in total / 3 per sector |
| `max_new_per_cycle` | No more than 2 buys per cycle |
| `score_below_threshold` | The rules score is below `QTI_AGENT_MIN_SCORE` (0.62, or 0.67 when risk-off) |
| `overbought` | RSI(14) > 78 |
| `size_too_small` | Sizing gives less than 1 share |

### Score (`signals.score`)

This is a weighted, transparent rules score from 0 to 1, built from trend (20/50/200-day averages), momentum
(1/3/6/12-month returns), RSI, MACD, volatility, relative volume, distance from the 52-week high and recent news
tone. Each factor is stored with its weight, value and explanation. It is a heuristic, **not a probability**.

### Sizing

```
risk budget = equity × 0.5% × VIX multiplier × quality (0.5–1.0 by score)
shares      = floor(risk budget / (2 × ATR14))
```

The result is then capped by 10% of equity per position, by cash after the 20% reserve, and by 80% total
exposure. The VIX multipliers are:

| VIX | Regime | Multiplier |
|---|---|---|
| < 20 | very low / low / normal | 1.0 |
| 20–25 | elevated | 0.75 |
| 25–35 | high | 0.5 |
| > 35 | extreme | 0 (no buys) |

### Orders (`services/broker.py`)

An order moves through `pending → submitted → filled | rejected`. Each order has a deterministic
`client_order_id` (`agent-r{run}-{symbol}-open`, `agent-r{run}-p{position}-close`), so a retry cannot double-buy.
The paper broker fills only in the regular session, against a fresh quote, with 5 bps of slippage and a 2 bps
fee. A position is created only **after** the fill is confirmed. On startup, `recover_inflight()` marks any order left in
`pending`/`submitted` by a crash as rejected.

### Controls and API

| Endpoint | Purpose |
|---|---|
| `GET /api/agent/status` | Mode, session, last cycle, limits |
| `POST /api/agent/pause` `{paused}` | Pause or resume (open positions are still monitored) |
| `POST /api/agent/run` | Run a cycle now |
| `POST /api/agent/reset` `{starting_balance}` | New simulated account; refused while positions are open |
| `GET /api/agent/decisions`, `/agent/runs`, `/agent/positions`, `/agent/portfolio`, `/agent/equity` | Decision log and portfolio |
| `GET /api/orders`, `/api/notifications` | Order log and notifications |

## VIX intelligence (`services/vix.py`)

This uses ^VIX, ^VIX3M, ^VVIX and ^GSPC daily bars plus intraday VIX. Daily bars are aligned on the New York trading
date. The "base rates" table shows how the S&P 500 actually moved 5/21/63 days after past days in each VIX regime.
These are historical frequencies, not forecasts. The portfolio panel applies the current regime to the
simulated portfolio: it estimates each position's 120-day beta to the S&P 500 and the implied one-standard-deviation
daily move (VIX/√252) of the invested amount, and shows the agent's sizing policy for the regime.

## Scanner and opportunities (`services/scanner.py`)

- **Universe.** SEC `company_tickers_exchange.json` (NYSE, Nasdaq, Cboe), refreshed every 12 h. Shares
  outstanding come from the SEC frames API, and sector from the SIC code. Market cap = shares × last price.
- **Scanning.** It scans 40 symbols every 15 minutes (watchlist first, then unscanned symbols by size, then the oldest). It takes 2 years of daily bars,
  computes metrics and score, and stores a `ScanSnapshot`.
- **Opportunities.** These are snapshots with a score of at least 0.66. Each gets a 10-point analysis, with every point marked `fact`,
  `estimate`, `interpretation` or `unavailable`. With a score of at least 0.75, the symbol is added to the watchlist (`source =
  ai_discovery`) and a notification is created. **It is never bought because of this.**
- The watchlist status (watching / strengthening / weakening / invalidated) is re-evaluated after each scan.

## Chart analysis (`services/chart_analysis.py`)

Everything is computed from the OHLCV bars of the selected timeframe. Each object carries `basis` (`observed` or
`estimated`), the timeframe and an explanation:

- **Structure:** swing points confirmed after k bars, HH/HL/LH/LL, BOS and CHOCH.
- **Zones:** support and resistance clustered from swing points, plus trendlines.
- **Liquidity:** equal highs and lows, liquidity pools and sweeps. These are **estimates**: no order-book or institutional order data
  is used or implied.
- **Smart-money concepts:** fair value gaps (with a mitigated flag), order blocks and breakers, premium and discount.
- **Patterns and volume:** candlestick patterns, anchored VWAP, relative-volume spikes, and a volume profile (POC, VAH, VAL).

## Tests

- `backend/tests/test_market_hours.py`: holidays, early closes, session states.
- `backend/tests/test_agent.py`: sizing limits, blockers, the fill lifecycle, idempotency, recovery, stop exits, and the
  ledger invariant `start + realized + unrealized = equity`.
- `backend/tests/test_analysis_modules.py`: signals, chart analysis, VIX, assistant and news intelligence.
- `backend/tests/test_scanner.py`: scanner query, analysis, discovery-never-buys, and the API endpoints.
- `frontend/src/components/trading.test.tsx` and `frontend/e2e/app.spec.ts`: badges, order status, explanations,
  and every page with the backend offline on desktop and mobile.
