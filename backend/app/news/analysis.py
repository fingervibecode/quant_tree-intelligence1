"""Deterministic news intelligence: entity/asset tagging, story-type classification, lexicon sentiment, relevance,
volatility relevance, time sensitivity and near-duplicate clustering.

Every output separates what the source reports from what is inferred. Sentiment is a description of tone,
not a predictor of prices."""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timedelta
from typing import Any

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

_vader = SentimentIntensityAnalyzer()
_vader.lexicon.update({
    "surge": 2.0, "surges": 2.0, "soar": 2.2, "soars": 2.2, "rally": 1.8, "rallies": 1.8, "record high": 2.0,
    "bullish": 2.0, "bearish": -2.0, "plunge": -2.5, "plunges": -2.5, "crash": -3.0, "crashes": -3.0,
    "slump": -2.0, "slumps": -2.0, "tumble": -2.2, "tumbles": -2.2, "selloff": -2.0, "sell-off": -2.0,
    "hack": -2.5, "hacked": -2.5, "exploit": -2.3, "liquidation": -1.5, "liquidations": -1.5, "lawsuit": -1.5,
    "sues": -1.5, "ban": -1.8, "bans": -1.8, "fraud": -2.8, "default": -2.0, "recession": -2.2, "layoffs": -1.8,
    "beats": 1.5, "beat": 1.2, "misses": -1.5, "miss": -1.0, "upgrade": 1.5, "upgraded": 1.5, "downgrade": -1.5,
    "downgraded": -1.5, "approval": 1.2, "approves": 1.2, "approved": 1.2, "inflows": 1.2, "outflows": -1.2,
    "gains": 1.3, "losses": -1.3, "rebound": 1.5, "rebounds": 1.5, "volatile": -0.5, "cut": 0.0, "hike": -0.6,
})

ASSET_PATTERNS = {
    "BTC": r"\b(bitcoin|btc)\b", "ETH": r"\b(ethereum|ether|eth)\b", "SOL": r"\b(solana|sol)\b",
    "XRP": r"\b(xrp|ripple)\b", "DOGE": r"\b(dogecoin|doge)\b",
}
COMPANIES = {
    "NVDA": r"\b(nvidia|nvda)\b", "AAPL": r"\b(apple|aapl|iphone)\b", "MSFT": r"\b(microsoft|msft)\b",
    "TSLA": r"\b(tesla|tsla)\b", "AMD": r"\b(amd|advanced micro devices)\b", "AMZN": r"\b(amazon|amzn|aws)\b",
    "META": r"\b(meta platforms|meta|facebook|instagram)\b", "GOOGL": r"\b(alphabet|google|googl)\b",
    "PLTR": r"\b(palantir|pltr)\b", "COIN": r"\b(coinbase)\b", "MSTR": r"\b(microstrategy|mstr|strategy inc)\b",
    "HOOD": r"\b(robinhood|hood)\b",
}
CATEGORY_PATTERNS = {
    "crypto": r"\b(crypto|bitcoin|ethereum|solana|blockchain|stablecoin|defi|token)\w*",
    "bitcoin": r"\b(bitcoin|btc)\b", "ethereum": r"\b(ethereum|ether)\b",
    "federal_reserve": r"\b(federal reserve|fed|fomc|powell)\b",
    "interest_rates": r"\b(interest rate|rate cut|rate hike|yields?|treasur(y|ies)|basis points)\b",
    "inflation": r"\b(inflation|cpi|pce|consumer prices|price index)\b",
    "us_economy": r"\b(jobs report|payrolls|unemployment|gdp|retail sales|u\.s\. economy|consumer spending)\b",
    "employment": r"\b(jobs report|payrolls|unemployment|jobless claims|labor market|labour market|hiring|layoffs)\b",
    "earnings": r"\b(earnings|quarterly results|q[1-4] results|eps|guidance)\b",
    "european_economy": r"\b(eurozone|euro area|ecb|lagarde|germany|france|european union|\beu\b)\b",
    "asian_markets": r"\b(nikkei|hang seng|shanghai|china|japan|boj|korea|kospi|asia)\b",
    "geopolitics": r"\b(war|sanction|tariff|missile|election|conflict|geopolit\w*|ceasefire|trade war)\b",
    "institutional": r"\b(institutional|blackrock|fidelity|asset manager|treasury company|hedge fund)\b",
    "regulation": r"\b(sec|cftc|regulat\w*|lawsuit|enforcement|legislation|bill|congress|mica)\b",
    "etf": r"\b(etf|etfs|exchange-traded fund)\b",
    "big_tech": r"\b(nvidia|apple|microsoft|alphabet|google|amazon|meta|tesla)\b",
    "central_banks": r"\b(central bank|ecb|boj|bank of england|pboc|fed)\b",
    "global_markets": r"\b(stocks|equities|s&p 500|nasdaq|dow|markets?|index|indices)\b",
}
EVENT_PATTERNS = {
    "earnings": r"\b(earnings|quarterly results|q[1-4] results|eps|revenue (rose|fell|grew)|guidance)\b",
    "analyst_rating": r"\b(upgrade[sd]?|downgrade[sd]?|price target|initiates coverage|outperform|underperform|overweight|underweight)\b",
    "sec_filing": r"\b(8-k|10-k|10-q|form 4|13f|s-1|sec filing)\b",
    "product_launch": r"\b(launch(es|ed)?|unveil(s|ed)?|introduc(es|ed)|announces new|release[sd]? (a|its) new)\b",
    "regulatory": r"\b(regulator|antitrust|probe|investigation|fine[sd]?|approval|approves|ban)\b",
    "corporate_announcement": r"\b(acquisition|acquire[sd]?|merger|buyback|dividend|ceo|layoffs|stock split|partnership)\b",
}
OPINION = r"(^opinion\b|\bop-ed\b|\bcolumn\b|\bcommentary\b|\bmy view\b|\bi think\b|\bwe believe\b|^view:)"
ANALYSIS = r"\b(analysis|explainer|what it means|why .* matters|here's why|price analysis|price prediction|outlook|technical analysis|could|might)\b"
RUMOR = r"\b(reportedly|rumou?rs?|sources say|people familiar|unconfirmed|allegedly|speculat\w*|leak(ed)?|purportedly)\b"
BREAKING = r"\b(breaking|just in|developing|flash)\b"
VOL_TERMS = {
    r"\b(fomc|rate decision|rate cut|rate hike|powell)\b": 0.35, r"\b(cpi|inflation data|jobs report|payrolls|pce)\b": 0.3,
    r"\b(etf (approval|decision|flows?)|etf)\b": 0.2, r"\b(hack|exploit|liquidation\w*|bankrupt\w*|insolven\w*)\b": 0.35,
    r"\b(sec|lawsuit|ban|crackdown)\b": 0.2, r"\b(war|missile|sanction\w*|tariff\w*)\b": 0.25,
    r"\b(earnings|guidance)\b": 0.2, r"\b(crash|plunge|surge|soar|record high)\w*": 0.2,
}
STOP = set("a an the of to in on for and or but with at by from as is are was were be been it its this that these those "
           "after before over under into amid says said will would can could may might new than more less up down".split())


def clean_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def find(patterns: dict[str, str], text: str) -> list[str]:
    return [k for k, p in patterns.items() if re.search(p, text, re.I)]


def sentiment(text: str) -> dict[str, float]:
    s = _vader.polarity_scores(text)
    return {"positive": s["pos"], "negative": s["neg"], "neutral": s["neu"], "compound": s["compound"]}


def story_type(headline: str, body: str, official: bool) -> str:
    t = f"{headline} {body}"
    if re.search(OPINION, headline, re.I) or re.search(r"/opinion/", body, re.I):
        return "opinion"
    if re.search(RUMOR, t, re.I):
        return "rumor_unverified"
    if official:
        return "confirmed_announcement"
    if re.search(r"\b(price analysis|price prediction|explainer|analysis|outlook)\b", headline, re.I):
        return "analysis"
    return "report"


def fingerprint(headline: str) -> set[str]:
    toks = re.findall(r"[a-z0-9$%.]+", headline.lower())
    return {t for t in toks if t not in STOP and len(t) > 2}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def cluster_key(headline: str) -> str:
    return hashlib.sha1(" ".join(sorted(fingerprint(headline))).encode()).hexdigest()[:16]  # noqa: S324


def analyze(headline: str, summary: str, feed_categories: tuple[str, ...], official: bool, tier: int,
            published: datetime, now: datetime) -> dict[str, Any]:
    text = f"{headline}. {summary}"
    assets = find(ASSET_PATTERNS, text)
    tickers = find(COMPANIES, text)
    cats = sorted(set(feed_categories) | set(find(CATEGORY_PATTERNS, text)))
    events = find(EVENT_PATTERNS, text)
    if official and "sec_filings" in feed_categories:
        events = sorted(set(events) | {"sec_filing"})
    s_head = sentiment(headline)
    s_all = sentiment(text)
    comp = 0.6 * s_head["compound"] + 0.4 * s_all["compound"]
    crypto = bool(assets) or "crypto" in cats
    per_asset = {a: comp if a in assets else None for a in ("BTC", "ETH", "SOL")}
    per_asset["crypto_market"] = comp if crypto else None
    per_asset["global_markets"] = comp if any(c in cats for c in ("global_markets", "federal_reserve", "interest_rates",
                                                                  "inflation", "us_economy", "geopolitics")) else None
    vol = min(1.0, sum(w for p, w in VOL_TERMS.items() if re.search(p, text, re.I)))
    rel = 0.15 * len(assets) + 0.1 * len(tickers) + 0.05 * len(cats) + (0.25 if tier == 1 else 0.1 if tier == 2 else 0.0)
    rel += 0.4 * vol
    rel = min(1.0, rel)
    age = now - published
    st = story_type(headline, summary, official)
    breaking = bool(re.search(BREAKING, headline, re.I)) or (age < timedelta(minutes=45) and vol >= 0.3 and st != "opinion")
    time_sens = "high" if breaking or (vol >= 0.3 and age < timedelta(hours=6)) else "medium" if age < timedelta(hours=24) else "low"
    signals = len(assets) + len(cats) + len(events)
    confidence = min(0.9, 0.3 + 0.08 * signals + (0.2 if official else 0))
    label = "positive" if comp > 0.25 else "negative" if comp < -0.25 else "neutral"
    return {
        "assets": assets, "tickers": tickers, "categories": cats, "event_tags": events, "story_type": st,
        "sentiment": {"label": label, "compound": comp, "headline": s_head, "full": s_all, "by_asset": per_asset,
                      "method": "VADER lexicon + finance terms (tone only; not a price signal)"},
        "relevance": rel, "volatility_relevance": vol, "time_sensitivity": time_sens, "confidence": confidence,
        "is_breaking": breaking,
        "analysis": {
            "reported": [summary or headline],
            "inferred": [
                f"Tone classified {label} (compound {comp:+.2f}) by lexicon scoring.",
                f"Potentially relevant to: {', '.join(assets + tickers) or 'no specific tracked asset'}.",
                f"Story type inferred as '{st.replace('_', ' ')}' from wording and source type.",
            ],
            "uncertain": [
                "Keyword/lexicon classification can misread sarcasm, negation and context.",
                *(["Contains rumor/unverified language; treat claims as unconfirmed."] if st == "rumor_unverified" else []),
                "No causal effect on prices is implied.",
            ],
            "method": "rules",
        },
    }


def extractive_summary(summary: str, headline: str, max_chars: int = 320) -> str:
    s = clean_html(summary)
    if not s:
        return headline
    sents = re.split(r"(?<=[.!?])\s+", s)
    out = ""
    for x in sents:
        if len(out) + len(x) > max_chars:
            break
        out = f"{out} {x}".strip()
    return out or s[:max_chars].rsplit(" ", 1)[0] + "…"
