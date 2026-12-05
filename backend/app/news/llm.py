"""Optional Claude-powered article analysis (enabled when ANTHROPIC_API_KEY is set).

Claude only sees the headline and the publisher's RSS summary (we never fetch paywalled article bodies), and
must separate what the source reports from what is inferred and what is uncertain. On any failure or refusal the
deterministic rule-based analysis is kept and the failure is recorded in system health."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.reliability import health


class AssetSentiment(BaseModel):
    asset: Literal["BTC", "ETH", "SOL", "crypto_market", "global_markets"]
    score: float = Field(description="-1 (very negative tone) .. 1 (very positive tone)")


class ArticleAnalysis(BaseModel):
    summary: str = Field(description="1-2 sentence neutral summary of what the source reports")
    reported: list[str] = Field(description="Facts the source explicitly reports")
    inferred: list[str] = Field(description="Your inferences about possible market relevance (clearly hedged)")
    uncertain: list[str] = Field(description="What remains unknown or unverified")
    story_type: Literal["breaking", "confirmed_announcement", "report", "analysis", "opinion", "rumor_unverified"]
    sentiment_positive: float
    sentiment_negative: float
    sentiment_neutral: float
    asset_sentiment: list[AssetSentiment]
    market_relevance: float = Field(description="0..1")
    volatility_relevance: float = Field(description="0..1")
    time_sensitivity: Literal["low", "medium", "high"]
    affected_assets: list[str]
    confidence: float = Field(description="0..1 confidence in this classification")


SYSTEM = (
    "You are a careful financial news analyst for a research dashboard. You receive only a headline and a short "
    "publisher summary. Report only what the text states under 'reported'. Put any interpretation under 'inferred', "
    "phrased with hedges ('may', 'could'). List unknowns under 'uncertain'. Rumors and unattributed claims must be "
    "classified rumor_unverified and never restated as facts. Sentiment describes tone only; never predict prices. "
    "Only include asset_sentiment entries for assets the text is actually about."
)

_client = None


def enabled() -> bool:
    return bool(get_settings().anthropic_api_key)


def _get_client():  # type: ignore[no-untyped-def]
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, max_retries=2, timeout=60)
    return _client


async def analyze_article(headline: str, summary: str, source: str) -> ArticleAnalysis | None:
    if not enabled():
        return None
    import anthropic

    try:
        resp = await _get_client().messages.parse(
            model=get_settings().anthropic_model,
            max_tokens=2000,
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Source: {source}\nHeadline: {headline}\nSummary: {summary}"}],
            output_format=ArticleAnalysis,
        )
    except anthropic.RateLimitError as e:
        health.failure("llm:anthropic", e, kind="ai")
        return None
    except anthropic.APIStatusError as e:
        health.failure("llm:anthropic", f"HTTP {e.status_code}: {e.message}"[:300], kind="ai")
        return None
    except anthropic.APIConnectionError as e:
        health.failure("llm:anthropic", e, kind="ai")
        return None
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        health.failure("llm:anthropic", f"no structured output (stop_reason={resp.stop_reason})", kind="ai")
        return None
    health.success("llm:anthropic", kind="ai", model=get_settings().anthropic_model)
    return resp.parsed_output
