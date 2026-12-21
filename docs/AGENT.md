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

### Decision engine v2 (default)

After the v1 score, every candidate must pass six quality gates: supportive market, liquidity, ADX ≥ 20, pullback then
recovery, RVOL ≥ 1 and not extended. There must also be no earnings within 5 days. Failed gates are recorded as
`gate:<key>` blockers, and the agent waits. v2 exits:

- the trailing stop engages after +2 ATR;
- there is no single-close trend exit;
- a 30-session time stop applies.

See [RESEARCH.md](RESEARCH.md) for the loss investigation and the hold-out test that justified the change. Set
`QTI_AGENT_ENGINE_VERSION=v1` to restore the old rules.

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

**"Is this a good time to buy?"** (`vix.buy_environment`) adds points per signal: VIX level (low is only mildly
positive and is never a buy signal on its own), direction vs its 5/20-day averages, speed (daily z-score, 5-day change),
term structure, S&P 500 vs its 50/200-day averages, the sell-off context (a high but falling VIX after a drawdown can be
"gradually improving"), breadth (RSP/SPY 20-day relative change and the share of scanned stocks above their 50-day
average) and headline tone (≥ 10 headlines in 72 h). Net ≥ 3 → attractive, 1..3 → improving or neutral, −1..1 → neutral,
−3..−1 → elevated risk, ≤ −3 → unfavorable. Each class maps to a strategy (gradual accumulation / wait for confirmation /
smaller positions / avoid new exposure). Key VIX levels report the measured share of days below each level.

## Scanner and opportunities (`services/scanner.py`)

- **Universe.** SEC `company_tickers_exchange.json` (NYSE, Nasdaq, Cboe), refreshed every 12 h. Shares
  outstanding come from the SEC frames API, and sector from the SIC code. Market cap = shares × last price.
- **Scanning.** It scans 40 symbols every 15 minutes (watchlist first, then unscanned symbols by size, then the oldest). It takes 2 years of daily bars,
  computes metrics and score, and stores a `ScanSnapshot`.
- **Opportunities.** These are snapshots with a score of at least 0.66. Each gets a 10-point analysis, with every point marked `fact`,
  `estimate`, `interpretation` or `unavailable`. With a score of at least 0.75, the symbol is added to the watchlist (`source =
  ai_discovery`) and a notification is created. **It is never bought because of this.**
- The watchlist status (watching / strengthening / weakening / invalidated) is re-evaluated after each scan.

### AI Buy Opportunities (`services/opportunity.py`)

- **Score 0-100**: weighted blend (technical 18, risk/reward 15, valuation 15, market 12, momentum 10, fundamentals 10,
  news 8, volume 7). Missing inputs are dropped and the remaining weights renormalized; completeness is shown. An
  extended move (RSI > 75, > 3 ATR above SMA20, +25 % in 20 days) costs 8 points per flag (max 16), so a rising price
  alone cannot produce a high score. It is a ranking, not a probability.
- **Classes** (first match): avoid (< 45, or below SMA200 with a bearish chart) → potentially overvalued (valuation
  gauge ≥ 80 and score < 78) → high-risk (risk flags and ≥ 55) → strong (≥ 70, ≥ 2R, not extended) → moderate (≥ 58) →
  neutral.
- Discovery needs class strong/moderate and score ≥ 62. Active opportunities are re-assessed after 20 h; a class change
  creates a notification and updates the watchlist note. Snapshots (`AnalysisSnapshot`) are kept when the class or score
  changes, at most hourly otherwise.

### Relative value (`services/valuation.py`)

Monthly point-in-time multiples built from SEC XBRL facts **as first filed** (no restatement look-ahead), quarters
derived from year-to-date figures, TTM only when the last quarter is ≤ 200 days old, and split-adjusted share counts.
Each metric's current value is ranked against up to 120 months of its own history (≥ 24 months required). The gauge
is the weighted mean percentile (P/E 1, EV/EBITDA 1, P/S 0.8, FCF yield 0.8 inverted, P/B 0.5) with labels at
20/40/60/80. Sector medians need ≥ 3 peers with snapshots from the last 30 days. Forward P/E is reported as unavailable
(no consensus estimates). A falling price alone does not make a stock cheap: only multiples are compared.

## Chart analysis (`services/chart_analysis.py`)

Everything is computed from the OHLCV bars of the selected timeframe. Each object carries `basis` (`observed` or
`estimated`), the timeframe and an explanation:

- **Structure:** swing points confirmed after k bars, HH/HL/LH/LL, BOS and CHOCH.
- **Zones:** support and resistance clustered from swing points, plus trendlines.
- **Liquidity:** equal highs and lows, liquidity pools and sweeps. These are **estimates**: no order-book or institutional order data
  is used or implied.
- **Smart-money concepts:** fair value gaps (with a mitigated flag), order blocks and breakers, premium and discount.
- **Volume:** anchored VWAP, relative-volume spikes, and a volume profile (POC, VAH, VAL).
- **Patterns** (`services/patterns.py`): candlesticks with prior-move context and ATR size filters; chart patterns
  from alternating confirmed pivots with a 0.75 × ATR tolerance and line fits; structure events. Each item has a status
  (developing / awaiting confirmation / confirmed / failed / objective reached), a fit-quality confidence (not a
  probability), levels, invalidation and the confirmation still required. The overall interpretation weights chart
  patterns 1.0, structure 0.8 and candles 0.45, decays with age and states conflicting evidence explicitly.
- **Liquidity map** (`services/liquidity.py`): swing highs/lows, equal highs/lows, previous day/week highs and lows and
  stop clusters (only with evidence: ≥ 3 touches or confluence). Each zone has a range, strength 0-100, status
  (untapped / swept = traded through and closed back / broken = closed beyond) and an explanation. Targets are ranked by
  strength × trend alignment / (1 + 0.35 × distance in ATR). All zones are **estimates** from price; no order-book or
  institutional order data is used or implied.

## Tactics, learning and market intelligence

- `services/strategy_features.py`: causal features. Pivots are confirmed k=3 bars later. Shorts are evaluated on mirrored prices (o,h,l,c → −o,−l,−h,−c), so every long rule applies symmetrically.
- `services/strategies.py`: 23 strategies, each with named setup and trigger conditions, an exit rule, an ATR stop and target, and a time limit. The simulator fills at the next bar's open, checks the stop before the target, and applies one-way costs (stocks 0.05%, ETF/gold 0.03%, crypto 0.15%). `research()` runs a 5-block walk-forward: the parameter variant is chosen on earlier blocks (≥ 10 trades) and only later-block trades count as out-of-sample. Reliability is < 30 trades insufficient, < 100 limited, otherwise adequate.
- `services/tactics.py`: the research run (scheduler `tactics_research`, at most every ~20h; results kept per run in `strategy_results`). The live scanner (`tactics_live`, every 15 min) evaluates conditions on the last closed bar, persists states (`tactic_states`) and logs confirmed setups (`tactic_signals`). These are followed forward with the tested exits. A confirmed setup with negative or untested evidence, or with unfavourable conditions, is shown as WAIT.
- `services/learning.py`: `trade_reviews` holds one review per closed agent position and never modifies the position. `propose()` finds an "avoid condition X" filter on the first half of out-of-sample trades and validates it on the second, unseen half. Every proposal is stored in `strategy_versions` as `candidate` or `rejected` and is never adopted automatically.
- `services/markets.py`: Solana, Gold, Top 3 Hot Stocks (`hot_picks` history) and the VIX risk meter with analogs.
- Endpoints (`api/intel_api.py`): `/tactics/overview|strategy/{key}|results|opportunities|signals`, `POST /tactics/scan|research`, `/intel/solana|gold|hot-stocks|vix-risk`, `/learning/summary|reviews|versions|trade/{id}`.
- New tables only (`create_all` adds them; no existing table is altered): strategy_runs, strategy_results, strategy_versions, tactic_states, tactic_signals, trade_reviews, hot_picks.

## Tests

- `backend/tests/test_market_hours.py`: holidays, early closes, session states.
- `backend/tests/test_agent.py`: sizing limits, blockers, the fill lifecycle, idempotency, recovery, stop exits, and the
  ledger invariant `start + realized + unrealized = equity`.
- `backend/tests/test_analysis_modules.py`: signals, chart analysis, VIX, assistant and news intelligence.
- `backend/tests/test_scanner.py`: scanner query, analysis, discovery-never-buys, and the API endpoints.
- `backend/tests/test_patterns.py`: every candlestick family, double/triple tops and bottoms, head and shoulders,
  triangles, flags, wedges, cup and handle, breakouts, false breakouts, consolidation and conflict reporting on
  synthetic OHLCV with known geometry, plus random walks on several timeframes.
- `backend/tests/test_intelligence.py`: liquidity status and PDH/PDL, valuation (first-filed, YTD quarters, splits,
  cheap vs expensive, price-drop-is-not-cheap), VIX buy-environment classes, opportunity classes and the extension
  penalty, and the new API endpoints.
- `frontend/src/components/trading.test.tsx` and `frontend/e2e/app.spec.ts`: badges, order status, explanations,
  and every page with the backend offline on desktop and mobile.
