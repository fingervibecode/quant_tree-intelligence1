"""Explanations for patterns, liquidity layers, valuation metrics, VIX signals and the opportunity score.

Each entry: title, simple, professional, how (how QTI calculates it), why (why it matters), limits (limitations)."""

from __future__ import annotations

E = dict[str, str]


def _e(title: str, simple: str, professional: str, how: str, why: str, limits: str) -> E:
    return {"title": title, "simple": simple, "professional": professional, "how": how, "why": why, "limits": limits}


CANDLE_LIMITS = ("Single- or few-candle patterns are weak signals on their own; they matter most at support/resistance "
                 "and when the next candle confirms them. On live intraday data the latest candle may still be forming.")
CHART_LIMITS = ("Geometric patterns are probabilistic and frequently fail; QTI uses confirmed swing pivots only, so "
                "the most recent bars cannot yet be pivots. Measured objectives are conventions, not forecasts.")

EXT: dict[str, E] = {
    # ---------------- candlesticks
    "bullish_engulfing": _e("Bullish Engulfing", "After a decline, a green candle whose body completely covers the "
                            "previous red candle's body: buyers took control for the day.",
                            "Two-bar reversal: bar 2 opens at/below bar 1's close and closes at/above bar 1's open, with "
                            "a larger body, after a downswing.",
                            "Prior 5-bar move < -0.5 ATR; previous candle bearish; current open <= previous close and "
                            "close >= previous open; current body larger. Confirmed when a later close exceeds the "
                            "pattern high.", "Shows a shift from selling to buying pressure at the end of a decline.",
                            CANDLE_LIMITS),
    "bearish_engulfing": _e("Bearish Engulfing", "After a rise, a red candle whose body completely covers the previous "
                            "green candle's body: sellers took control.", "Mirror of the bullish engulfing after an "
                            "upswing.", "Prior 5-bar move > +0.5 ATR; previous candle bullish; current open >= previous "
                            "close and close <= previous open with a larger body. Confirmed by a later close below the "
                            "pattern low.", "Signals possible exhaustion of buyers after an advance.", CANDLE_LIMITS),
    "hammer": _e("Hammer", "After a fall, a candle with a long lower wick and a small body near the top: sellers pushed "
                  "price down but buyers pushed it back.", "Lower shadow >= 2x body, tiny upper shadow, after a decline.",
                  "Prior move < -0.5 ATR; lower wick >= 2x body; upper wick <= max(25% of body, 10% of range); range >= "
                  "0.3 ATR.", "Rejection of lower prices can mark a short-term low.", CANDLE_LIMITS),
    "inverted_hammer": _e("Inverted Hammer", "After a fall, a candle with a long upper wick and a small body near the "
                          "bottom: buyers tried to push higher.", "Upper shadow >= 2x body after a decline; weaker than a "
                          "hammer and needs confirmation.", "Prior move < -0.5 ATR; upper wick >= 2x body; small lower "
                          "wick.", "An early hint that selling pressure is fading.", CANDLE_LIMITS),
    "shooting_star": _e("Shooting Star", "After a rise, a candle with a long upper wick and a small body near the low: "
                        "higher prices were rejected.", "Upper shadow >= 2x body after an advance.", "Prior move > +0.5 "
                        "ATR; upper wick >= 2x body; small lower wick.", "Rejection of higher prices can mark a "
                        "short-term top.", CANDLE_LIMITS),
    "morning_star": _e("Morning Star", "Three candles: a big red one, a small indecisive one, then a strong green one: "
                       "a classic turn from selling to buying.", "Three-bar bottom reversal with a small middle body and "
                       "a third close above the first body's midpoint.", "Decline before bar 1; bar 1 bearish with body >= "
                       "0.6 ATR; middle body <= 35% of bar 1; bar 3 bullish closing above bar 1's midpoint.",
                       "A more complete reversal signal than one-candle patterns.", CANDLE_LIMITS),
    "evening_star": _e("Evening Star", "Three candles: a big green one, a small indecisive one, then a strong red one.",
                       "Three-bar top reversal; mirror of the morning star.", "Advance before bar 1; bar 1 bullish (body >= "
                       "0.6 ATR); small middle body; bar 3 bearish closing below bar 1's midpoint.",
                       "Signals buyers losing control after an advance.", CANDLE_LIMITS),
    "doji": _e("Doji", "A candle that opened and closed at almost the same price: buyers and sellers were balanced.",
               "Body <= 10% of the bar's range.", "Body <= 10% of range and range >= 0.5 ATR (tiny bars ignored).",
               "Indecision after a strong move can precede a pause or reversal.", "A doji alone has no direction; "
               "it needs the next candle's close. " + CANDLE_LIMITS),
    "piercing_line": _e("Piercing Line", "After a big red candle, price opens lower but closes more than halfway up "
                        "the red candle: buyers fought back.", "Bar 2 opens below bar 1's close and closes above bar 1's "
                        "body midpoint but below its open.", "Decline; bar 1 bearish with body >= 0.6 ATR; bar 2 opens "
                        "below bar 1's close and closes between its midpoint and open.", "A two-bar bullish reversal "
                        "hint, weaker than an engulfing.", CANDLE_LIMITS),
    "dark_cloud_cover": _e("Dark Cloud Cover", "After a big green candle, price opens higher but closes more than "
                           "halfway down: sellers fought back.", "Mirror of the piercing line.", "Advance; bar 1 bullish "
                           "with body >= 0.6 ATR; bar 2 opens above bar 1's close and closes between its open and "
                           "midpoint.", "A two-bar bearish reversal hint.", CANDLE_LIMITS),
    "three_white_soldiers": _e("Three White Soldiers", "Three strong green candles in a row, each closing higher and "
                               "near its high.", "Three bullish bars with substantial bodies, opens inside the prior "
                               "body and small upper wicks.", "Each body >= 0.5 ATR; each upper wick <= 35% of the body; "
                               "higher closes; each open inside the prior body.", "Shows persistent buying.",
                               "Can also mean the move is already extended. " + CANDLE_LIMITS),
    "three_black_crows": _e("Three Black Crows", "Three strong red candles in a row, each closing lower and near its "
                            "low.", "Mirror of three white soldiers.", "Each body >= 0.5 ATR; small lower wicks; lower "
                            "closes; opens inside the prior body.", "Shows persistent selling.", CANDLE_LIMITS),
    # ---------------- chart patterns
    "head_and_shoulders": _e("Head and Shoulders", "Three peaks where the middle one is the highest. If price breaks "
                             "the 'neckline' under them, the uptrend may be over.", "Bearish reversal: LS < H > RS with "
                             "similar shoulders; confirmation on a close through the neckline drawn through the two "
                             "troughs.", "Five alternating confirmed pivots; head exceeds both shoulders by > 0.5x "
                             "tolerance (0.75 ATR); shoulders within 1.5x tolerance; prior uptrend; neckline line "
                             "through both troughs; objective = neckline - head height.", "One of the most-watched "
                             "reversal patterns; its neckline is a key level.", CHART_LIMITS),
    "inverse_head_and_shoulders": _e("Inverse Head and Shoulders", "Three dips where the middle one is the lowest; a "
                                     "break above the neckline can mark the end of a downtrend.", "Bullish mirror of the "
                                     "head and shoulders.", "As head and shoulders, mirrored, after a downtrend.",
                                     "A widely followed bottoming pattern.", CHART_LIMITS),
    "double_top": _e("Double Top", "Price hits about the same high twice and fails: the 'M' shape. A drop below the "
                     "dip between the peaks confirms it.", "Two swing highs within tolerance after an uptrend, separated "
                     "by a trough at least 1.5 ATR deep; confirmed on a close below that trough (neckline).",
                     "Peaks within 0.75 ATR, trough >= 1.5 ATR below, >= 5 bars apart, prior rise > 0.5 ATR over 20 bars.",
                     "Repeated failure at one level shows supply there.", CHART_LIMITS),
    "double_bottom": _e("Double Bottom", "Price hits about the same low twice and holds: the 'W' shape. A rise above "
                        "the peak between them confirms it.", "Mirror of the double top.", "Troughs within 0.75 ATR, "
                        "peak >= 1.5 ATR above, after a decline; confirmed on a close above the peak.",
                        "Repeated defense of one level shows demand there.", CHART_LIMITS),
    "triple_top": _e("Triple Top", "Three failed attempts at about the same high.", "Three swing highs within "
                     "tolerance with a neckline at the lowest trough.", "As double top with three peaks (tolerance x1.3).",
                     "A stronger version of the double top when confirmed.", CHART_LIMITS),
    "triple_bottom": _e("Triple Bottom", "Three successful defenses of about the same low.", "Mirror of the triple "
                        "top.", "As double bottom with three troughs.", "A stronger version of the double bottom when "
                        "confirmed.", CHART_LIMITS),
    "ascending_triangle": _e("Ascending Triangle", "Flat highs and rising lows: buyers keep stepping in higher, "
                             "pressing against a ceiling.", "Horizontal resistance with an upward-sloping support line; "
                             "usually resolves upward.", "Lines fitted through >= 2 swing highs and >= 2 lows over >= 12 "
                             "bars; upper drift within 0.6x tolerance, lower drift > tolerance; every pivot near its line.",
                             "Rising demand against fixed supply often precedes an upside breakout.", CHART_LIMITS),
    "descending_triangle": _e("Descending Triangle", "Flat lows and falling highs: sellers keep pressing a floor.",
                              "Horizontal support with a downward-sloping resistance line; usually resolves downward.",
                              "As ascending triangle, mirrored.", "Often precedes a breakdown through support.",
                              CHART_LIMITS),
    "symmetrical_triangle": _e("Symmetrical Triangle", "Highs get lower and lows get higher: the price is being "
                               "squeezed until it breaks out.", "Converging trendlines; direction is usually the prior "
                               "trend's but either break is possible.", "Upper line falling and lower line rising, each by "
                               "more than 0.6x tolerance.", "Volatility contraction before expansion.", CHART_LIMITS),
    "bull_flag": _e("Bull Flag", "A sharp rise (the pole) followed by a short, shallow pause (the flag): the rise may "
                    "continue.", "Continuation pattern: impulse of >= 3 ATR, then a 4-20 bar consolidation retracing <= "
                    "50% that drifts sideways/down.", "Pole >= 3 ATR in 4-15 bars; flag range <= 60% of the pole; "
                    "retracement <= 50%; confirmed on a close above the flag high; objective = flag high + pole.",
                    "Pauses after strong moves often resolve in the move's direction.", CHART_LIMITS),
    "bear_flag": _e("Bear Flag", "A sharp fall followed by a short, shallow bounce: the fall may continue.",
                    "Mirror of the bull flag.", "As bull flag, mirrored.", "Weak bounces after strong declines often "
                    "fail.", CHART_LIMITS),
    "rising_wedge": _e("Rising Wedge", "Price rises, but each push higher is smaller: momentum is fading.",
                       "Both lines rise and converge (lows rising faster); usually resolves downward.",
                       "Both drifts > 0.6x tolerance, lower drift exceeds upper by 0.3x tolerance, width shrinks > 15%.",
                       "Signals tiring buyers.", CHART_LIMITS),
    "falling_wedge": _e("Falling Wedge", "Price falls, but each push lower is smaller: selling is fading.",
                        "Both lines fall and converge (highs falling faster); usually resolves upward.",
                        "Mirror of the rising wedge.", "Signals tiring sellers.", CHART_LIMITS),
    "bullish_rectangle": _e("Bullish Rectangle", "A sideways range after a rise: a pause that often continues upward.",
                            "Flat support and resistance after an uptrend.", "Both lines flat (drift within 0.6x "
                            "tolerance) and a prior rise > 1 ATR over 20 bars.", "A range breakout in the trend "
                            "direction is a continuation signal.", CHART_LIMITS),
    "bearish_rectangle": _e("Bearish Rectangle", "A sideways range after a fall: a pause that often continues downward.",
                            "Flat support and resistance after a downtrend.", "As bullish rectangle after a prior fall.",
                            "A breakdown continues the downtrend.", CHART_LIMITS),
    "cup_and_handle": _e("Cup and Handle", "A rounded 'U' base followed by a small dip (the handle); a break above the "
                         "rim can start a new advance.", "Rounded base 8-50% deep with similar rims, then a shallow "
                         "handle (<= 50% of the cup depth); confirmed on a close above the right rim.",
                         "Rims within 5% (or 1 ATR); bottom in the middle 50% of the cup; >= 20% of bars in its lower "
                         "third (rejects V-shapes); minimum 15 bars on daily data.", "A classic base-breakout setup.",
                         CHART_LIMITS),
    "chart_pattern": _e("Chart patterns", "Shapes formed by swing highs and lows that traders watch for breakouts.",
                        "Detected mechanically from confirmed pivots with ATR tolerances and line fits.",
                        "See the individual pattern for its exact rules.", "They define levels where many traders act.",
                        CHART_LIMITS),
    # ---------------- structure
    "trend_reversal": _e("Trend Reversal", "The trend changed direction: first an early warning (CHOCH), then a "
                         "confirmation (BOS) the other way.", "CHOCH followed by BOS in the same direction.",
                         "Sequence of structure breaks on closes beyond confirmed swing points.",
                         "Separates a real reversal from a one-off break.", "Lagging by design: it confirms after part of "
                         "the move has happened."),
    "consolidation": _e("Consolidation", "Price is moving sideways in a tight range and daily swings are shrinking.",
                        "Range of the last 20 bars <= 4x the earlier ATR with ATR contracted below 85% of its earlier "
                        "level.", "20-bar high/low and ATR(14) vs the average ATR of the preceding bars.",
                        "Quiet periods often end with a larger move.", "It does not say which way the break will go."),
    "breakout": _e("Breakout", "Price closed outside its recent range. Higher volume makes it more convincing.",
                   "Close beyond the prior 20-bar high/low by > 0.1 ATR; confirmed by >= 1.3x average volume.",
                   "Compares each of the last 8 closes with the preceding 20-bar range.",
                   "Breakouts start many trends.", "Many breakouts fail; watch for a close back inside the range."),
    "false_breakout": _e("False Breakout", "Price broke out of its range but quickly closed back inside: the break "
                         "trapped traders.", "A close beyond the 20-bar range followed within 3 bars by a close back "
                         "inside.", "Same range logic as the breakout, plus the close-back check.",
                         "Failed breaks often move sharply the other way.", "Needs follow-through to matter."),
    "lh_ll": _e("Lower highs / lower lows", "Each peak and each dip is lower than the last: the price is falling in steps.",
                "Bearish swing structure.", "Compares the last two confirmed swing highs and lows.",
                "Defines a downtrend objectively.", "Changes only after new pivots are confirmed (lag)."),
    # ---------------- liquidity
    "buy_side_liquidity": _e("Buy-side liquidity (BSL)", "Above obvious highs, many traders have buy-stops (to exit "
                             "shorts or join breakouts). Price is often drawn to these levels.",
                             "Resting buy-stop orders assumed above swing highs, equal highs and prior-period highs.",
                             "Zones start at the level and extend 0.12 ATR above it; strength 0-100 from the level type, "
                             "touches, volume at the pivot and confluence; status from whether later bars traded through.",
                             "Sweeps of buy-side liquidity often precede reversals; acceptance above it often continues "
                             "the move.", "Estimated from price only: QTI cannot see real orders or the order book."),
    "sell_side_liquidity": _e("Sell-side liquidity (SSL)", "Below obvious lows, many traders have sell-stops. Price "
                              "is often drawn to these levels.", "Resting sell-stop orders assumed below swing lows, "
                              "equal lows and prior-period lows.", "Mirror of buy-side liquidity.",
                              "Sweeps of sell-side liquidity often precede bounces.",
                              "Estimated from price only: QTI cannot see real orders or the order book."),
    "equal_highs": _e("Equal highs / equal lows", "Two or more peaks (or dips) at nearly the same price: a level that "
                      "almost everyone sees, so stops tend to collect just beyond it.", "Swing pivots within "
                      "max(0.15 ATR, 0.08% of price) of each other.", "Pairwise comparison of the last 25 swing highs and "
                      "lows.", "Equal levels are classic liquidity targets.", "Estimated; not order data."),
    "pdh_pdl": _e("Previous day high / low", "Yesterday's highest and lowest prices, levels many traders mark.",
                  "Extremes of the previous New York session date.", "Grouped by America/New_York trading date from the "
                  "chart's own bars.", "Common intraday reference and liquidity levels.",
                  "On daily bars the 'previous day' is simply the prior bar."),
    "pwh_pwl": _e("Previous week high / low", "Last week's highest and lowest prices.", "Extremes of the previous "
                  "Monday-Friday week.", "Grouped by New York calendar week (W-FRI).", "Widely watched swing-trading "
                  "levels.", "Needs at least two weeks of bars on the chart."),
    "liquidity_sweep": _e("Liquidity sweep", "Price poked through an obvious high or low and then closed back: stops "
                          "were triggered, but the move did not hold.", "Trade-through of a level with a close back "
                          "on the original side (a stop run).", "First bar after the level formed whose high (low) "
                          "exceeded it; 'swept' if that bar closed back inside, 'broken' if it closed beyond.",
                          "Sweeps often mark short-term turning points.", "Based on bar closes; intrabar details are "
                          "not visible."),
    "stop_cluster": _e("Possible stop cluster", "A place where stop orders are likely to be concentrated, shown only "
                       "where there is evidence (several equal touches or coincidence with yesterday's/last week's "
                       "extreme).", "Equal highs/lows with >= 3 touches or confluence with the previous day/week "
                       "extreme.", "Derived from the equal-level and prior-period layers.", "Highly visible levels "
                       "attract stop-hunting moves.", "An inference: actual stops are not observable."),
    "liquidity_target": _e("Where is price most likely to seek liquidity?", "The untapped liquidity levels that are "
                           "strongest and closest, adjusted for the current trend.", "Ranking = strength x trend "
                           "alignment (1.15) / (1 + 0.35 x distance in ATR).", "Applied to untapped zones above and "
                           "below the price.", "Gives you the levels that matter most for targets and stops.",
                           "A transparent heuristic, not a probability; no order data."),
    # ---------------- valuation
    "valuation_gauge": _e("Relative valuation gauge (0-100)", "0 means the stock is as cheap as it has been versus "
                          "its own history, 100 as expensive. It uses earnings, sales, book value, cash flow - never "
                          "just the share price.", "Weighted mean of the percentile ranks of current multiples within "
                          "their own monthly history (FCF yield inverted).", "Monthly point-in-time history built from "
                          "SEC filings as first filed (no look-ahead) and split-adjusted prices; weights P/E 1, "
                          "EV/EBITDA 1, P/S 0.8, FCF yield 0.8, P/B 0.5; labels at 20/40/60/80.",
                          "Shows whether you are paying more or less than usual for the same business.",
                          "History is not destiny: a business can deserve a re-rating. Needs >= 24 months per metric; "
                          "forward estimates are not available."),
    "valuation_pe": _e("Price / Earnings (TTM)", "How many years of current profits you pay for the company.",
                       "Market cap / trailing-12-month net income.", "Shown only when TTM earnings are positive; history "
                       "is month-end, point in time.", "The most common earnings multiple.", "Distorted by one-off "
                       "items and cyclical earnings; meaningless with losses."),
    "valuation_ps": _e("Price / Sales (TTM)", "How much you pay for each dollar of yearly revenue.", "Market cap / TTM "
                       "revenue.", "TTM revenue from quarterly and year-to-date SEC facts.", "Works even when the "
                       "company is not profitable.", "Ignores margins: a low-margin business deserves a lower P/S."),
    "valuation_pb": _e("Price / Book", "How much you pay relative to the accounting value of the company's equity.",
                       "Market cap / stockholders' equity.", "Latest reported equity as of each date.", "Most useful for "
                       "banks and asset-heavy firms.", "Buybacks and intangibles make it less useful for tech firms."),
    "valuation_ev_ebitda": _e("EV / EBITDA (TTM)", "Company value including debt, relative to its operating cash "
                              "earnings.", "(Market cap + debt - cash) / (TTM operating income + TTM depreciation & "
                              "amortization).", "Debt and cash from the latest balance sheet as of each date.",
                              "Compares companies with different debt levels.", "EBITDA ignores capital spending and is "
                              "approximated from reported lines."),
    "valuation_fcf_yield": _e("Free cash flow yield", "The cash the business generated in a year as a percentage of "
                              "its market value. Higher means cheaper.", "(TTM operating cash flow - TTM capex) / market "
                              "cap.", "Cash-flow lines are often reported year-to-date; QTI derives the quarters.",
                              "Cash is harder to manipulate than earnings.", "Lumpy capex can swing it."),
    "forward_pe": _e("Forward P/E", "Price relative to analysts' forecast earnings.", "Price / consensus next-year EPS.",
                     "Not calculated: consensus estimates are not in SEC filings.", "Captures expected growth.",
                     "Requires a licensed data provider; QTI shows it as unavailable instead of guessing."),
    # ---------------- VIX / market
    "vix_buy_environment": _e("Is this a good time to buy?", "Combines the VIX with its direction and speed, the S&P "
                              "500 trend, breadth and sentiment into one reading of the buying environment.",
                              "Additive points per signal mapped to five environments and a strategy.",
                              "VIX level (+0.75 to -1.5), direction (+/-1), speed of change, term structure, S&P 500 vs "
                              "50/200-day averages, sell-off context, RSP/SPY breadth, % of scanned stocks above the "
                              "50-day average, headline tone.", "A low VIX is not automatically a buy and a high VIX not "
                              "automatically a sell - context decides.", "Rules-based, not a forecast; breadth from the "
                              "scanner is a sample of stocks."),
    "breadth": _e("Market breadth", "How many stocks take part in a move. Healthy rallies are broad.",
                  "Equal-weight vs cap-weight S&P 500 (RSP/SPY) and the share of scanned stocks above their 50-day "
                  "average.", "RSP/SPY 20-day relative change; scanner snapshots from the last 4 days.",
                  "Narrow rallies are more fragile.", "The scanner sample is not the whole market."),
    "sentiment": _e("News sentiment", "The average tone of recent market headlines.", "VADER lexicon + finance terms on "
                    "headlines tagged as global markets.", "Average over 72 hours; shown only with >= 10 headlines.",
                    "Extreme mood can confirm or warn.", "Lexicon tone is crude and not a price signal."),
    "sma": _e("Moving averages", "The average closing price over the last 20, 50 or 200 days; price above a rising "
              "average is a sign of an uptrend.", "Simple moving averages of daily closes.", "Computed from stored daily "
              "bars.", "Widely used trend filters.", "Lagging by construction."),
    # ---------------- opportunity score
    "opportunity_score": _e("AI Opportunity Score (0-100)", "One number summarizing how attractive the setup looks "
                            "right now across chart, valuation, fundamentals, news, risk/reward and the market. It is not "
                            "a chance of making money.", "Weighted blend of component scores; missing inputs are dropped "
                            "and weights renormalized.", "Weights: technical 18, risk/reward 15, valuation 15, market 12, "
                            "momentum 10, fundamentals 10, news 8, volume 7. Extended moves (RSI > 75, > 3 ATR above the "
                            "20-day average, +25% in 20 days) subtract 8 each (max 16).", "Ranks opportunities "
                            "consistently and shows exactly why.", "A rules-based heuristic, not a probability of profit; "
                            "inputs are delayed daily data."),
    "opportunity_class": _e("Recommendation class", "Strong / moderate / neutral / potentially overvalued / high-risk / "
                            "avoid for now.", "Rules on the score, valuation gauge, risk flags, risk/reward and trend.",
                            "Avoid: score < 45 or below the 200-day average with a bearish chart. Potentially "
                            "overvalued: valuation gauge >= 80 and score < 78. High-risk: score >= 55 with risk flags. "
                            "Strong: score >= 70, >= 2R and not extended. Moderate: score >= 58.",
                            "Turns the numbers into a plain-language reading.", "Not investment advice; nothing is "
                            "bought automatically."),
    "score_technical": _e("Technical setup score", "How healthy the chart looks: patterns, structure and moving "
                          "averages.", "50% pattern interpretation, 50% moving-average alignment, +8 for a pullback to "
                          "the 20-day average in an uptrend.", "Pattern sub-score = 50 + 50 x net pattern weight.",
                          "Rewards good entries, not chasing.", "Daily bars only."),
    "score_momentum": _e("Momentum score", "How strongly the price has been rising over weeks and months.",
                         "Momentum factor of the rules score (20/60-day returns).", "From stored daily bars.",
                         "Trends tend to persist in the medium term.", "Momentum alone is not a reason to buy."),
    "score_valuation": _e("Valuation score", "Cheaper versus its own history scores higher.", "100 - valuation gauge.",
                          "See the relative valuation gauge.", "Price paid matters for long-term returns.",
                          "Unavailable for ETFs and companies without SEC data."),
    "score_fundamentals": _e("Fundamentals score", "Growth, profitability and cash generation from official filings.",
                             "Average of revenue-growth, net-margin and free-cash-flow sub-scores.", "SEC XBRL TTM figures.",
                             "Quality businesses recover better from mistakes.", "Backward-looking."),
    "score_volume": _e("Volume confirmation score", "Whether trading volume supports the move.", "Volume factor of the "
                       "rules score (relative volume vs direction).", "Relative volume vs the 20-day average.",
                       "Moves on heavy volume are more reliable.", "Single-day volume is noisy."),
    "score_news": _e("News & catalysts score", "The tone and amount of recent company headlines.", "50 + 60 x average "
                     "tone + up to 10 for coverage; needs >= 2 headlines.", "Lexicon tone of ingested headlines.",
                     "News drives short-term moves.", "Tone is not a price signal; coverage depends on the feeds."),
    "score_risk_reward": _e("Risk / reward score", "How much you could gain to the first target compared with what you "
                            "risk to the stop.", "20 + 22 x R (capped at 3.5R); -15 if the stop is > 12% away.",
                            "Targets/stops from support, resistance and ATR.", "Good trades risk little to make more.",
                            "Targets are estimates, not forecasts."),
    "score_market": _e("Market conditions score", "How supportive the overall market is.", "50 + 12.5 x the VIX "
                       "buy-environment net score.", "See 'Is this a good time to buy?'.", "Most stocks follow the "
                       "market.", "Rules-based reading of current conditions."),
    "entry_zone": _e("Entry area", "A price range where buying keeps the distance to the stop small.", "From the "
                     "nearest support down to 0.75 ATR below the last close, up to the last close.", "Uses swing-based "
                     "support and ATR(14).", "Entering near support improves risk/reward.", "Price may never pull back "
                     "into it."),
    "catalyst": _e("Catalyst", "An upcoming event that could move the stock, such as earnings.", "Finnhub earnings "
                   "calendar when configured; otherwise an estimate from the SEC 10-Q/10-K filing cadence (~91 days).",
                   "The estimate is labeled as such.", "Events can move a stock sharply either way.",
                   "Estimated dates are not announced dates."),
    "risk": _e("Risks", "What could make this idea fail.", "Bearish patterns, risk flags (volatility, market "
               "environment, poor risk/reward) and fundamental risks.", "Collected from all analysis modules.",
               "Knowing the failure modes is half of risk management.", "Not exhaustive."),
}
ALIASES = {"pdh": "pdh_pdl", "pdl": "pdh_pdl", "pwh": "pwh_pwl", "pwl": "pwh_pwl", "equal_lows": "equal_highs",
           "swing_high": "buy_side_liquidity", "swing_low": "sell_side_liquidity", "buy_side_sweep": "liquidity_sweep",
           "sell_side_sweep": "liquidity_sweep", "valuation_pe_ttm": "valuation_pe", "valuation_ps_ttm": "valuation_ps"}

# how / why / limits for core entries defined in assistant.GLOSSARY
CORE_DETAILS: dict[str, dict[str, str]] = {
    "bos": {"how": "A close beyond the most recent confirmed swing high (low) in the direction of the current structure. "
                   "Swings are confirmed only k bars after they form.",
            "why": "Confirms that the trend is continuing.", "limits": "Lagging; whipsaws in ranges."},
    "choch": {"how": "The first close beyond a confirmed swing against the prevailing structure.",
              "why": "The earliest objective sign that a trend may be turning.",
              "limits": "Frequently false on its own; needs a BOS in the new direction."},
    "hh_hl": {"how": "Compares the last two confirmed swing highs and the last two confirmed swing lows.",
              "why": "An objective definition of trend direction.", "limits": "Changes only after new pivots confirm."},
    "vix": {"how": "Yahoo Finance ^VIX quote (delayed) and daily history; regimes at 12/16/20/25/35.",
            "why": "Sets the backdrop for position sizing and risk.", "limits": "Not a directional predictor."},
    "term_structure": {"how": "Ratio of ^VIX to ^VIX3M closes.", "why": "Backwardation flags acute stress.",
                       "limits": "Can stay inverted for a while during crises."},
    "liquidity": {"how": "Swing highs/lows, equal levels, prior day/week extremes; status from later bars.",
                  "why": "Price often seeks or reacts at these levels.", "limits": "Estimated; no order data."},
    "candlestick": {"how": "Mechanical body/wick/range rules with ATR size and prior-move context.",
                    "why": "Show short-term pressure shifts.", "limits": CANDLE_LIMITS},
    "fvg": {"how": "Three-candle gaps where candle 1 and 3 ranges do not overlap; mitigated when price revisits.",
            "why": "Marks fast, one-sided moves.", "limits": "Revisits are common but not guaranteed."},
    "order_block": {"how": "Last opposite candle before a displacement that broke structure; breaker when closed through.",
                    "why": "Popular reaction zones.", "limits": "Inference from price: institutional orders are not visible."},
}
