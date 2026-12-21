"""Beginner-friendly explanations: simple definition, detailed explanation, practical example and why it matters.
"How it affects the current stock" is supplied by the page that opens the explanation (the `context` text).

Existing glossary entries keep their text; these entries add the `example` and `detailed` fields and new terms."""

from __future__ import annotations

E = dict[str, str]


def _e(title: str, simple: str, detailed: str, example: str, why: str, limits: str = "") -> E:
    return {"title": title, "simple": simple, "professional": detailed, "detailed": detailed, "example": example,
            "why": why, "limits": limits, "how": ""}


EDU: dict[str, E] = {
    "pe_ratio": _e("P/E ratio (price-to-earnings)",
                   "It compares a company's share price with how much money the company earns per share.",
                   "P/E = share price / earnings per share over the last 12 months. A high P/E means investors pay a "
                   "lot for each euro of profit, usually because they expect fast growth. It is meaningless when the "
                   "company makes a loss.",
                   "A company earns EUR 10 per share each year and its share costs EUR 100. Its P/E is 100 / 10 = 10: "
                   "you pay 10 years of today's profit.",
                   "It helps compare how expensive a company is relative to its earnings - against its own past and "
                   "against similar companies.", "Different industries have very different normal P/E levels."),
    "market_cap": _e("Market capitalisation",
                     "How much the whole company costs on the stock market.",
                     "Market cap = share price x number of shares. Large caps (> $10B) are usually more stable; small "
                     "caps (< $2B) can move much more and are often less liquid.",
                     "1 billion shares at $50 each = a $50 billion company.",
                     "It shows the size of the company. A $2 share price says nothing about size or cheapness."),
    "free_cash_flow": _e("Free cash flow (FCF)",
                         "The cash a company has left after paying for its operations and investments.",
                         "FCF = cash from operations - capital expenditure. Profit can be shaped by accounting choices; "
                         "free cash flow is harder to dress up. Positive FCF can pay dividends, buy back shares or pay "
                         "off debt without borrowing.",
                         "A lemonade stand takes in EUR 1,000, spends EUR 700 running it and EUR 100 on a new fridge: "
                         "free cash flow is EUR 200.",
                         "Companies that burn cash may need to borrow or sell new shares (dilution) to survive."),
    "fcf_yield": _e("Free cash flow yield",
                    "How much free cash the company produces each year compared with its market price.",
                    "FCF yield = free cash flow / market cap. Like an interest rate the business 'pays' on its price.",
                    "A $10B company with $800M free cash flow has an 8% FCF yield.",
                    "A higher yield (with stable cash flow) usually means a cheaper stock."),
    "institutional_ownership": _e("Institutional ownership",
                                  "How much of a company is owned by big professional investors like funds and banks.",
                                  "Holders above 5% must file Schedule 13D (may seek influence - 'activist') or 13G "
                                  "(passive). Funds also file quarterly 13F reports, up to 45 days after quarter end, "
                                  "so this information is always somewhat delayed.",
                                  "If Vanguard reports owning 7.5% of a company in a 13G, it held that stake on the "
                                  "report date - it does not mean it is buying more today.",
                                  "Rising holdings can show growing professional interest, but they never prove future "
                                  "buying."),
    "dilution": _e("Dilution",
                   "When a company creates new shares, each existing share owns a smaller piece of the company.",
                   "Happens through share sales (offerings), convertible bonds, or employee stock awards. Visible as a "
                   "rising share count in SEC filings, or in S-1/S-3/424B filings.",
                   "A pizza cut into 8 slices is re-cut into 10: your one slice is now smaller.",
                   "Heavy dilution can push the share price down even when the business grows."),
    "drawdown": _e("Drawdown",
                   "How far something has fallen from its highest point.",
                   "Drawdown = (current value / previous peak) - 1. Maximum drawdown is the worst such fall over a "
                   "period. It measures how painful a strategy or stock has been.",
                   "An account grows from EUR 10,000 to EUR 12,000 and falls to EUR 9,000: the drawdown is 9,000 / "
                   "12,000 - 1 = -25%.",
                   "Large drawdowns are hard to recover from: after -50% you need +100% to get back."),
    "profit_factor": _e("Profit factor",
                        "Money made on winning trades divided by money lost on losing trades.",
                        "Above 1.0 a strategy made money overall (before or after costs, depending on the report). "
                        "It combines how often you win with how big wins and losses are.",
                        "Winners made EUR 1,500 in total and losers lost EUR 1,000: profit factor 1.5.",
                        "A high win rate can still lose money if losses are much bigger than wins - profit factor "
                        "catches that."),
    "expectancy": _e("Expectancy",
                     "The average result per trade, including the losers.",
                     "Expectancy = win rate x average win - loss rate x average loss. Often expressed in R (multiples "
                     "of the amount risked).",
                     "Win 40% of the time making 2R, lose 60% of the time losing 1R: 0.4 x 2 - 0.6 x 1 = +0.2R per trade.",
                     "Positive expectancy after costs is what makes a strategy worth trading - not the win rate."),
    "r_multiple": _e("R (risk multiple)",
                     "Results measured in units of what you risked on the trade.",
                     "1R = the distance from entry to stop-loss times the position size. A trade that gains twice the "
                     "risk is +2R; hitting the stop is -1R.",
                     "Buy at $100 with a stop at $95 (risk $5 = 1R). Selling at $110 is +2R.",
                     "It lets you compare trades of different sizes and prices fairly."),
    "volatility": _e("Volatility",
                     "How much and how quickly a price moves up and down.",
                     "Usually the standard deviation of returns, annualised. High volatility means bigger swings in "
                     "both directions and needs wider stops (therefore smaller positions).",
                     "A stock that moves 3% a day is far more volatile than one that moves 0.5% a day.",
                     "It determines position size, stop distance and how likely a gap through your stop is."),
    "earnings_guidance": _e("Earnings guidance",
                            "What the company itself expects its future sales and profits to be.",
                            "Management publishes ranges (e.g. next-quarter revenue) in earnings releases. Raising or "
                            "cutting guidance often moves the stock more than the quarter's actual results.",
                            "A company says it expects $1.0-1.1 billion of sales next quarter; later it raises this to "
                            "$1.2 billion.",
                            "It changes what investors expect - and prices move on changes in expectations. QTI cannot "
                            "read guidance automatically; it links the earnings release instead."),
    "bullish_divergence": _e("Bullish divergence",
                             "Price makes a new low but the momentum indicator does not - selling may be losing strength.",
                             "Compare two confirmed swing lows: price lower low, RSI or MACD higher low. It is an early "
                             "warning, not a buy signal; it often fails in strong downtrends.",
                             "A stock falls to $40, bounces, then falls to $38, but RSI was 25 at $40 and 32 at $38.",
                             "It can show a decline is tiring before price turns - but confirmation is still needed."),
    "rsi_divergence": _e("RSI divergence", "When price and RSI move in opposite directions at swing points.",
                         "Bullish: lower price low with a higher RSI low. Bearish: higher price high with a lower RSI high.",
                         "Price makes a higher high at $120 while RSI makes a lower high (70 then 62).",
                         "Momentum fading against the price trend is an early warning of a possible turn."),
    "value_trap": _e("Value trap",
                     "A stock that looks cheap but keeps getting cheaper because the business is getting worse.",
                     "Low multiples (P/E, P/B) or a big price drop can reflect real deterioration: falling sales, "
                     "losses, rising debt, dilution. QTI flags a potential value trap when fundamentals deteriorate "
                     "and the technical recovery is not confirmed.",
                     "A shop chain's share falls 70% and looks 'cheap', but stores keep closing and debt keeps rising.",
                     "A falling price alone never makes a stock undervalued."),
    "peg_ratio": _e("PEG ratio", "P/E adjusted for growth.",
                    "PEG = P/E / earnings growth rate (in %). Around 1 is often called 'fair'. QTI shows a trailing PEG "
                    "using last year's earnings growth because analyst forecasts are not in free official data.",
                    "P/E 30 with 30% earnings growth gives PEG 1.0; P/E 30 with 10% growth gives PEG 3.0.",
                    "A high P/E can be reasonable for a fast grower - PEG puts the two side by side."),
    "ev_ebitda": _e("EV/EBITDA", "Company value including debt, compared with its operating profit.",
                    "EV (enterprise value) = market cap + debt - cash. EBITDA = operating profit before interest, tax, "
                    "depreciation and amortisation. Useful to compare companies with different debt levels.",
                    "Market cap $8B, debt $3B, cash $1B -> EV $10B. EBITDA $1B -> EV/EBITDA 10.",
                    "It includes debt, which P/E ignores."),
    "price_to_sales": _e("Price-to-sales (P/S)", "Market value compared with yearly sales.",
                         "P/S = market cap / revenue over 12 months. Used when profits are negative or erratic.",
                         "A $5B company with $1B of sales trades at 5x sales.",
                         "Useful for young or temporarily unprofitable companies, but sales are not profit."),
    "debt_to_equity": _e("Debt-to-equity", "How much the company has borrowed compared with what owners have put in.",
                         "D/E = total debt / shareholders' equity. High leverage magnifies both good and bad years.",
                         "Debt $2B, equity $4B -> D/E 0.5.", "Highly indebted companies are riskier when business slows."),
    "vwap": _e("VWAP (volume-weighted average price)",
               "The average price paid for the stock today, weighted by how many shares traded at each price.",
               "Resets each session. Many professional traders use it as a fairness benchmark: price above VWAP means "
               "today's buyers are, on average, in profit.",
               "If most of today's shares traded around $50 and the price is now $51, price is above VWAP.",
               "Reclaiming VWAP after trading below it is a common intraday confirmation of buyer strength."),
    "rvol": _e("Relative volume (RVOL)", "How much more (or less) a stock is trading than usual.",
               "RVOL = volume / average volume. QTI's day-trading view compares volume up to the current time of day "
               "with the average up to the same time on previous days.",
               "A stock usually trades 1 million shares by 11:00; today it traded 2 million -> RVOL 2.0.",
               "Moves on high relative volume are more likely to be supported by real participation."),
    "bid_ask_spread": _e("Bid-ask spread", "The gap between the best price buyers offer and the best price sellers ask.",
                         "You buy at the ask and sell at the bid, so the spread is a hidden cost on every round trip. "
                         "Liquid large caps often have spreads of a cent; illiquid stocks can have wide spreads.",
                         "Bid $9.98, ask $10.02 -> spread 4 cents (0.4%). Buying and selling instantly loses that.",
                         "Wide spreads can wipe out small intraday gains. QTI cannot see live quotes and labels its "
                         "spread figure as an assumption."),
    "slippage": _e("Slippage", "The difference between the price you expected and the price you actually got.",
                   "Caused by the spread, fast markets and order size relative to available volume.",
                   "You click buy at $50.00 but the order fills at $50.04: 4 cents of slippage.",
                   "It is a real cost; QTI includes estimated slippage in every simulated trade and backtest."),
    "order_book": _e("Order book (Level 2)", "The list of waiting buy and sell orders at each price.",
                     "Shows visible size at each price level. Orders can be cancelled instantly, so visible size does not "
                     "prove genuine intent. Requires Level-2 data, which QTI's free sources do not provide.",
                     "1,000 shares offered at $10.05 and 5,000 at $10.10.",
                     "Useful context for very short-term trading, but easy to misread."),
    "market_regime": _e("Market regime", "The current 'mood' of the overall market: rising, falling, sideways, calm or wild.",
                        "QTI classifies BULL, BEAR, SIDEWAYS, HIGH VOLATILITY, LOW VOLATILITY or TRANSITION from the "
                        "S&P 500 and Nasdaq trends, VIX, realised volatility and breadth.",
                        "S&P 500 above its rising 50-day average, which is above the 200-day: a bull regime.",
                        "Strategies behave differently in different regimes; buying breakouts in a bear market fails "
                        "more often."),
    "adx": _e("ADX (trend strength)", "A number showing how strong a trend is - not its direction.",
              "Average Directional Index, 0-100. Below 20 usually means no real trend (sideways); above 25 a clear trend.",
              "ADX 11 while price drifts: no trend. ADX 30 during a steady climb: strong trend.",
              "Trend-following entries in trendless markets get stopped out often - one of the agent's past mistakes."),
    "form_4": _e("SEC Form 4 (insider trade)", "A filing showing that a company insider bought or sold shares.",
                 "Officers, directors and 10% owners must file within 2 business days. Code P = open-market purchase, "
                 "S = sale, A = award, M = option exercise, F = shares withheld for tax.",
                 "A CEO's Form 4 shows code P, 10,000 shares at $25: she bought $250,000 of stock with her own money.",
                 "Open-market purchases by insiders are among the more informative public signals; sales happen for "
                 "many personal reasons."),
    "rule_10b5_1": _e("Rule 10b5-1 trading plan", "A pre-scheduled plan for an insider to buy or sell shares.",
                      "Set up in advance, so trades under it carry little information about the insider's current view.",
                      "An executive set up a plan in January to sell 2,000 shares every month.",
                      "QTI does not treat 10b5-1 sales as discretionary selling decisions."),
    "schedule_13d_13g": _e("Schedule 13D / 13G", "Filings showing an investor owns more than 5% of a company.",
                           "13G: passive holders (index funds). 13D: holders who may try to influence the company "
                           "(activists). Amendments show changes in the stake over time.",
                           "An activist fund files a 13D showing 6.2% ownership and plans to push for a sale of a division.",
                           "Shows who the big owners are; a 13D can be a catalyst."),
    "material_agreement": _e("Material definitive agreement (8-K Item 1.01)",
                             "A binding contract the company itself considers important enough to report.",
                             "SEC rules require an 8-K within four business days. Unlike many press releases, it is "
                             "binding and company-deemed material. Non-binding memoranda of understanding do not qualify.",
                             "A chipmaker files an 8-K Item 1.01 for a 5-year supply agreement with a car maker.",
                             "Separates real, binding deals from promotional partnership announcements."),
    "walk_forward": _e("Walk-forward testing", "Testing a strategy on data it has never seen, step by step through time.",
                       "Rules are chosen on an earlier period and tested on the next period, then the window moves on. "
                       "Results from the unseen periods are 'out-of-sample'.",
                       "Choose settings using 2017-2020, test on 2021; choose using 2018-2021, test on 2022; and so on.",
                       "It protects against fooling yourself with rules that only fit the past."),
    "out_of_sample": _e("Out-of-sample / hold-out", "Data that was not used to design the rules.",
                        "Only performance on unseen data says anything about the future. QTI accepts rule changes only "
                        "if they improve the hold-out period.",
                        "The decision engine was designed before 2023 and judged on 2023-2026.",
                        "Results on the data used to design the rules are almost always too optimistic."),
    "survivorship_bias": _e("Survivorship bias", "Only looking at the winners that survived, which makes results look too good.",
                            "Backtests on today's listed companies miss the companies that went bankrupt or were delisted.",
                            "Testing on today's S&P 500 members ignores the companies that were removed after collapsing.",
                            "Absolute backtest returns are flattered; comparisons between rule sets are more reliable."),
    "confidence_interval": _e("Confidence interval", "A range that probably contains the true value, given limited data.",
                              "A 95% interval of 38-44% means: with this much data, the true success rate is very likely "
                              "between 38% and 44%. Fewer observations give wider intervals.",
                              "1,600 trades with 41% winners -> interval about 39-44%. 20 trades -> about 22-64%.",
                              "It shows how much to trust a percentage. QTI shows no probability at all without enough data."),
    "setup_quality": _e("Setup quality score", "How complete a trading setup is, from 0 to 100.",
                        "Counts how many independent conditions (trend, location, momentum, volume, liquidity, market, "
                        "events, risk/reward) are satisfied. It is NOT the chance of making money.",
                        "8 of 10 conditions satisfied -> quality 80, still 'waiting' until the missing two confirm.",
                        "Keeps 'interesting', 'developing' and 'confirmed' clearly apart."),
    "opening_range": _e("Opening range breakout", "Trading a move beyond the high or low of the first minutes of the session.",
                        "QTI uses the first 30 minutes (six 5-minute bars). A break above the range high with volume can "
                        "start an intraday trend; false breaks are common.",
                        "The first 30 minutes trade between $100 and $101; price then rises through $101 on heavy volume.",
                        "A widely used intraday reference level."),
    "multi_timeframe": _e("Multi-timeframe analysis", "Checking whether short-term and long-term charts agree.",
                          "QTI compares 1m to daily (day trading) or daily/weekly/monthly (investing). Agreement raises "
                          "confidence; conflict lowers it.",
                          "The 5-minute chart is rising but the daily chart is in a strong downtrend: a conflict.",
                          "Short-term signals against the bigger trend fail more often."),
    "support_resistance": _e("Support and resistance", "Price areas where buying (support) or selling (resistance) appeared before.",
                             "QTI derives them from confirmed swing lows and highs. They are zones, not exact lines.",
                             "A stock bounced three times near $50: $50 is support.",
                             "They define logical places for stops and targets."),
    "bear_market": _e("Bear market", "A period when the broad market keeps falling.",
                      "Commonly a 20% fall from the peak; QTI uses moving-average structure (price below a falling "
                      "50-day below the 200-day).", "The S&P 500 falls from 5,000 to 3,800 over months.",
                      "Most stocks fall with the market; bullish trades need much stronger evidence."),
}

ALIASES = {"p/e": "pe_ratio", "pe": "pe_ratio", "market_capitalization": "market_cap", "fcf": "free_cash_flow",
           "max_drawdown": "drawdown", "guidance": "earnings_guidance", "spread": "bid_ask_spread",
           "level2": "order_book", "regime": "market_regime", "13d": "schedule_13d_13g", "13g": "schedule_13d_13g",
           "insider": "form_4", "8k_101": "material_agreement", "holdout": "out_of_sample", "peg": "peg_ratio",
           "fair_value_gap_edu": "fvg"}

# Extra beginner fields for existing entries (merged, existing text kept).
EXTRA_FIELDS: dict[str, dict[str, str]] = {
    "liquidity": {"example": "Apple trades billions of dollars a day: you can buy or sell instantly at almost the "
                             "quoted price. A tiny company trading $50,000 a day may move several percent on your order.",
                  "detailed": "How easily you can buy or sell without moving the price. Measured by daily dollar volume, "
                              "the bid-ask spread and order-book depth."},
    "fvg": {"example": "Candle 1 high $100, candle 3 low $103: the $100-103 area was skipped in a rush of buying - a fair "
                       "value gap that price often revisits.",
            "detailed": "A three-candle imbalance where the middle candle moved so fast that the wicks of candles 1 and 3 "
                        "do not overlap."},
    "rsi": {"example": "After ten mostly-down days RSI reads 28 (oversold zone); after a strong rally it reads 74.",
            "detailed": "Relative Strength Index (0-100) compares the size of recent up-moves with recent down-moves. "
                        "70/30 are zones, not buy/sell signals."},
    "atr": {"example": "ATR $2 on a $100 stock: it typically moves about $2 (2%) a day.",
            "detailed": "Average True Range: the average daily range including gaps. Used to size stops."},
    "stop_loss": {"example": "Buy at $50, stop at $47: if price falls to $47 the simulated position is closed, limiting "
                             "the loss to $3 per share.",
                  "detailed": "A pre-set exit that limits the loss if the trade idea is wrong."},
    "risk_reward": {"example": "Risk $2 to the stop for a possible $5 gain to the target: reward/risk 2.5.",
                    "detailed": "Potential gain to the target divided by potential loss to the stop."},
    "vix": {"example": "VIX 15 = calm market; VIX 35 = fear and big daily swings.",
            "detailed": "The market's expected S&P 500 volatility over the next 30 days, from option prices."},
}
