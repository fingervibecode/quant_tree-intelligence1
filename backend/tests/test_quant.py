from __future__ import annotations

import pytest

from app.services.montecarlo import MCParams, sensitivity, simulate
from app.services.quant import capital_turnover, kalshi_fee, uncertainty_haircut


@pytest.mark.parametrize(("price", "n", "fee"), [(0.5, 1, 0.02), (0.5, 100, 1.75), (0.01, 1, 0.01), (0.99, 10, 0.01), (0.3, 3, 0.05)])
def test_kalshi_fee_rounds_up_to_the_cent(price: float, n: float, fee: float) -> None:
    assert kalshi_fee(price, n) == pytest.approx(fee)


def test_capital_turnover_formula() -> None:
    r = capital_turnover(0.6, 0.5, 2.0, fee=0.02, slippage=0.01)
    c = 0.53
    assert r.cost == pytest.approx(c)
    assert r.score == pytest.approx((0.6 - c) / (c * 2.0))
    assert r.expected_value == pytest.approx(0.6 - c)
    assert r.break_even_probability == pytest.approx(c)


def test_uncertainty_haircut_can_remove_positive_ev() -> None:
    r = capital_turnover(0.56, 0.5, 1.0, fee=0.02, uncertainty=0.05)
    assert r.expected_value > 0 > r.expected_value_conservative
    assert "not robust" in r.observation
    assert uncertainty_haircut(0.03, 0.04) == pytest.approx(0.05)


@pytest.mark.parametrize("kw", [{"p": 1.2, "price": 0.5, "tau_hours": 1}, {"p": 0.5, "price": 1.0, "tau_hours": 1},
                                {"p": 0.5, "price": 0.5, "tau_hours": 0}, {"p": 0.5, "price": 0.5, "tau_hours": 1, "uncertainty": -1}])
def test_capital_turnover_validates(kw: dict) -> None:
    with pytest.raises(ValueError):
        capital_turnover(**kw)


def test_monte_carlo_is_labeled_reproducible_and_consistent() -> None:
    prm = MCParams(n_paths=2000, n_trades=100, seed=7)
    a, b = simulate(prm), simulate(MCParams(n_paths=2000, n_trades=100, seed=7))
    assert a["label"].startswith("SIMULATED")
    assert a["stats"] == b["stats"]
    s = a["stats"]
    assert 0 <= s["p_loss"] <= 1 and s["return_ci90"][0] <= s["median_return"] <= s["return_ci90"][1]
    fan = a["fan"]
    assert all(fan["p5"][i] <= fan["p50"][i] <= fan["p95"][i] for i in range(len(fan["x"])))


def test_monte_carlo_negative_edge_loses_money() -> None:
    bad = simulate(MCParams(p_est=0.45, price=0.5, n_paths=2000, n_trades=200, error_sd=0.0))
    assert bad["theoretical_ev_per_contract"] < 0
    assert bad["stats"]["median_return"] < 0


def test_monte_carlo_rejects_impossible_inputs() -> None:
    with pytest.raises(ValueError):
        simulate(MCParams(price=0.99, fee=0.02))  # cost >= $1 payout
    with pytest.raises(ValueError):
        simulate(MCParams(n_paths=50))


def test_sensitivity_grid_shape() -> None:
    out = sensitivity(MCParams(n_paths=200, n_trades=20))
    assert set(out["grids"]) == {"fee", "slippage", "error_sd", "bias"}
    assert all(len(v) == 5 for v in out["grids"].values())
