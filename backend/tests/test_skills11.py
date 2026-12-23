"""11SKILL: the adapted skills, the consensus engine and the official-data parsers (offline, synthetic inputs)."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from app.services.skills11 import analyst, consensus, funds, news_alerts, pelosi, price_skills, risk_budget
from app.services.skills11 import timemachine as tm
from app.services.skills11.common import NY, finding, rsi_wilder
from app.services.skills11.registry import BY_KEY, SKILLS


# ------------------------------------------------------------------ registry
def test_registry_has_the_eleven_skills_and_none_buys_alone() -> None:
    assert [s["origin"] for s in SKILLS] == [
        "trader-scanner", "trader-news", "trader-entry", "trader-exit", "trader-timemachine", "trader-risk",
        "trader-budget", "trader-broker", "trader-alerts", "trader-analyst", "trader-pelosi"]
    assert BY_KEY["broker"]["weight"] == {"day": 0, "long": 0}  # the order executor never votes
    assert BY_KEY["pelosi"]["weight"] == {"day": 0, "long": 0}  # disclosures are context only


# ------------------------------------------------------------------ Chart Scanner
def test_find_setups_rules() -> None:
    up = [100 + i for i in range(30)]
    assert "breakout_20d" in price_skills.find_setups(up)[0]
    down = [100 - i for i in range(30)]
    tags, nums = price_skills.find_setups(down)
    assert "oversold" in tags and nums["rsi"] == 0
    flag = [100.0] * 14 + [100 + 1.3 * i for i in range(11)] + [113, 112.5, 113.2, 112.8, 113.1]
    assert "bull_flag" in price_skills.find_setups(flag)[0]
    assert price_skills.SETUP_WEIGHT["oversold"] == 0  # a falling price is not a setup by itself


def test_rsi_wilder_bounds() -> None:
    assert rsi_wilder([1.0] * 5) is None
    assert rsi_wilder([float(i) for i in range(1, 40)]) == 100.0


def _bars(day: str, closes: list[float], hi_extra: float = 0.05) -> pd.DataFrame:
    start = pd.Timestamp(f"{day} 09:30", tz=NY)
    idx = [start + timedelta(minutes=5 * i) for i in range(len(closes))]
    c = np.array(closes)
    return pd.DataFrame({"open": c, "high": c + hi_extra, "low": c - hi_extra, "close": c, "volume": 1000.0,
                         "complete": True}, index=pd.DatetimeIndex(idx))


def test_opening_range_and_closed_bar_trigger() -> None:
    bars = _bars("2026-12-22", [10.0, 10.1, 9.9, 10.1, 10.2, 10.3])
    rng = price_skills.opening_range(bars)
    assert rng is not None and rng["high"] == 10.15 and rng["low"] == 9.85
    trig = price_skills.orb_trigger(bars, rng, price_skills.NO_ENTRIES_AFTER)
    # 10.1 closes below the 10.15 high; the first close strictly above it is 10.2 (bar index 4)
    assert trig is not None and trig["bar_index"] == 4 and trig["price"] == 10.2
    missing = bars.drop(bars.index[1])
    assert price_skills.opening_range(missing) is None  # a gap in the first 15 minutes means no range


def test_exit_plan_rounding_and_refusals() -> None:
    st = {"status": "triggered", "date": "2026-12-22", "live_session": True,
          "opening_range": {"high": 10.0, "low": 9.01, "mid": 9.505}, "trigger": {"price": 10.07, "time": "10:05 AM"}}
    p = price_skills.exit_plan(st)
    assert p["ok"] and p["stop"] == 9.50  # midpoint rounded DOWN to the cent
    assert p["target"] == round(10.07 + 2 * (10.07 - 9.50), 2)
    assert p["flat_by"] == "15:55"
    bad = st | {"opening_range": {"high": 10.0, "low": 9.0, "mid": 10.2}}
    assert not price_skills.exit_plan(bad)["ok"]
    assert not price_skills.exit_plan({"status": "expired", "opening_range": st["opening_range"], "date": "2026-12-22"})["ok"]


# ------------------------------------------------------------------ Time Machine
def test_time_machine_is_deterministic_and_verdicts() -> None:
    rng = np.random.default_rng(1)
    pool = [[(1.0, 1 + abs(x) / 100, 1 - abs(y) / 100, 1 + (x - y) / 200) for x, y in rng.normal(0, 0.3, (40, 2))]
            for _ in range(tm.SESSION_BARS)]
    a = tm.simulate(pool, 100.0, 99.0, 102.0, 5, tm.SESSION_BARS - 1, replays=500)
    b = tm.simulate(pool, 100.0, 99.0, 102.0, 5, tm.SESSION_BARS - 1, replays=500)
    assert a == b
    assert abs(a["p_target"] + a["p_stop"] + a["p_neither"] - 1) < 1e-9
    assert tm.verdict({"p_target": 0.5, "p_stop": 0.2, "r_at_target": 2.0})[0] == "strong_target"
    assert tm.verdict({"p_target": 0.3, "p_stop": 0.32, "r_at_target": 1.0})[0] == "even"
    assert tm.verdict({"p_target": 0.0, "p_stop": 0.0, "r_at_target": 2.0})[0] == "none"


# ------------------------------------------------------------------ Budget / Risk
def test_budget_caps_and_timing_block() -> None:
    lim = risk_budget.limits({"equity": 100_000, "cash": 100_000})
    sz = risk_budget.size({"entry": 100.0, "stop": 99.0}, lim)
    assert sz["ok"] and sz["qty"] == 100 and sz["decided_by"] == "position cap"
    assert sz["limits"]["max loss"] == 500
    assert not risk_budget.size({"entry": 100.0, "stop": 101.0}, lim)["ok"]
    timing = {"verdict": "BLOCK", "blocked_by": ["window"], "checks": [{"check": "window", "pass": False, "text": "closed"}]}
    f = risk_budget.risk_finding(timing, "day")
    assert f["stance"] == "context" and not f["critical"] and f["data"]["timing_block"]
    hard = {"verdict": "BLOCK", "blocked_by": ["loss"], "checks": [{"check": "loss", "pass": False, "text": "too big"}]}
    assert risk_budget.risk_finding(hard, "day")["critical"]


def test_ticket_is_a_preview_only() -> None:
    plan = {"ok": True, "entry": 10.0, "stop": 9.5, "target": 11.0}
    sz = {"ok": True, "qty": 10, "max_loss_at_stop": 5.0}
    t = risk_budget.ticket("ABC", plan, sz, {"verdict": "BLOCK", "blocked_by": ["window"], "checks": []})
    assert t["stance"] == "context" and "NOT READY" in str(t)
    ok = risk_budget.ticket("ABC", plan, sz, {"verdict": "PASS", "blocked_by": [], "checks": []})
    assert "READY (paper preview)" in str(ok) and "never sent" in ok["summary"].lower()


# ------------------------------------------------------------------ News Monitor
def test_halt_tag_needs_a_trading_halt() -> None:
    assert "halt" not in news_alerts.tags_for("Tesla Halted It in Two Texas Suburbs")
    assert "halt" in news_alerts.tags_for("Nasdaq halts trading in XYZ pending news")


def test_critical_8k_vetoes() -> None:
    n = {"filings": [{"form": "8-K", "filed": "2026-12-20", "items": ["1.03"], "titles": ["Bankruptcy"], "important": True,
                      "days_ago": 3, "url": "u"}],
         "headlines": [], "errors": [], "move_pct": None, "moving": False}
    f = news_alerts.news_finding(n)
    assert f["critical"] and f["stance"] == "contradict"
    calm = news_alerts.news_finding(n | {"filings": []})
    assert calm["stance"] == "neutral"  # news can warn, never support


# ------------------------------------------------------------------ Earnings Analyst
def test_derived_fourth_quarter() -> None:
    def fact(start: str, end: str, val: float) -> dict[str, object]:
        return {"start": start, "end": end, "val": val, "form": "10-Q", "filed": "2026-02-01", "accn": "a"}
    facts = [fact("2025-01-01", "2025-03-31", 10), fact("2025-04-01", "2025-06-30", 11), fact("2025-07-01", "2025-09-30", 12),
             fact("2025-01-01", "2025-12-31", 50) | {"form": "10-K"}]
    q = analyst.quarterly(facts)
    assert q["2025-12-31"]["derived"] and q["2025-12-31"]["value"] == 17


# ------------------------------------------------------------------ Consensus engine
def _f(key: str, stance: str, strength: float = 0.8, **kw: object) -> dict[str, object]:
    return finding(key, stance=stance, strength=strength, summary=f"{key} {stance}", reliability="high", **kw)  # type: ignore[arg-type]


def test_critical_risk_vetoes_even_with_support() -> None:
    fs = [_f("scanner", "support"), _f("analyst", "support"), _f("qti_valuation", "support"), _f("qti_health", "support"),
          _f("risk", "contradict", critical="Financial distress")]
    c = consensus.combine(fs, "long", asset_class="stock")
    assert c["classification"] == "avoid" and c["score"] <= 30 and c["conclusion"] == "wait"


def test_correlated_skills_count_once() -> None:
    one = consensus.combine([_f("scanner", "support"), _f("timemachine", "contradict")], "day", asset_class="stock")
    two = consensus.combine([_f("scanner", "support"), _f("entry", "support"), _f("timemachine", "contradict")], "day",
                            asset_class="stock")
    # entry has the same family (price action) as the scanner: agreement inside a family does not add a second vote
    assert two["families"].keys() == one["families"].keys()
    assert abs(two["score"] - one["score"]) <= 10


def test_day_setup_needs_a_live_trigger() -> None:
    fs = [_f("scanner", "support", 1.0), _f("entry", "support", 1.0), _f("timemachine", "support", 1.0),
          _f("news", "support", 1.0), _f("qti_regime", "support", 1.0)]
    no_trigger = consensus.combine(fs, "day", asset_class="stock", day_state={"status": "waiting"})
    assert no_trigger["classification"] == "potential" and no_trigger["conclusion"] != "buy"
    live = consensus.combine(fs, "day", asset_class="stock", day_state={"status": "triggered", "live_session": True})
    assert live["classification"] == "strong" and live["conclusion"] == "buy"


def test_low_coverage_is_insufficient_and_held_weak_is_sell_alert() -> None:
    thin = consensus.combine([_f("news", "neutral", 0.0)], "long", asset_class="stock")
    assert thin["classification"] == "insufficient"
    weak = consensus.combine([_f("analyst", "contradict", 0.9), _f("qti_health", "contradict", 0.9), _f("scanner", "contradict"),
                              _f("qti_valuation", "contradict")], "long", asset_class="stock", held=True)
    assert weak["conclusion"] == "sell"


# ------------------------------------------------------------------ House disclosures
def test_house_index_and_ptr_parsing() -> None:
    xml = (b"<FinancialDisclosure><Member><Prefix>Hon.</Prefix><Last>Doe</Last><First>Jane</First><Suffix/>"
           b"<FilingType>P</FilingType><StateDst>CA11</StateDst><Year>2026</Year><FilingDate>12/1/2026</FilingDate>"
           b"<DocID>20012345</DocID></Member></FinancialDisclosure>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("2026FD.xml", xml)
    rows = pelosi.parse_index(buf.getvalue(), 2026)
    assert rows[0]["name"] == "Hon. Jane Doe" and rows[0]["filed"] == "2026-12-01" and rows[0]["url"].endswith("/2026/20012345.pdf")
    text = ("Name: Hon. Jane Doe\nState/District: CA11\n"
            "SP Apple Inc. - Common Stock (AAPL) [ST]  P  11/03/2026  11/05/2026  $1,001 - $15,000\n"
            "F S : New\n")
    doc = pelosi.parse_ptr_text(text, "2026-12-01")
    r = doc["rows"][0]
    assert (r["ticker"], r["asset_type"], r["owner_name"], r["type_name"]) == ("AAPL", "ST", "spouse", "purchase")
    assert r["amount"] == "$1,001 - $15,000" and r["days_to_disclose"] == 28 and not r["late"]
    f = pelosi.pelosi_finding("AAPL", {"trades": [r | {"member": "Jane Doe", "doc_id": "20012345"}], "filings": [], "caveat": "c", "senate": "s"})
    assert f["stance"] == "context"  # never a vote


# ------------------------------------------------------------------ Funds (N-PORT)
NPORT = """<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData><genInfo><seriesName>Test 500 Index Fund</seriesName>
<repPdEnd>2026-12-31</repPdEnd><repPdDate>2026-09-30</repPdDate></genInfo><fundInfo><totAssets>1000</totAssets>
<netAssets>990</netAssets><returnInfo><monthlyTotReturns><monthlyTotReturn classId="C1" rtn1="1.5" rtn2="-0.5" rtn3="2.0"/>
</monthlyTotReturns></returnInfo></fundInfo><invstOrSecs>
<invstOrSec><name>Apple Inc</name><cusip>x</cusip><pctVal>60</pctVal><curCd>USD</curCd><assetCat>EC</assetCat><invCountry>US</invCountry></invstOrSec>
<invstOrSec><name>Nestle SA</name><pctVal>40</pctVal><curCd>CHF</curCd><assetCat>EC</assetCat><invCountry>CH</invCountry></invstOrSec>
</invstOrSecs></formData></edgarSubmission>"""


def test_parse_nport() -> None:
    d = funds.parse_nport(NPORT, "C1")
    assert d["series_name"] == "Test 500 Index Fund" and d["report_period_end"] == "2026-09-30"
    assert d["net_assets"] == 990 and d["holdings"] == 2 and d["top10_pct"] == 1.0
    assert d["countries"] == {"US": 0.6, "CH": 0.4}
    assert d["effective_holdings"] == round(1 / (0.36 + 0.16), 1)
    assert d["monthly_returns"]["rtn1"] == 1.5


def test_fund_price_metrics_and_expense_ratio_never_invented() -> None:
    idx = pd.date_range(datetime(2020, 1, 1, tzinfo=UTC), periods=1500, freq="B")
    c = 100 * np.cumprod(1 + np.random.default_rng(3).normal(0.0004, 0.01, len(idx)))
    df = pd.DataFrame({"close": c, "volume": 1e6}, index=idx)
    pm = funds.price_metrics(df, df, "etf")
    assert pm["ok"] and pm["tracking_error_1y"] == 0 and abs(pm["beta_1y"] - 1) < 1e-9
    f = funds.fund_finding({"quality": "DELAYED"}, funds.parse_nport(NPORT, "C1") | {"ok": True}, pm, [])
    assert any("expense ratio" in m for m in f["missing"])
