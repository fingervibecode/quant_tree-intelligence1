"""'Explain this to me' and the AI assistant.

Explanations come from a curated glossary (always available, simple + professional level). When ANTHROPIC_API_KEY
is configured, the assistant answers free-form questions with Claude, grounded ONLY in app data passed as context;
without a key it answers from the glossary and says that the AI model is not configured. Nothing is invented."""

from __future__ import annotations

import json
from typing import Any

from app.config import get_settings
from app.news import llm
from app.reliability import health

GLOSSARY: dict[str, dict[str, str]] = {
    "vix": {"title": "VIX (volatility index)",
            "simple": "A number showing how much movement traders expect in the S&P 500 over the next 30 days. Higher "
                      "means more expected turbulence. It does not tell you whether markets go up or down.",
            "professional": "CBOE index computed from S&P 500 option prices across strikes for ~30 days to expiry; it "
                            "is the annualized implied volatility (in vol points). Daily 1-sigma move ~ VIX/sqrt(252). "
                            "It mean-reverts and is typically negatively correlated with SPX returns."},
    "term_structure": {"title": "VIX term structure",
                       "simple": "Compares short-term with 3-month expected volatility. When short-term is higher "
                                 "(backwardation), markets are usually stressed right now.",
                       "professional": "Ratio VIX/VIX3M. Contango (<1) is the normal state with a positive volatility "
                                       "risk premium; backwardation (>1) reflects acute near-dated hedging demand."},
    "hh_hl": {"title": "Higher highs / higher lows (HH/HL)",
              "simple": "When each peak and each dip is higher than the last, the price is climbing in steps.",
              "professional": "Swing-based trend definition: confirmed pivot highs and lows both rising define bullish "
                              "market structure; LH/LL define bearish structure."},
    "bos": {"title": "Break of structure (BOS)",
            "simple": "Price closes past the last swing in the direction of the trend: the trend continues.",
            "professional": "A close beyond the most recent confirmed swing extreme in the prevailing direction; used "
                            "as trend-continuation confirmation."},
    "choch": {"title": "Change of character (CHOCH)",
              "simple": "The first time price breaks the opposite way after a trend: an early warning the trend may be "
                        "turning.",
              "professional": "The first structure break against the prevailing swing direction; an early, frequently "
                              "false, reversal signal that needs follow-through."},
    "fvg": {"title": "Fair value gap / imbalance",
            "simple": "A fast move leaves a gap between candle 1 and candle 3. Price sometimes comes back to it.",
            "professional": "Three-candle pattern where candle 1's high and candle 3's low (bullish) don't overlap, "
                            "marking a one-sided auction. Price often revisits (mitigates) part of it; no guarantee."},
    "order_block": {"title": "Order block",
                    "simple": "The last opposite-colored candle before a strong move. Some traders expect price to "
                              "react when it returns there.",
                    "professional": "Heuristic zone (last opposing candle before a displacement that broke structure) "
                                    "assumed to contain unfilled institutional orders. This is an inference from price - "
                                    "actual orders are not visible in OHLCV data."},
    "breaker": {"title": "Breaker block",
                "simple": "An order block that failed: price went straight through it, so it may now act the other way.",
                "professional": "An order block invalidated by a close through it, after which it is treated as flipped "
                                "support/resistance."},
    "liquidity": {"title": "Liquidity pools / stop clusters",
                  "simple": "Obvious highs and lows where many people likely placed stop-loss orders. Price sometimes "
                            "pokes through them. We estimate these from price - we cannot see real orders.",
                  "professional": "Resting stop/limit orders cluster beyond equal highs/lows and swing extremes; a "
                                  "'sweep' trades through and closes back inside. Without order-book data these are "
                                  "estimates only."},
    "premium_discount": {"title": "Premium / discount",
                         "simple": "Whether price is in the upper (expensive) or lower (cheap) half of its recent range.",
                         "professional": "Position relative to the 50% equilibrium of the current dealing range."},
    "vwap": {"title": "VWAP",
             "simple": "The average price paid today, weighted by how much traded at each price.",
             "professional": "Cumulative sum(typical price x volume)/sum(volume) from an anchor (session open or a "
                             "chosen bar); a common execution benchmark."},
    "rvol": {"title": "Relative volume (RVOL)",
             "simple": "How today's (or this bar's) volume compares with its normal level. 2 means twice as much.",
             "professional": "Volume divided by its trailing 20-period mean (excluding the current bar)."},
    "volume_profile": {"title": "Volume profile",
                       "simple": "A sideways histogram showing at which prices the most shares traded.",
                       "professional": "Volume-at-price distribution; POC = highest-volume bin, value area = 70% of "
                                       "volume. Here approximated by spreading bar volume across each bar's range."},
    "rsi": {"title": "RSI (relative strength index)",
            "simple": "A 0-100 gauge of recent up-moves vs down-moves. Above 70 is often called overbought, below 30 "
                      "oversold.",
            "professional": "Wilder's 14-period RSI = 100 - 100/(1+RS) with smoothed average gains/losses. Strong trends "
                            "can stay overbought/oversold for long periods."},
    "macd": {"title": "MACD",
             "simple": "Shows whether short-term momentum is stronger than longer-term momentum.",
             "professional": "EMA12 - EMA26 with a 9-period signal line; the histogram is MACD - signal."},
    "atr": {"title": "ATR (average true range)",
            "simple": "The typical size of one bar's move. The agent uses it to set stop distances.",
            "professional": "Wilder's 14-period average of true range (max of high-low, |high-prev close|, "
                            "|low-prev close|)."},
    "stop_loss": {"title": "Stop-loss",
                  "simple": "A price at which a losing trade is closed to limit the loss.",
                  "professional": "Here 2 x ATR below entry, trailed up once the trade is 1 ATR in profit. Real stops "
                                  "can fill worse than the level (gaps, slippage)."},
    "risk_reward": {"title": "Risk / reward",
                    "simple": "How much you could gain compared with how much you risk. 2:1 means the target is twice "
                              "as far as the stop.",
                    "professional": "(target - entry) / (entry - stop). Says nothing about the probability of "
                                    "reaching either level."},
    "position_sizing": {"title": "Position sizing",
                        "simple": "Deciding how many shares to buy so that hitting the stop loses only a small, fixed "
                                  "part of the account.",
                        "professional": "Shares = (equity x risk% x VIX multiplier x quality) / stop distance, then "
                                        "capped by max position %, total exposure and the cash reserve."},
    "score": {"title": "Agent score",
              "simple": "A 0-1 rating of how well a stock fits the agent's rules (trend, momentum, RSI, volume, "
                        "volatility). It is not a probability of profit.",
              "professional": "Weighted sum of rule-based factor sub-scores; the factors and their contributions are "
                              "stored with every decision."},
    "candlestick": {"title": "Candlestick patterns",
                    "simple": "Shapes formed by one to three candles that traders read as signs of buying or selling "
                              "pressure.",
                    "professional": "Pattern detection is mechanical (body/wick ratios and context vs 20-SMA); their "
                                    "standalone predictive value is weak."},
}

from app.services.glossary_ext import ALIASES as EXT_ALIASES  # noqa: E402
from app.services.glossary_ext import CORE_DETAILS, EXT  # noqa: E402

# The old candlestick and liquidity entries stay as general topics; specific ones come from glossary_ext.
GLOSSARY.update(EXT)
for _k, _v in CORE_DETAILS.items():
    if _k in GLOSSARY:
        GLOSSARY[_k] = {**GLOSSARY[_k], **_v}

from app.services.glossary_edu import ALIASES as EDU_ALIASES  # noqa: E402
from app.services.glossary_edu import EDU, EXTRA_FIELDS  # noqa: E402

for _k, _v in EDU.items():
    GLOSSARY.setdefault(_k, _v)  # existing entries keep their wording
for _k, _v in EXTRA_FIELDS.items():
    if _k in GLOSSARY:
        GLOSSARY[_k] = {**_v, **GLOSSARY[_k]}

ASSISTANT_SYSTEM = (
    "You are the assistant inside QTI, a research and PAPER-trading (simulated) dashboard. Answer using only the app "
    "data provided in the context and general financial knowledge. Never invent prices, news, sources or numbers that "
    "are not in the context; if data is missing, say so. Clearly separate facts (from the context), your "
    "interpretation, and uncertainty. Never present anything as guaranteed; do not give personalized investment "
    "advice; remind that portfolio figures are simulated when relevant. Default to simple language unless asked for "
    "professional detail. Keep answers concise."
)


def explain(topic: str, level: str = "simple") -> dict[str, Any]:
    key = topic.lower().strip().replace(" ", "_").replace("-", "_")
    aliases = {"hh": "hh_hl", "hl": "hh_hl", "lh": "hh_hl", "ll": "hh_hl", "fair_value_gap": "fvg", "imbalance": "fvg",
               "breaker_block": "breaker", "buy_side_liquidity": "liquidity", "sell_side_liquidity": "liquidity",
               "equal_highs": "liquidity", "equal_lows": "liquidity", "buy_side_sweep": "liquidity",
               "sell_side_sweep": "liquidity", "rsi14": "rsi", "atr14": "atr", "vix3m": "term_structure",
               "backwardation": "term_structure", "contango": "term_structure", "poc": "volume_profile"}
    aliases = {k: v for k, v in aliases.items() if k not in GLOSSARY}  # specific entries win over general ones
    aliases.update(EXT_ALIASES)
    aliases.update({k: v for k, v in EDU_ALIASES.items() if k not in GLOSSARY})
    key = aliases.get(key, key)
    g = GLOSSARY.get(key)
    if g is None:
        candle = {"doji", "hammer", "shooting_star", "bullish_engulfing", "bearish_engulfing", "inside_bar",
                  "morning_star", "evening_star", "three_white_soldiers", "three_black_crows"}
        if key in candle:
            g = GLOSSARY["candlestick"]
        else:
            raise KeyError(topic)
    return {"topic": key, "title": g["title"], "level": level,
            "text": g["professional"] if level == "professional" else g["simple"],
            "simple": g["simple"], "professional": g["professional"], "how": g.get("how"), "why": g.get("why"),
            "limits": g.get("limits"), "example": g.get("example"), "detailed": g.get("detailed"),
            "source": "glossary"}


def topics() -> list[dict[str, str]]:
    return [{"key": k, "title": v["title"]} for k, v in GLOSSARY.items()]


async def ask(question: str, context: dict[str, Any] | None = None, level: str = "simple") -> dict[str, Any]:
    question = question.strip()[:2000]
    if not question:
        raise ValueError("question is empty")
    if not llm.enabled():
        hits = [explain(k, level) for k in GLOSSARY if k.replace("_", " ") in question.lower() or
                GLOSSARY[k]["title"].lower().split(" (")[0] in question.lower()]
        return {"answer": None, "ai_enabled": False, "glossary_matches": hits[:3],
                "note": "The AI model is not configured (set ANTHROPIC_API_KEY on the server). Showing matching "
                        "glossary entries instead."}
    import anthropic

    ctx = json.dumps(context or {}, default=str)[:30000]
    try:
        resp = await llm._get_client().messages.create(
            model=get_settings().anthropic_model, max_tokens=1500, system=ASSISTANT_SYSTEM,
            messages=[{"role": "user", "content": f"Explanation level: {level}\n\nApp context (JSON):\n{ctx}\n\n"
                                                  f"Question: {question}"}],
        )
    except anthropic.APIError as e:
        health.failure("llm:anthropic", e, kind="ai")
        raise RuntimeError(f"AI request failed: {type(e).__name__}") from e
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    health.success("llm:anthropic", kind="ai")
    return {"answer": text, "ai_enabled": True, "model": get_settings().anthropic_model,
            "note": "AI-generated from the app data shown in context; verify before relying on it."}
