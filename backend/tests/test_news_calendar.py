from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.news.analysis import analyze, cluster_key, extractive_summary, fingerprint, jaccard, story_type
from app.services.calendar import classify_release, parse_ecb, parse_fomc, parse_ics

NOW = datetime(2026, 3, 1, 12, tzinfo=UTC)


def test_story_type_separates_rumor_opinion_and_official() -> None:
    assert story_type("Opinion: Bitcoin is overvalued", "", False) == "opinion"
    assert story_type("Exchange reportedly in talks to buy rival", "", False) == "rumor_unverified"
    assert story_type("Federal Reserve issues FOMC statement", "", True) == "confirmed_announcement"
    assert story_type("Bitcoin price analysis: key levels", "", False) == "analysis"
    assert story_type("Nvidia reports record revenue", "", False) == "report"


def test_analyze_tags_assets_and_never_claims_causation() -> None:
    a = analyze("Bitcoin ETF inflows surge as Fed signals rate cut", "Spot bitcoin ETFs saw record inflows.",
                ("crypto",), official=False, tier=1, published=NOW - timedelta(minutes=5), now=NOW)
    assert "BTC" in a["assets"]
    assert {"etf", "federal_reserve"} & set(a["categories"])
    assert a["sentiment"]["label"] in ("positive", "neutral", "negative")
    assert 0 <= a["relevance"] <= 1 and 0 <= a["confidence"] <= 0.9
    an = a["analysis"]
    assert an["reported"] and an["inferred"] and an["uncertain"]
    assert any("No causal effect" in u for u in an["uncertain"])


def test_rumor_gets_explicit_uncertainty_note() -> None:
    a = analyze("Sources say SEC will approve new crypto rule", "", ("regulation",), official=False, tier=2,
                published=NOW, now=NOW)
    assert a["story_type"] == "rumor_unverified"
    assert any("unconfirmed" in u for u in a["analysis"]["uncertain"])


def test_duplicate_detection() -> None:
    h1 = "Bitcoin falls below $60,000 as traders brace for Fed decision"
    h2 = "Bitcoin falls below $60,000 as traders brace for the Fed decision"
    assert jaccard(fingerprint(h1), fingerprint(h2)) >= 0.5
    assert cluster_key(h1) == cluster_key(h2)
    assert jaccard(fingerprint(h1), fingerprint("Apple unveils new iPhone lineup")) < 0.2


def test_extractive_summary_strips_html_and_limits_length() -> None:
    s = extractive_summary("<p>First sentence here.</p> Second one. " + "x" * 500, "Headline")
    assert "<p>" not in s and s.startswith("First sentence here.")
    assert len(s) <= 330
    assert extractive_summary("", "Headline") == "Headline"


ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:cpi-1
SUMMARY:Consumer Price Index for February 2026
DTSTART;TZID=America/New_York:20260311T083000
END:VEVENT
BEGIN:VEVENT
UID:other
SUMMARY:County Employment and Wages
DTSTART;VALUE=DATE:20260312
END:VEVENT
BEGIN:VEVENT
UID:gdp
SUMMARY:Gross Domestic Product, 4th Quarter 2025
DTSTART;VALUE=DATE:20260326
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics_keeps_key_releases_with_correct_utc_time() -> None:
    ev = parse_ics(ICS, "BLS", "https://example.test")
    assert [e["name"] for e in ev] == ["Consumer Price Index for February 2026", "Gross Domestic Product, 4th Quarter 2025"]
    cpi, gdp = ev
    assert cpi["scheduled_at"] == datetime(2026, 3, 11, 12, 30, tzinfo=UTC)  # 08:30 EDT
    assert cpi["time_known"] and cpi["importance"] == "high" and cpi["series_id"] == "CPIAUCSL"
    assert gdp["time_known"] is False  # date-only entries are flagged, not given an invented time


def test_classify_release() -> None:
    assert classify_release("Employment Situation for March") == ("high", "PAYEMS", "diff")
    assert classify_release("Some other release") is None


FOMC_HTML = """
<div class="panel"><div class="panel-heading"><h4>2026 FOMC Meetings</h4></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">January</div><div class="fomc-meeting__date">27-28</div></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">March</div><div class="fomc-meeting__date">17-18*</div></div>
</div>
<div class="panel"><div class="panel-heading"><h4>Archive</h4></div></div>
"""


def test_parse_fomc() -> None:
    ev = parse_fomc(FOMC_HTML)
    assert [e["scheduled_at"] for e in ev] == [datetime(2026, 1, 28, 19, 0, tzinfo=UTC), datetime(2026, 3, 18, 18, 0, tzinfo=UTC)]
    assert "Economic Projections" in ev[1]["name"] and "Economic Projections" not in ev[0]["name"]


def test_parse_ecb() -> None:
    html = "<div><dt>04/02/2026</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt</dd>" \
           "<dt>05/02/2026</dt><dd>Governing Council of the ECB: non-monetary policy meeting</dd></div>"
    ev = parse_ecb(html)
    assert len(ev) == 1
    assert ev[0]["scheduled_at"] == datetime(2026, 2, 4, 13, 15, tzinfo=UTC)
