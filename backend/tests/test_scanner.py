"""Scanner universe/query, opportunities, watchlist discovery and the new API endpoints (no network)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.main import create_app
from app.models import (
    Notification,
    ScanSnapshot,
    TradeOrder,
    UniverseSymbol,
    Watchlist,
    WatchlistInfo,
)
from app.reliability import utcnow
from app.services import agent, scanner, signals
from tests.test_agent import trend_df


def _seed(sym: str, name: str, sector: str, shares: float, seed: int, drift: float = 0.0015) -> dict[str, Any]:
    df = trend_df(seed=seed, drift=drift)
    m = signals.metrics(df)
    sc = signals.score(m)
    with session_scope() as s:
        s.add(UniverseSymbol(symbol=sym, name=name, exchange="Nasdaq", cik=seed, sector=sector, shares_outstanding=shares))
        s.add(ScanSnapshot(symbol=sym, as_of=df.index[-1].to_pydatetime(), price=m["price"], metrics={**m, "score_detail": sc},
                           score=sc["score"], scanned_at=utcnow()))
    return {"metrics": m, "score": sc}


def test_sector_for_sic() -> None:
    assert scanner.sector_for_sic(3674) == "Information Technology"
    assert scanner.sector_for_sic(7372) == "Information Technology"
    assert scanner.sector_for_sic(2834) == "Health Care"
    assert scanner.sector_for_sic(6022) == "Financials"
    assert scanner.sector_for_sic(6798) == "Real Estate"
    assert scanner.sector_for_sic(None) is None


def test_query_filters_sort_and_search() -> None:
    _seed("AAA", "Alpha Semiconductors", "Information Technology", 1e9, 1)
    _seed("BBB", "Beta Bank", "Financials", 1e6, 2)
    _seed("DDD", "Delta Falling", "Energy", 5e8, 3, drift=-0.002)
    r = scanner.query()
    assert r["total"] == 3 and r["items"][0]["score"] >= r["items"][-1]["score"]
    assert scanner.query(sector="Financials")["total"] == 1
    big = scanner.query(min_cap=1e10)
    assert [i["symbol"] for i in big["items"]] == ["AAA"] or all(i["market_cap"] >= 1e10 for i in big["items"])
    assert scanner.query(trend="downtrend")["items"][0]["symbol"] == "DDD"
    assert scanner.query(above_sma200=True)["total"] >= 1
    assert scanner.query(q="beta")["items"][0]["symbol"] == "BBB"
    assert scanner.search_universe("alp")[0]["symbol"] == "AAA"
    with pytest.raises(ValueError):
        scanner.query(sort="drop table")
    cov = scanner.coverage()
    assert cov["universe"] == 3 and cov["scanned"] == 3


def test_analysis_has_ten_points_and_labels() -> None:
    d = _seed("AAA", "Alpha", "Information Technology", 1e9, 1)
    a = scanner.build_analysis("AAA", d["metrics"], d["score"], [], None, None, {"name": "Alpha"})
    assert [p["n"] for p in a["points"]] == list(range(1, 11))
    assert all(p["kind"] in ("fact", "estimate", "interpretation", "unavailable") for p in a["points"])
    lv = a["levels"]
    assert lv["stop"] < a["price"] < lv["target_2"] and lv["risk_reward_t1"] > 0


def test_discovery_adds_to_watchlist_without_buying() -> None:
    d = _seed("AAA", "Alpha", "Information Technology", 1e9, 1)
    a = scanner.build_analysis("AAA", d["metrics"], d["score"], [], None, None, None)
    assert scanner.discover("AAA", a) is True
    assert scanner.discover("AAA", a) is False  # already there
    with session_scope() as s:
        assert s.get(Watchlist, "AAA") is not None
        info = s.get(WatchlistInfo, "AAA")
        assert info is not None and info.source == "ai_discovery" and info.reason
        assert s.scalars(select(Notification).where(Notification.kind == "watchlist")).first() is not None
        assert not s.scalars(select(TradeOrder)).all()
    # Watchlist membership from discovery alone never makes it an agent candidate (only its own scan score could).
    with session_scope() as s:
        snap = s.get(ScanSnapshot, "AAA")
        assert snap is not None
        snap.score = None
    assert "AAA" not in agent.candidate_symbols()


def test_watchlist_status_updates() -> None:
    d = _seed("AAA", "Alpha", "Information Technology", 1e9, 1)
    a = scanner.build_analysis("AAA", d["metrics"], d["score"], [], None, None, None)
    scanner.discover("AAA", a)
    with session_scope() as s:
        snap = s.get(ScanSnapshot, "AAA")
        assert snap is not None
        snap.price = a["levels"]["stop"] * 0.9
    assert scanner.update_watchlist_status() == 1
    with session_scope() as s:
        info = s.get(WatchlistInfo, "AAA")
        assert info is not None and info.status == "invalidated"


def test_next_batch_prioritizes_watchlist_then_size() -> None:
    with session_scope() as s:
        s.add(Watchlist(symbol="ZZZ", kind="equity"))
        s.add(UniverseSymbol(symbol="BIG", name="Big", exchange="NYSE", shares_outstanding=1e10))
        s.add(UniverseSymbol(symbol="SMALL", name="Small", exchange="NYSE", shares_outstanding=1e5))
    assert scanner.next_batch(3) == ["ZZZ", "BIG", "SMALL"]


# ------------------------------------------------------------------ API
def test_chart_analysis_endpoint_returns_candle_list(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: the analysis' bar count must not overwrite the candle list the chart draws."""
    from app.providers.base import Bar
    from app.services import market

    df = trend_df(n=120, seed=4)
    bars = [Bar(ts=ts.to_pydatetime(), open=r.open, high=r.high, low=r.low, close=r.close, volume=r.volume)
            for ts, r in df.iterrows()]

    async def fake(symbol: str, interval: str, asset_class: str, limit: int = 300) -> dict[str, Any]:
        return {"bars": bars, "source": "fixture", "quality": "historical"}

    monkeypatch.setattr(market, "live_candles", fake)
    r = client.get("/api/chart-analysis/AAA?interval=1d")
    assert r.status_code == 200, r.text
    j = r.json()
    assert isinstance(j["bars"], list) and len(j["bars"]) == 120 and j["bar_count"] == 120
    assert {"t", "o", "h", "l", "c", "v"} <= set(j["bars"][0])
    assert j["source"] == "fixture" and "structure" in j


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


def test_api_endpoints_basic(client: TestClient) -> None:
    r = client.get("/api/market/hours")
    assert r.status_code == 200 and r.json()["primary"]["exchange"] == "XNYS"
    st = client.get("/api/agent/status").json()
    assert st["mode"] == "paper" and st["live_trading_enabled"] is False and st["simulated"] is True
    assert client.post("/api/agent/pause", json={"paused": True}).json()["paused"] is True
    assert client.post("/api/agent/pause", json={"paused": False}).json()["paused"] is False
    assert client.get("/api/agent/decisions").json()["items"] == []
    assert client.get("/api/orders").json()["items"] == []
    assert client.get("/api/orders?status=bogus").status_code == 422
    assert client.get("/api/agent/positions?status=closed").status_code == 200
    n = client.get("/api/notifications").json()
    assert n["unread"] >= 1  # pause/resume notifications
    client.post("/api/notifications/read")
    assert client.get("/api/notifications").json()["unread"] == 0
    assert client.get("/api/explain/rsi").json()["topic"] == "rsi"
    assert client.get("/api/explain/whatever").status_code == 404
    ask = client.post("/api/assistant/ask", json={"question": "what is rsi"}).json()
    assert ask["ai_enabled"] is False
    assert client.get("/api/scanner").json()["total"] == 0
    assert client.get("/api/scanner?sort=nope").status_code == 400
    assert client.get("/api/opportunities").json()["items"] == []
    assert client.get("/api/news/intelligence").status_code == 200
    assert client.post("/api/agent/reset", json={"starting_balance": 50000}).json()["simulated"] is True
    assert client.post("/api/agent/reset", json={"starting_balance": 5}).status_code == 422
