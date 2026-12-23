"""The eleven skills: what each one does, which data it reads, how it votes in the consensus engine.

Every description below is taken from the skill's own SKILL.md and implementation in
github.com/Jakeschincariol/day-trader-skill (commit 3d0f4ef, 2026-10-20), restated for QTI. Where QTI uses a
skill differently from the original (for example the Order Executor, which here only previews a paper ticket),
the difference is stated in `qti_adaptation`.
"""

from __future__ import annotations

from typing import Any

SOURCE_REPO = "https://github.com/Jakeschincariol/day-trader-skill"
SOURCE_COMMIT = "3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd"
LICENCE = "MIT, (c) 2026 Jake Schincariol"

# weight: relevance in the consensus by horizon (0 = does not vote for that horizon).
# family: correlated skills share a family and are counted once (see consensus.py).
# gate: the skill can veto (a BLOCK / refusal is a critical risk) even when it does not vote.
SKILLS: list[dict[str, Any]] = [
    {
        "key": "scanner", "name": "Chart Scanner", "origin": "trader-scanner", "file": "trader-scanner/scan.py",
        "analyzes": "Chart setups: 20-day closing-high breakout, bull flag, reclaim of the 20-day average, oversold, "
                    "oversold bounce (daily closes) and the 15-minute opening-range breakout (5-minute bars).",
        "beginner": "Looks through many charts and lists the ones that match a simple, fixed rule - like a filter. "
                    "A match means 'worth a look', never 'buy'.",
        "data": "Daily closes (QTI database, Yahoo) and today's 5-minute bars (Yahoo, delayed).",
        "method": "breakout_20d: last close above every close of the 20 sessions before it. bull_flag: up more than "
                  "10% over the 10 sessions before the last 5, then the last 5 closes inside a 5% range. "
                  "reclaim_ma20: previous close under its 20-day average, last close above it. oversold: RSI 14 "
                  "(Wilder) under 30. oversold_bounce: RSI was under 30 yesterday and today closed up. Opening-range "
                  "breakout: the first completed 5-minute bar after 9:45 that CLOSES above the high of the 9:30-9:45 "
                  "bars; every bar from 9:30 must be present.",
        "strengths": "Simple, transparent rules; the same rule is applied to every chart; cheap to run on many assets.",
        "limitations": "A rule match is not a prediction. Closing-price rules ignore intraday highs and lows. Oversold "
                       "can stay oversold (falling knife). Free data is delayed and can have gaps.",
        "qti_adaptation": "Runs on QTI's stored daily bars and the 60-day 5-minute history; also applied to ETFs and "
                          "funds (daily rules only - funds have no intraday bars).",
        "family": "price_action", "weight": {"day": 0.7, "long": 0.4}, "gate": False,
    },
    {
        "key": "news", "name": "News Monitor", "origin": "trader-news", "file": "trader-news/news.py",
        "analyzes": "Breaking headlines per ticker, the company's 8-K filings (with the important items flagged) and "
                    "how far the price is from yesterday's close.",
        "beginner": "Checks whether something happened to the company - earnings, a lawsuit, a CEO change, a trading "
                    "halt - before anyone relies on a chart.",
        "data": "Yahoo Finance headline RSS per ticker, SEC EDGAR 8-K filings, the latest delayed price.",
        "method": "Every item is tagged (earnings, analyst, legal, deal, capital, people, risk, halt, regulatory, macro) "
                  "with the skill's keyword rules. 8-K items 1.03 bankruptcy, 1.05 cyber incident, 2.02 results, 2.04 "
                  "debt acceleration, 2.06 impairment, 3.01 delisting notice, 4.02 non-reliance on past financials, "
                  "5.01 change in control and 5.02 officer change are marked important. A move of 3% or more from "
                  "yesterday's close is marked MOVING.",
        "strengths": "Filings beat headlines: an 8-K is what the company told the SEC. Flags event risk that a chart "
                     "cannot show.",
        "limitations": "Headlines are leads, not facts, and keyword tags can misfire. It never predicts direction, so "
                       "in QTI it can only warn (contradict) or stay neutral - good news never becomes a buy signal "
                       "on its own.",
        "qti_adaptation": "Uses QTI's SEC filing reader for 8-K items and the skill's tag rules; results are kept in "
                          "QTI's snapshot history instead of a state file.",
        "family": "events", "weight": {"day": 0.7, "long": 0.6}, "gate": True,
    },
    {
        "key": "entry", "name": "Entry Timer", "origin": "trader-entry", "file": "trader-entry/entry.py",
        "analyzes": "Whether today's opening-range breakout has actually triggered, bar by bar.",
        "beginner": "Waits for proof. A price that pokes above a level in the middle of a bar is not an entry; a bar "
                    "that CLOSES above it is.",
        "data": "Today's 5-minute bars (Yahoo, delayed ~15 minutes).",
        "method": "Opening range = high and low of the 9:30, 9:35 and 9:40 bars. Trigger = the first completed bar "
                  "after the range whose close is above the range high (a close exactly at the level does not count). "
                  "No entries before 9:45 or after 15:30 (12:30 on an early-close day). Reports not open / range "
                  "forming / waiting (and how far) / triggered (time, price, volume vs the range bars) / expired.",
        "strengths": "Removes guesswork about 'has it broken out'. Only closed bars count.",
        "limitations": "Long side only. A trigger is information, not a promise; a late entry after the move is a "
                       "different trade. Delayed data means the real-time state can differ.",
        "qti_adaptation": "Evaluated on each scan instead of a background watch loop; never hands off to a broker.",
        "family": "price_action", "weight": {"day": 1.0, "long": 0.0}, "gate": False,
    },
    {
        "key": "exit", "name": "Exit Planner", "origin": "trader-exit", "file": "trader-exit/exit.py",
        "analyzes": "Where the setup has failed (stop) and where the trade takes its target, set before any entry.",
        "beginner": "Decides how a trade ends before it starts, so nobody has to decide in the middle of a fast move.",
        "data": "The entry from the Entry Timer and the opening range.",
        "method": "Stop at the opening-range midpoint, rounded down to the cent; target at 2R (two times the risk per "
                  "share), rounded half up. Refuses a stop at or above the entry, a target at or below it, a risk under "
                  "0.05% of the price (too tight to survive the spread) and an entry at or after the 15:55 flat-by time.",
        "strengths": "Forces a written plan with a defined loss per share.",
        "limitations": "A stop is a plan, not a guarantee: a gap or fast market can fill past it. Long side only.",
        "qti_adaptation": "When the setup is still waiting, the plan is computed ahead at the range high and labelled "
                          "'planned ahead' (the skill's --entry option).",
        "family": "trade_plan", "weight": {"day": 0.0, "long": 0.0}, "gate": True,
    },
    {
        "key": "timemachine", "name": "Time Machine", "origin": "trader-timemachine",
        "file": "trader-timemachine/timemachine.py",
        "analyzes": "How often the plan hits the target first, the stop first, or neither by the close.",
        "beginner": "Replays the rest of the day 10,000 times using the stock's own recent 5-minute bars, and checks "
                    "what really happened every past day the same rule fired. It is a reality check, not a forecast.",
        "data": "60 days of 5-minute bars (Yahoo): only full 78-bar sessions before today.",
        "method": "Each replay draws, for every remaining bar, a past bar from the same time of day (+/- 2 bars) at "
                  "random and scales it to the current price; a bar touching both the stop and the target counts as "
                  "the stop. Seed 19, so anyone can repeat the numbers. The verdict compares the target's share of "
                  "replays that hit a side with the break-even share 1/(1+R): under 5 points 'close to a coin flip / "
                  "break-even', 5-15 'leans', 15+ 'strongly'. The history replays the same rule on every past session.",
        "strengths": "Honest about odds; built from the stock's own behaviour; reproducible.",
        "limitations": "60 days cannot contain events those days never saw (earnings, halts, news). A simulation is not "
                       "a prediction. Needs at least 20 full sessions.",
        "qti_adaptation": "Simulated odds are shown with their basis and seed; they never replace QTI's rule that a "
                          "probability needs >= 100 real observations.",
        "family": "statistics", "weight": {"day": 1.0, "long": 0.0}, "gate": False,
    },
    {
        "key": "risk", "name": "Risk Manager", "origin": "trader-risk", "file": "trader-risk/check.py",
        "analyzes": "Whether a proposed trade breaks a limit: max loss per trade, reward:risk, daily loss, trades per "
                    "day, entry window, position size, cash.",
        "beginner": "The gate between an idea and an order. A BLOCK is final; a PASS only means the idea is allowed "
                    "to be looked at.",
        "data": "The trade plan, the simulated paper account and today's simulated orders.",
        "method": "Day trades: stop required, qty x (entry - stop) <= max loss per trade, reward:risk >= the minimum, "
                  "today's total risk <= the daily loss limit, trades per day, entry window 9:45-15:30 New York time, "
                  "position cap and cash buffer. Long-term research: liquidity, volatility, drawdown, financial "
                  "distress and (for funds) concentration.",
        "strengths": "Keeps each loss and each day's losses small; catches limit breaches before anything happens.",
        "limitations": "Limits do not make a trade win. A PASS is not a recommendation.",
        "qti_adaptation": "Limits come from QTI's paper-agent settings (equity at risk per trade, daily loss limit, "
                          "position cap, cash reserve). A BLOCK vetoes the opportunity in the consensus.",
        "family": "risk", "weight": {"day": 0.0, "long": 0.0}, "gate": True,
    },
    {
        "key": "budget", "name": "Budget Manager", "origin": "trader-budget", "file": "trader-budget/size.py",
        "analyzes": "How many whole shares fit inside four limits: max loss per trade, position cap, max order and cash.",
        "beginner": "Turns a plan into a size. The further away the stop, the fewer shares.",
        "data": "The plan's entry and stop, the simulated paper account.",
        "method": "Shares = the smallest of max-loss / risk-per-share, position cap / entry, max order / entry and "
                  "(cash - buffer) / entry; it says which limit decided. Zero shares is a refusal, not a smaller order.",
        "strengths": "Sizing to a maximum loss keeps each loss small and comparable.",
        "limitations": "It does not make a trade better. Paper sizes only.",
        "qti_adaptation": "Sizes against the simulated paper account; the size is shown, never ordered.",
        "family": "risk", "weight": {"day": 0.0, "long": 0.0}, "gate": True,
    },
    {
        "key": "broker", "name": "Order Executor", "origin": "trader-broker", "file": "trader-broker/ticket.py",
        "analyzes": "What a bracket order (entry, stop-loss, take-profit) for an approved plan would look like.",
        "beginner": "In the original project this is the only skill that can lead to a real order, after three "
                    "separate yeses. In QTI it only shows a paper ticket.",
        "data": "The Budget Manager's size and the Risk Manager's verdict.",
        "method": "Builds the ticket (symbol, whole shares, stop-loss, take-profit, max loss at the stop) and marks it "
                  "READY only when the Risk Manager passed that exact plan.",
        "strengths": "Shows exactly what would be at stake.",
        "limitations": "Deliberately disconnected: QTI has no broker connection, never sends the ticket anywhere and "
                       "never places real orders. The QTI paper agent decides independently with its own v2 gates.",
        "qti_adaptation": "Alpaca / Interactive Brokers connectivity from the original skill is NOT integrated (LIVE "
                          "trading stays disabled). Informational only: it never votes.",
        "family": "execution", "weight": {"day": 0.0, "long": 0.0}, "gate": False,
    },
    {
        "key": "alerts", "name": "Price Alerts", "origin": "trader-alerts", "file": "trader-alerts/alerts.py",
        "analyzes": "The NYSE clock, moves of 3% or more from the previous close, and the stop / target / flat-by "
                    "alerts that belong to a plan.",
        "beginner": "Watches the numbers so you do not have to stare at a chart. An alert is a fact, never an order.",
        "data": "Delayed quotes (Yahoo), NYSE holidays and early closes.",
        "method": "Each rule rings once. Plan alerts: stop, target and 'flat by close' at 15:55 (12:55 on early "
                  "closes). QTI also turns consensus results into its three-level alerts.",
        "strengths": "Grouped, ring-once alerts avoid spam.",
        "limitations": "Free quotes are delayed; a price can pass a level between two checks.",
        "qti_adaptation": "Feeds QTI's existing alert centre (WATCHLIST ALERT / POTENTIAL OPPORTUNITY / CONFIRMED "
                          "SETUP). Informational only: it never votes.",
        "family": "monitoring", "weight": {"day": 0.0, "long": 0.0}, "gate": False,
    },
    {
        "key": "analyst", "name": "Earnings Analyst", "origin": "trader-analyst", "file": "trader-analyst/facts.py",
        "analyzes": "What changed in the reported numbers: revenue, margins, net income and diluted EPS quarter by "
                    "quarter against the same quarter a year earlier, plus the trailing twelve months.",
        "beginner": "Reads the numbers the company actually filed with the SEC - not the press release headline - and "
                    "says plainly what changed.",
        "data": "SEC EDGAR XBRL company facts (10-Q / 10-K), the latest earnings 8-K.",
        "method": "Quarterly values from 80-100 day periods; the fourth quarter is derived as the 10-K year minus its "
                  "three quarters and marked 'derived'. Growth is against the same quarter a year earlier. When net "
                  "income is above operating income it flags gains outside the business. When SEC's facts lag a filed "
                  "report it says so.",
        "strengths": "Filed numbers, compared like with like; flags one-offs and stale data.",
        "limitations": "Backward-looking. No forward estimates. Banks and insurers have no gross margin. It never says "
                       "cheap, expensive, buy or sell - in QTI its trend reading is one input among several.",
        "qti_adaptation": "Also reads declared dividends per share (for the dividend category). Stocks only: ETFs and "
                          "funds are analysed by QTI's fund module instead.",
        "family": "fundamentals", "weight": {"day": 0.0, "long": 1.0}, "gate": False,
    },
    {
        "key": "pelosi", "name": "Pelosi Tracker", "origin": "trader-pelosi", "file": "trader-pelosi/ptr.py",
        "analyzes": "Stock trades that members of the US House disclosed in Periodic Transaction Reports (STOCK Act).",
        "beginner": "Reads public disclosures quickly. They are filed up to 45 days after the trade, so they say what "
                    "someone bought weeks ago - not what anyone will buy next, and not inside information.",
        "data": "House Clerk's public PTR index and PDFs (disclosures-clerk.house.gov).",
        "method": "Reads the yearly index (member, filing type, date, document id); parses each recent PTR into rows: "
                  "owner, asset, ticker, purchase/sale, trade date, amount RANGE, days to disclose (over 45 = late).",
        "strengths": "Quotes the official filing, not a third-party tracker.",
        "limitations": "Weeks-old information; amounts are ranges; options are not shares. Senate reports need a "
                       "manual agreement on efdsearch.senate.gov and are not automated. Never a buy signal.",
        "qti_adaptation": "Context only: shown next to an asset when a recent disclosure mentions it; it never votes. "
                          "PDF parsing needs the poppler 'pdftotext' tool; without it only the filing list is shown.",
        "family": "disclosure", "weight": {"day": 0.0, "long": 0.0}, "gate": False,
    },
]

BY_KEY = {s["key"]: s for s in SKILLS}


def public() -> list[dict[str, Any]]:
    return [dict(s) for s in SKILLS]
