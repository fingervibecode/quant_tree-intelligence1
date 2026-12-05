"""HTTP-level tests through the real FastAPI app (lifespan included, scheduler disabled, no network)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


def test_health_and_security_headers(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["db"] is True
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"


def test_system_reports_integrations_without_leaking_secrets(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "finnhub_api_key", "SECRET-KEY-123")
    r = client.get("/api/system")
    assert r.status_code == 200
    body = r.text
    assert "SECRET-KEY-123" not in body
    assert r.json()["integrations"]["finnhub"] is True
    assert r.json()["database"]["ok"] is True


def test_settings_whitelist_and_size_limit(client: TestClient) -> None:
    assert client.put("/api/settings", json={"theme": "light", "timezone": "UTC"}).json()["theme"] == "light"
    assert client.get("/api/settings").json()["timezone"] == "UTC"
    assert client.put("/api/settings", json={"api_key": "x"}).status_code == 400
    assert client.put("/api/settings", json={"panels": {"x" * 30_000: True}}).status_code == 400


def test_quant_score_endpoint_and_validation(client: TestClient) -> None:
    r = client.post("/api/quant/score", json={"p": 0.6, "price": 0.5, "tau_hours": 1, "fee": 0.02})
    assert r.status_code == 200
    assert r.json()["score"] == pytest.approx((0.6 - 0.52) / 0.52)
    assert "label" in r.json()
    assert client.post("/api/quant/score", json={"p": 2, "price": 0.5, "tau_hours": 1}).status_code == 422


def test_montecarlo_endpoint_is_labeled_simulated(client: TestClient) -> None:
    r = client.post("/api/montecarlo", json={"n_paths": 500, "n_trades": 50})
    assert r.status_code == 200 and r.json()["label"].startswith("SIMULATED")
    assert client.post("/api/montecarlo", json={"price": 0.97, "fee": 0.05}).status_code == 400


def test_paper_portfolio_is_simulated_and_config_validates(client: TestClient) -> None:
    r = client.get("/api/paper")
    assert r.status_code == 200
    assert r.json()["label"].startswith("SIMULATED") and r.json()["account"]["simulated"] is True
    assert client.put("/api/paper/config", json={"fee_bps": 5, "slippage_bps": 2}).json()["fee_bps"] == 5
    assert client.put("/api/paper/config", json={"fee_bps": 9999, "slippage_bps": 2}).status_code == 422
    assert client.post("/api/paper/reset", json={"starting_balance": 2500}).json()["cash"] == 2500


def test_model_endpoints_report_not_ready_instead_of_inventing(client: TestClient) -> None:
    r = client.get("/api/models/BTC/prediction")
    assert r.status_code == 409
    assert client.get("/api/backtest/BTC").status_code == 400  # no trained model -> explicit error
    assert client.get("/api/stocks/NVDA/prediction").status_code == 409


def test_input_validation(client: TestClient) -> None:
    assert client.get("/api/crypto/not-an-asset!/quote").status_code in (400, 404)
    assert client.get("/api/stocks/BAD$$SYMBOL/quote").status_code == 400
    assert client.get("/api/research/correlations?window=5").status_code == 400


def test_empty_news_and_calendar(client: TestClient) -> None:
    r = client.get("/api/news")
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0
    assert client.get("/api/calendar").status_code == 200


def test_earnings_calendar_unavailable_without_key(client: TestClient) -> None:
    r = client.get("/api/stocks/earnings/calendar")
    assert r.status_code == 200 and r.json()["available"] is False and r.json()["items"] == []


def test_upstream_failure_returns_503_not_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import market

    async def down(asset: str, max_age: float = 5.0) -> dict:
        raise market.NoDataError("all providers failed")

    monkeypatch.setattr(market, "crypto_quote", down)
    r = client.get("/api/crypto/BTC/quote")
    assert r.status_code == 503 and "all providers failed" in r.json()["detail"]["reason"]


def test_unhandled_errors_are_safe(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import montecarlo

    def explode(prm: object) -> None:
        raise ZeroDivisionError("internal detail /secret/path")

    monkeypatch.setattr(montecarlo, "simulate", explode)
    r = TestClient(client.app, raise_server_exceptions=False).post("/api/montecarlo", json={"n_paths": 500})
    assert r.status_code == 500
    assert "secret" not in r.text and "error_id" in r.json()


def test_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 3)
    with TestClient(create_app()) as c:
        codes = [c.get("/api/settings").status_code for _ in range(5)]
        assert codes[:3] == [200, 200, 200] and codes[3] == 429
        assert c.get("/api/health").status_code == 200  # health checks exempt
