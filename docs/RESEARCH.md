# Research system and decision engine v2

Everything here is research for **paper trading only**. Nothing places real orders, and a high score, an alert or a
watchlist entry never buys anything automatically.

## 1. Why the agent lost money (`services/forensics.py`, page `/performance`)

The investigation reads the agent's closed simulated trades. It never modifies them. For each trade it reconstructs
the context on the bar before the fill: market regime, ADX, RVOL, price and the v2 gates. It also records what
happened after the exit (MFE/MAE, and whether the target or the stop was hit first within 20 bars).

Findings at the time of the upgrade (5 closed trades, all losses, -$812.51 simulated, -0.58R expectancy):

- all 5 were opened while the S&P 500 was below its 50-day average, and with relative volume below 1;
- 3 had ADX < 20 (no real trend), and one was a $2 stock;
- 4 of the 5 exits came from the single-close "trend deterioration" rule;
- fees were 1.3% of the losses, so costs were not the problem.

Five trades prove nothing on their own. The findings were treated as **hypotheses** and tested on years of data.

## 2. Decision engine v2 (`services/decision_engine.py`)

**Entry quality gates.** These were registered before any testing, and all of them must pass:

| Gate | Rule |
|---|---|
| Supportive market | S&P 500 > 50-day average > 200-day average |
| Liquidity | price ≥ $5 and 20-day average dollar volume ≥ $20M |
| Real trend | ADX(14) ≥ 20 |
| Pullback, then recovery | lowest RSI in 5 sessions ≤ 52 and close above the previous high |
| Volume confirms | RVOL ≥ 1.0 |
| Not extended | close − 20-day average ≤ 2 ATR |

**New exits.** The trailing stop engages only after +2 ATR, there is no exit on a single close below the 50-day
average, and a 30-session time stop applies.

**Test.** The test covers all stored stocks with ≥ 300 daily bars (about 1,300). Fills happen at the next open, and
costs are 7 bps per side. The stop is assumed to be hit before the target on any bar that touches both. The design
period is before 2023; the **hold-out period is 2023 onward**.

**Acceptance rule (fixed before the results).** On the hold-out period a configuration needs ≥ 30 trades, a higher
expectancy, and a drawdown no worse than v1's.

**Result.**

| Configuration | Hold-out trades | Expectancy | Max drawdown |
|---|---|---|---|
| v1 | 25,910 | -0.037R | -99.9% |
| v2 | 1,619 | +0.050R | -41% |

The v2 improvement is +0.087R with a standard error of 0.032. The gates alone passed; the exits alone did not. The
drawdown is measured on overlapping trades at full risk and overstates a real portfolio's drawdown, so use it only to
compare configurations.

Survivorship bias applies: the test uses only stocks listed today.

The agent uses v2 by default (`QTI_AGENT_ENGINE_VERSION=v2`; `v1` is still available). If SPY history is missing, new
entries are blocked. No entries are made within 5 days of earnings (`QTI_AGENT_EARNINGS_BLACKOUT_DAYS`).

## 3. Company research (`services/company_research.py`, `services/sec_intel.py`, page `/research?s=TICKER`)

Sources are SEC EDGAR (submissions, Form 4, Schedule 13D/13G, 8-K items, XBRL company facts), stored news and delayed
prices. Every item shows its date, source and link.

- **Financial health.** Revenue, margins, free cash flow, debt, cash, share count and runway. The classification is
  one of: improving / stable / temporarily struggling / deteriorating / financially distressed / structurally weak.
  - The runway test applies only to companies that are not profitable.
  - "Deteriorating" requires an operating metric to weaken. Rising debt alone is a balance-sheet caution.
- **Management.** Leadership changes come from 8-K Item 5.02. A new CEO or CFO is never treated as positive
  automatically. Previous-company track records are not verified; the page links the proxy statement instead.
- **Partnerships and contracts.** Filed 8-K Item 1.01 agreements are binding and deemed material by the company.
  News-reported deals are shown separately as "not officially confirmed". Each item answers: what, who, when, whether
  it is officially confirmed, its financial significance, the amounts mentioned, and its impact.
- **News intelligence.** Each article gets a type, importance, reliability (official filing / press release / news
  report / speculative), business impact and the price reaction since publication. Positive news does not
  automatically mean a stock should be bought.
- **Smart money and insider activity.**
  - Insider trades come from Form 4. Code P is an open-market purchase. Sales under Rule 10b5-1 plans are not counted
    as discretionary.
  - Holders above 5% come from 13D/13G filings; a 13D can mean an activist.
  - Holder changes are compared across filings. A 0% amendment means "below 5% or a reporting change".
  - Reporting delays are shown, and a holding never proves future buying.

## 4. Historical lows and reversals (`services/reversal.py`, page `/reversals`)

The scan covers stocks within 15% of their 52-week low, with a price of at least $3 and at least $5M daily dollar
volume. It measures the distance from the 52-week, 3-year and 5-year lows.

**Evidence.**

- RSI and MACD divergence, higher lows, selling exhaustion, accumulation (OBV and up/down volume), a failed breakdown,
  a reclaimed 50-day average, and a recent change of character (CHOCH).
- Patterns count only from the last 30 bars. Candlesticks count only as early evidence.

**Classes.**

| Class | Condition |
|---|---|
| Possible reversal forming | 1 early signal |
| Early reversal confirmation | 1 or more confirmations, or 2 or more early signals |
| Confirmed technical recovery setup | 2 or more confirmations, including a structural one (higher lows, reclaimed 50-day average or CHOCH), and fundamentals that are not weak |
| No convincing reversal evidence | no early signals and no confirmations |
| Potential value trap | weak fundamentals and fewer than 2 confirmations |

QTI never claims to identify the exact bottom.

## 5. Opportunity quality score (`services/conviction.py`, pages `/conviction`, `/long-term`)

The score covers ten categories: company quality, financial health, relative valuation, management, developments,
institutional activity, technical setup, reversal, market and risk/reward. Weights differ for swing and long-term
horizons. The score is 0–100 and is **not a probability**.

**Caps.**

| Condition | Maximum score |
|---|---|
| Financial health < 40 | 55 |
| Long-term horizon and valuation at the expensive extreme | 65 |
| Potential value trap | 40 |
| Swing horizon in a weak market | 65 |
| Poor reward/risk | 50 |

**High conviction** needs all of the following: a score ≥ 70, data coverage ≥ 70%, at least 3 supportive groups, and
no category ≤ 25. If no stock meets these conditions, the page shows "NO HIGH-CONVICTION OPPORTUNITY CURRENTLY
IDENTIFIED."

**Long-term classes.**

- **Undervalued quality** requires the stock to be cheap versus its own history *and* to have reasonable absolute
  multiples: P/E ≤ 25 or FCF yield ≥ 4%, P/S ≤ 15, and PEG ≤ 1.5.
- **Overvalued** applies whenever P/E > 60 or P/S > 25.
- Forward P/E and ROIC are shown as n/a; they are not estimated.

## 6. Day trading (`services/daytrading.py`, page `/day-trading`)

**Universe.** SPY, QQQ, AAPL, MSFT, NVDA, AMZN, META, GOOGL, TSLA and AMD, plus scanner stocks with ≥ $300M average
daily dollar volume and a price ≥ $10. Illiquid small caps are never proposed.

**Data.** Yahoo 1m, 5m and 60m bars (delayed about 15 minutes, including pre-market) and stored daily bars.

**Shown per instrument.**

- VWAP, the 30-minute opening range, PDH/PDL and pre-market high/low.
- Time-of-day RVOL.
- RSI 7/14/21, EMA 9/20/50, MACD, Bollinger, ADX, Stoch RSI, MFI, OBV and Fibonacci levels.
- Multi-timeframe trend from 1m to 1d, with a conflict flag.

**Liquidity.** The status (excellent / good / moderate / poor) comes from dollar volume and price. Live bid/ask quotes
and Level-2 order book data are **not available** from the free sources. The spread is therefore an **assumption** per
dollar-volume tier, and slippage uses a square-root impact model.

**Setup checklist.** The checks are grouped into families: trend, location, momentum, volume, liquidity, market and
event. Correlated indicators count once.

**Statuses.**

| Status | Condition |
|---|---|
| CONFIRMED SETUP | every required check passes, reward/risk ≥ 2 and the timeframes do not conflict |
| POTENTIAL | ≥ 70% of the required checks pass (≥ 85% in bear or high-volatility regimes) |
| WATCH – WAITING FOR CONFIRMATION | the setup is incomplete |
| NO TRADE | too few checks pass |
| NO TRADE – POOR LIQUIDITY | the instrument is not liquid enough |

## 7. Market regime, events, alerts and predictions

- **Market regime** (`services/market_regime.py`, `/regime`). The regimes are BULL, BEAR, SIDEWAYS, HIGH VOLATILITY,
  LOW VOLATILITY and TRANSITION. They are derived from SPY and QQQ trends, VIX and VIX3M, realised-volatility
  percentile, breadth and the 10-year yield. Strategy-family suitability comes from the tactics out-of-sample results,
  relative to each family's overall expectancy.
- **Events** (`services/events.py`, `/events`). Earnings dates are confirmed when Finnhub is configured; otherwise
  they are labelled *estimated* from the spacing of past 8-K Item 2.02 releases. The page also shows the historical
  earnings-day move and official macro calendars.
- **Alerts** (`services/alerts.py`, `/alerts`). There are three levels: WATCHLIST ALERT, POTENTIAL OPPORTUNITY and
  CONFIRMED SETUP. Repeats are grouped with a seen count. Notifications are sent only for new alerts and upgrades.
  Downgrades and expiries are kept in the alert's history.
- **Statistical probability** (`services/confidence.py`). A probability is shown only with ≥ 100 comparable
  out-of-sample observations, together with its Wilson 95% interval and n. Otherwise the page shows
  "INSUFFICIENT HISTORICAL DATA TO ESTIMATE PROBABILITY."
- **Prediction accuracy** (`/accuracy`). Conviction calls and confirmed day-trading setups are recorded and resolved
  automatically after their horizon. The page reports results by regime, timeframe and strategy, plus false
  bullish/bearish calls, missed opportunities and calibration (Brier score).

## 8. Learning and benchmarks (`services/lessons.py`, `services/benchmark.py`)

Every closed trade is placed in exactly one category: affected by unexpected news, poor trade, strategy unsuitable for
the conditions, correct entry with a poor exit, normal uncertainty, or worked.

Rules are never changed after a single loss. A weakness must recur in ≥ 3 trades, and a fix must pass the hold-out
test. The learning record is stored separately, so trades are never rewritten.

**Benchmarks.**

- v1 vs v2.
- Each tactic vs buy-and-hold of the same instrument over the same out-of-sample period, on return and drawdown.
- The agent vs the S&P 500.
- Publicly documented approaches, each with a citation and a method summary. The authors' reported returns are not
  reproduced, and no other bot's performance is shown.

## 9. Data safety

- The database was backed up before the upgrade to `backend/data/backups/`.
- The migrations only add tables: `intel_snapshots`, `alerts`, `ai_predictions` and `trade_lessons`.
- Every research result is stored as a versioned snapshot, so history is kept.
- The dashboard has a **New / Classic** layout switch, also available in Settings. No page or visualization was
  removed.
