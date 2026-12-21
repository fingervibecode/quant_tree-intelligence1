"""Research system: decision engine v2 (no look-ahead, exits), SEC parsers, news classification, reversal and
conviction rules, probability honesty (Wilson / insufficient data), day-trading liquidity, alerts grouping,
loss categorisation and the research API."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.services import alerts, company_research, confidence, conviction, daytrading, lessons, reversal, sec_intel
from app.services import decision_engine as de


def _frame(close: list[float], spread: float = 0.5) -> pd.DataFrame:
    c = np.array(close, dtype=float)
    idx = pd.date_range("2024-01-01", periods=len(c), freq="D", tz="UTC")
    return pd.DataFrame({"open": c, "high": c + spread, "low": c - spread, "close": c, "volume": 1e6}, index=idx)


def _with_feats(df: pd.DataFrame, atr: float = 1.0) -> pd.DataFrame:
    f = df.copy()
    f["atr14"], f["sma50"], f["macd_hist"] = atr, f["close"] - 10, 1.0
    return f


# ------------------------------------------------------------------ decision engine
def test_simulate_fills_next_open_and_stop_before_target() -> None:
    f = _with_feats(_frame([100.0] * 10))
    f.loc[f.index[3], ["high", "low"]] = [110.0, 90.0]  # bar touching both stop and target
    entries = pd.Series(False, index=f.index)
    entries.iloc[1] = True
    t = de.simulate(f, entries, de.EXITS_V2, cost_bps=0)
    assert len(t) == 1
    assert t[0]["entry_date"] == f.index[2]  # signal on bar 1 -> fill at the open of bar 2 (no look-ahead)
    assert t[0]["exit"] == "stop" and t[0]["r"] == pytest.approx(-1.0)  # pessimistic: stop assumed first


def test_simulate_one_position_at_a_time_and_open_trades_not_counted() -> None:
    f = _with_feats(_frame([100.0] * 30))
    entries = pd.Series(True, index=f.index)
    t = de.simulate(f, entries, de.EXITS_V1, cost_bps=0, max_hold=200)
    assert t == []  # flat prices never hit stop/target; the only trade is still open at the end -> not counted


def test_stats_expectancy_and_reliability() -> None:
    idx = pd.date_range("2024-01-01", periods=4, freq="ME", tz="UTC")
    trades = [{"r": r, "exit_date": d, "bars": 5, "exit": "target" if r > 0 else "stop", "cost_r": 0.02}
              for r, d in zip([2.0, -1.0, -1.0, 2.0], idx, strict=True)]
    s = de.stats(trades)
    assert s["n"] == 4 and s["win_rate"] == 0.5 and s["expectancy_r"] == pytest.approx(0.5)
    assert s["profit_factor"] == pytest.approx(2.0) and s["reliability"] == "insufficient"
    assert de.stats([])["n"] == 0


def test_verdict_rejects_worse_drawdown() -> None:
    mk = lambda e, dd, n=200: {"holdout": {"n": n, "expectancy_r": e, "expectancy_se": 0.01, "max_drawdown": dd}}  # noqa: E731
    bt = {"configs": {"v1": mk(-0.05, -0.5), "v1_gates": mk(0.02, -0.3), "v1_exits": mk(0.01, -0.7), "v2": mk(0.03, -0.4, 10)}}
    v = de.verdict(bt)
    assert v["per_config"]["v1_gates"]["accepted"] is True
    assert v["per_config"]["v1_exits"]["accepted"] is False  # higher expectancy but deeper drawdown
    assert v["per_config"]["v2"]["accepted"] is False  # fewer than 30 hold-out trades


# ------------------------------------------------------------------ SEC parsers / news
FORM4 = """<ownershipDocument><aff10b5One>0</aff10b5One>
<reportingOwner><reportingOwnerId><rptOwnerName>Doe Jane</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable><nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
<transactionCoding><transactionCode>S</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>1000</value></transactionShares><transactionPricePerShare><value>50</value></transactionPricePerShare>
<transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts></nonDerivativeTransaction></nonDerivativeTable>
<footnotes><footnote id="F1">Sold pursuant to a Rule 10b5-1 trading plan adopted on May 1.</footnote></footnotes></ownershipDocument>"""


def test_form4_10b5_1_sale_is_not_discretionary() -> None:
    tx = sec_intel.parse_form4(FORM4, {"filed": "2026-12-03", "url": "u"})
    assert len(tx) == 1
    t = tx[0]
    assert t["insider"] == "Doe Jane" and t["role"] == "CEO" and t["code"] == "S"
    assert t["value"] == 50_000 and t["plan_10b5_1"] is True and t["discretionary"] is False and t["acquired"] is False


def test_13g_parser_strips_namespaces() -> None:
    xml = ('<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g" xmlns:c="http://x"><formData>'
           "<coverPageHeaderReportingPersonDetails><reportingPersonName>Big Fund</reportingPersonName>"
           "<classPercent>7.5</classPercent></coverPageHeaderReportingPersonDetails></formData></edgarSubmission>")
    out = sec_intel.parse_13g_xml(xml)
    assert out["holders"][0] == {"name": "Big Fund", "percent": 7.5, "shares": None, "type": None}


def test_headline_classification_is_cautious() -> None:
    spec = company_research.classify_headline("Acme reportedly in talks to sign partnership with MegaCorp", "", "Some Blog")
    assert spec["speculative"] is True and spec["reliability"].startswith("speculative")
    mou = company_research.classify_headline("Acme signs memorandum of understanding for partnership", "", "PR Newswire")
    assert "Preliminary" in mou["business_impact"] or mou["preliminary"] is True
    assert "automatically" in mou["note"]


# ------------------------------------------------------------------ reversal / conviction
def _tech(early: int = 0, conf: list[str] | None = None) -> dict:
    return {"early": [{"key": f"e{i}", "label": "x", "text": ""} for i in range(early)],
            "confirmations": [{"key": k, "label": k, "text": ""} for k in (conf or [])]}


def test_reversal_needs_structural_confirmation_and_flags_value_traps() -> None:
    lows = {"dist_52w": 0.03, "dist_3y": 0.03, "dist_5y": None}
    assert reversal.classify(lows, _tech(conf=["rsi_divergence", "accumulation"]), {"classification": "stable"})["key"] == "early"
    assert reversal.classify(lows, _tech(conf=["higher_lows", "accumulation"]), {"classification": "stable"})["key"] == "confirmed"
    assert reversal.classify(lows, _tech(early=3, conf=["higher_lows"]), {"classification": "deteriorating"})["key"] == "value_trap"
    assert reversal.classify(lows, _tech(), None)["key"] == "none"
    assert "not a claim that the bottom is in" in reversal.classify(lows, _tech(), None)["disclaimer"]


def _comps(score: float, **over: float | None) -> dict:
    groups = {"company_quality": "fundamental", "financial_health": "fundamental", "relative_valuation": "fundamental",
              "management": "corporate", "developments": "corporate", "institutional": "corporate", "technical": "technical",
              "reversal": "technical", "market": "context", "risk_reward": "context"}
    return {k: {"label": k, "group": g, "score": over.get(k, score)} for k, g in groups.items()}


def test_conviction_caps_and_high_conviction_rules() -> None:
    assert conviction.total(_comps(80), "swing")["high_conviction"] is True
    t = conviction.total(_comps(80, financial_health=30), "swing")
    assert t["score"] <= 55 and not t["high_conviction"] and t["caps"]
    t = conviction.total(_comps(80, market=20), "swing")
    assert t["score"] <= 65 and not t["high_conviction"]
    t = conviction.total(_comps(80, technical=None, reversal=None, risk_reward=None, market=None), "swing")
    assert not t["high_conviction"]  # coverage below 70%
    assert "not a probability" in t["note"]


# ------------------------------------------------------------------ probability honesty
def test_probability_needs_enough_observations() -> None:
    p = confidence._prob(30, 60, "src", [])
    assert p["available"] is False and p["text"] == confidence.INSUFFICIENT and "probability" not in p
    p = confidence._prob(410, 1000, "src", [])
    assert p["available"] and p["probability"] == pytest.approx(0.41)
    lo, hi = p["ci95"]
    assert lo < 0.41 < hi and hi - lo < 0.07
    assert confidence.wilson(0, 0) == (0.0, 1.0)


# ------------------------------------------------------------------ day trading
def _daily(dv_per_day: float, price: float = 100.0, n: int = 30) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    c = price * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    idx = pd.date_range("2026-11-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": dv_per_day / c}, index=idx)


def test_liquidity_status_and_labels() -> None:
    assert daytrading.liquidity(_daily(2e9), 100)["status"] == "excellent"
    assert daytrading.liquidity(_daily(50e6), 100)["status"] == "moderate"
    poor = daytrading.liquidity(_daily(2e6, price=3), 3)
    assert poor["status"] == "poor" and poor["label"] == "Poor liquidity - avoid day trading"
    liq = daytrading.liquidity(_daily(2e9), 100)
    assert liq["order_book"]["available"] is False and liq["spread_measured"] is None


def test_session_levels_vwap_and_regular_hours() -> None:
    idx = pd.date_range("2026-12-17 09:30", periods=12, freq="5min", tz="America/New_York")
    m5 = pd.DataFrame({"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.0, "volume": 100.0}, index=idx)
    m5.iloc[-1, m5.columns.get_loc("volume")] = 0.0
    pre = pd.DataFrame({"open": 9.5, "high": 9.8, "low": 9.2, "close": 9.5, "volume": 50.0},
                       index=pd.date_range("2026-12-17 08:00", periods=3, freq="5min", tz="America/New_York"))
    allb = pd.concat([pre, m5]).sort_index()
    lv = daytrading.session_levels(allb)
    assert lv["vwap"] == pytest.approx(10.0) and lv["orb_complete"] and lv["premarket_high"] == pytest.approx(9.8)
    assert len(daytrading.regular(allb)) == 12


# ------------------------------------------------------------------ alerts / lessons
def _alert(level: str, passed: list[str] | None = None) -> dict:
    return {"key": "day:XYZ", "symbol": "XYZ", "horizon": "day_trading", "level": level, "title": "t", "link": "/day-trading",
            "payload": {"passed": passed or ["a"]}}


def test_alerts_group_repeats_and_notify_only_on_upgrade() -> None:
    from app.db import session_scope
    from app.models import Notification

    assert alerts.upsert("daytrading", [_alert("potential")])["notified"] == 1
    assert alerts.upsert("daytrading", [_alert("potential", ["a", "b"])])["notified"] == 0  # repeat: grouped
    assert alerts.upsert("daytrading", [_alert("watchlist")])["notified"] == 0  # downgrade: recorded, not notified
    assert alerts.upsert("daytrading", [_alert("confirmed")])["notified"] == 1  # upgrade: notified
    a = alerts.list_alerts()["alerts"][0]
    assert a["seen_count"] == 4 and [h["event"] for h in a["history"]] == ["created", "downgraded", "upgraded"]
    alerts.upsert("daytrading", [])
    assert alerts.list_alerts()["alerts"] == [] and alerts.list_alerts(active_only=False)["alerts"][0]["level"] == "expired"
    with session_scope() as s:
        assert s.query(Notification).count() == 2


def test_loss_categories() -> None:
    poor = {"r": -1.0, "ctx": {"gates_v2": {"failed": ["market_regime", "volume_confirmation"]}}}
    assert lessons.categorize(poor, False)[0] == "poor_trade"
    assert lessons.categorize({"r": 1.2, "ctx": {}}, False)[0] == "worked"
    assert lessons.categorize({"r": -1.0, "ctx": {}}, True)[0] == "unexpected_news"
    assert lessons.categorize({"r": -0.5, "ctx": {"gates_v2": {"failed": ["trend_strength"]}}}, False)[0] == "unsuitable_conditions"
    assert lessons.categorize({"r": -0.3, "ctx": {"mfe_r": 1.4}}, False)[0] == "good_entry_poor_exit"
    assert lessons.categorize({"r": -1.0, "ctx": {"gates_v2": {"failed": []}}}, False)[0] == "normal_uncertainty"


# ------------------------------------------------------------------ API
@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


def test_research_api_basics(client: TestClient) -> None:
    assert client.get("/api/research/alerts").json()["alerts"] == []
    assert client.get("/api/research/company/BAD!!").status_code == 400
    assert client.get("/api/research/history/secrets").status_code == 404
    acc = client.get("/api/research/accuracy").json()
    assert acc["overall"]["calls"] == 0 and acc["overall"]["accuracy"] is None
    p = client.get("/api/research/probability/engine").json()
    assert p["available"] is False and p["text"] == confidence.INSUFFICIENT
    ex = client.get("/api/explain/pe_ratio").json()
    assert ex["example"] and ex["simple"]


def _profile(pe: float | None, ps: float | None, fcfy: float | None, val: float) -> dict:
    r = {"financial_health": {"classification": "improving", "metrics": {"earnings_growth_yoy": 0.3}},
         "valuation": {"metrics": {"pe": {"current": pe}, "ps": {"current": ps}, "fcf_yield": {"current": fcfy}}}}
    comps = {"company_quality": {"score": 90}, "financial_health": {"score": 80}, "relative_valuation": {"score": val}}
    return conviction.long_term_profile(r, comps, {})


def test_cheap_vs_own_history_is_not_enough_to_be_undervalued() -> None:
    assert _profile(15, 5, 0.05, 90)["classification"] == "undervalued_quality"
    assert _profile(35, 12, 0.01, 90)["classification"] == "fairly_valued_quality"  # cheap vs history, high in absolute terms
    assert _profile(140, 70, 0.01, 95)["classification"] == "overvalued"  # extreme multiples


def _health_frame(fcf: float, ni: float) -> pd.DataFrame:
    idx = pd.date_range("2023-01-31", periods=40, freq="ME", tz="UTC")
    return pd.DataFrame({"revenue_ttm": np.linspace(600e9, 800e9, 40), "net_income_ttm": ni, "fcf_ttm": fcf,
                         "debt": 100e9, "cash": 50e9, "market_cap": 2e12, "price": 200.0}, index=idx)


def test_profitable_company_with_negative_fcf_is_not_distressed() -> None:
    assert company_research.financial_health(_health_frame(-45e9, 130e9))["classification"] != "financially_distressed"
    assert company_research.financial_health(_health_frame(-45e9, -10e9))["classification"] in ("financially_distressed", "structurally_weak")
