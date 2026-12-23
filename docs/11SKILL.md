# 11SKILL Intelligence Center

`/11skill` in the app. Backend in `backend/app/services/skills11/`, API under `/api/skills11`.

Research and paper trading only. No skill and no combination of skills places an order. Scores are quality scores, not probabilities.

## Source

The eleven skills come from [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) at commit `3d0f4ef` (MIT licence; see `THIRD_PARTY_NOTICES.md`).

- **Inspection before adapting.** The repository was read in full before anything was adapted. It uses only the Python standard library and public endpoints (Yahoo, Nasdaq Trader, SEC, House Clerk, Stooq), and needs no API keys.
- **Not executed or copied.** Its code was never run inside QTI and was not copied in. Each skill's rules were re-implemented on QTI's providers, database and paper account.

| # | Skill (original) | QTI module | Analyses | Votes (day / long) |
|---|---|---|---|---|
| 1 | Chart Scanner (`trader-scanner`) | `price_skills.scanner` | 20-day closing-high breakout, bull flag, reclaim of the 20-day average, oversold, oversold bounce; 15-minute opening-range breakout | 0.7 / 0.4 |
| 2 | News Monitor (`trader-news`) | `news_alerts` | Yahoo RSS headlines (tagged), SEC 8-K items, price move | 0.7 / 0.6 – can only warn or veto, never support |
| 3 | Entry Timer (`trader-entry`) | `price_skills.entry_timer` | Opening-range breakout on a **closed** 5-minute bar, 9:45–15:30 | 1.0 / – |
| 4 | Exit Planner (`trader-exit`) | `price_skills.exit_plan` | Stop at the range midpoint (rounded down), 2R target, flat by 15:55 | gate only |
| 5 | Time Machine (`trader-timemachine`) | `timemachine` | 10,000 replays from the stock's own 5-minute sessions (seed 19), plus a history replay | 1.0 / – |
| 6 | Risk Manager (`trader-risk`) | `risk_budget.check_day / check_long` | Stop, max loss, reward:risk, trades per day, entry window, position cap; for long-term: liquidity, volatility, drawdown, distress, fund concentration | gate (veto) |
| 7 | Budget Manager (`trader-budget`) | `risk_budget.size` | Whole shares within four caps (max loss, position, max order, cash after reserve) | gate |
| 8 | Order Executor (`trader-broker`) | `risk_budget.ticket` | **Preview only**: a disconnected paper bracket ticket. QTI never sends it anywhere. | never |
| 9 | Price Alerts (`trader-alerts`) | `news_alerts.alerts_finding` | Which alert rules would ring | context |
| 10 | Earnings Analyst (`trader-analyst`) | `analyst` | SEC XBRL quarters (derived Q4), YoY revenue/EPS, margins, one-offs, TTM | – / 1.0 |
| 11 | Pelosi Tracker (`trader-pelosi`) | `pelosi` | House periodic transaction reports (official PDFs via `pdftotext`) | context only |

### Limits of what QTI uses

- **Senate reports.** These sit behind a click-through agreement, so they are not automated.
- **Fund analysis.** Analysing ETFs and funds is a **QTI module** (`funds.py`). None of the eleven skills analyses funds, and the page labels this module as QTI's own, not as a skill.
- **Fund data sources.**
  - Holdings, countries, currencies and net assets come from SEC N-PORT. The holdings are as of the report period, which is published about 60 days later.
  - Returns, drawdowns and tracking error come from daily prices or NAV. Tracking error is measured against an ETF **proxy** benchmark.
- **What is never estimated.**
  - Expense ratios: these are in the prospectus and shown as "n/a".
  - Sector weights for funds: these are only *matched* from holding names, and the coverage is shown.
  - UITs such as SPY: they do not file N-PORT.

## Consensus engine (`consensus.py`)

1. **Findings.** Each skill returns a finding:
   - a stance: support, contradict, neutral or context;
   - a strength from 0 to 1;
   - the reliability of its data;
   - what is missing;
   - optionally, a critical risk.
2. **Families counted once.** Correlated evidence shares a family, and each family is counted once. For example, the Scanner, the Entry Timer and QTI's day checklist are all price action. A family weighs as much as its most relevant member.
3. **Weights by timeframe.** Relevance depends on the timeframe; see the weights in the table above. Each weight is multiplied by the reliability of the data: high 1.0, medium 0.8, low 0.5.
4. **Score.** Score = 50 + 50 × (weighted family average).
5. **Coverage.** Coverage is the share of expected evidence that was actually available. If it is below 50%, the result is *Insufficient evidence*.
6. **Critical risk veto.** A critical risk means *Avoid / high risk*, with the score capped at 30, however many skills support the asset. Critical risks are:
   - a Risk Manager block;
   - a refused plan or size;
   - a bankruptcy, delisting or restatement 8-K;
   - a trading halt;
   - financial distress.
7. **Classes.**
   - Strong research candidate: score ≥ 70, at least 2 supporting families and coverage ≥ 70%.
   - Potential opportunity: score ≥ 60.
   - Watchlist: score ≥ 35.
   - Avoid / high risk: below 35.
8. **Extra conditions for a strong candidate.**
   - Day trading: requires a live closed-bar trigger and a non-timing Risk PASS.
   - Long-term stocks: require supportive reported fundamentals.
9. **Conclusions.**
   - BUY CANDIDATE: only for a strong candidate.
   - HOLD / MONITOR: for paper holdings or an earlier positive thesis.
   - SELL / REDUCE RESEARCH ALERT: when a held or earlier-positive asset falls below 40 or hits a critical risk.
   - WAIT: everything else.

QTI's own research enters as labelled inputs, not as skills: market regime, financial health, valuation, the reversal engine and fund structure.

## Asset discovery (`discovery.py`)

- **Day trading.** The instruments from QTI's day-trading engine (liquid only).
- **Stocks.**
  - Selection: the top 7 per cap bucket (large ≥ $10B, mid $2–10B, small $300M–2B; price ≥ $5, ADV ≥ $10M), plus the conviction ranking, reversal candidates and the watchlist. At most 36 stocks.
  - Categories added after analysis:
    - Growth: revenue YoY ≥ 15%.
    - Value: P/E ≤ 15. A low price alone never makes a stock "value".
    - Dividend: yield ≥ 2%.
    - Emerging tech: tech sector, under $10B, revenue YoY ≥ 20%.
    - Near lows with recovery evidence: reversal engine says early or confirmed, and the price is within 15% of the 52-week low.
- **ETFs and funds.** 28 ETFs and 14 funds across the requested categories.
  - An instrument is dropped when there is no price data.
  - It is also dropped when its official name does not match the expected category, rather than being mislabelled. Dropped instruments are listed.

The full scan runs every 2 hours (about 3 minutes). Disclosures, Time Machine calibration and rule validation run daily. You can also start a scan with **Re-scan now**.

Rankings are separate for:

- day trading
- long-term stocks
- ETFs
- funds
- undervalued
- reversal
- emerging catalysts

Day-trading and long-term scores are never compared. Empty lists show **NO SUFFICIENTLY STRONG OPPORTUNITIES IDENTIFIED.**

## Performance (`performance.py`)

- **Paper predictions.** Each scan records one paper prediction per asset per day from the consensus, and one from each voting skill (`AiPrediction`, source `11s:*`).
  - Horizon: 1 day for day trading, 20 days for long-term.
  - They are resolved from real closes by the shared resolver and never rewritten.
  - Per-skill votes are kept off the global accuracy page; the consensus is included there.
- **Statistics.** Accuracy with a Wilson 95% interval, false bullish and false bearish calls, by skill, regime, category and timeframe. Fewer than 30 calls is labelled too few.
- **Time Machine calibration.** Simulated "target first" odds are compared with what the real bars did.
- **Rule validation.** The Chart Scanner's daily rules are tested on stored daily bars.
  - Design period: before 2023. Hold-out period: 2023 onward.
  - Forward 5- and 20-day returns are compared with all days in the same period.
  - Results are biased by survivorship and by overlapping windows, both stated on the page. Rules are not tuned to these numbers.

## Data labels

| Data | Label |
|---|---|
| Intraday bars | DELAYED (Yahoo, about 15 minutes) |
| Daily bars | HISTORICAL |
| Funds | END-OF-DAY NAV |
| SEC and House documents | Shown as filed |
| Time Machine odds, paper sizes and tickets | SIMULATED |
