"""Test configuration: an isolated SQLite database and model directory per test session, the scheduler off,
and no real network access (tests marked `network` are deselected by default)."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="qti-tests-"))
os.environ["QTI_DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["QTI_MODEL_DIR"] = str(_TMP / "models")
os.environ["QTI_SCHEDULER_ENABLED"] = "false"
os.environ["QTI_FINNHUB_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app import db  # noqa: E402
from app.providers.base import Bar  # noqa: E402


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:  # noqa: ARG001
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def fresh_db() -> Iterator[None]:
    """Every test gets empty tables."""
    db.init_engine(os.environ["QTI_DATABASE_URL"])
    from app import models  # noqa: F401

    db.Base.metadata.drop_all(db.get_engine())
    db.create_all()
    yield
    db.get_engine().dispose()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Fail loudly if a unit test tries to reach the internet."""
    if request.node.get_closest_marker("network"):
        return
    import httpx

    async def blocked(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access attempted in a unit test")

    monkeypatch.setattr(httpx.AsyncClient, "send", blocked)


def make_bars(n: int, start: datetime | None = None, step_min: int = 5, seed: int = 0, price: float = 100.0,
              vol: float = 0.002) -> list[Bar]:
    """Synthetic geometric random-walk OHLCV bars (test data only)."""
    rng = np.random.default_rng(seed)
    start = start or datetime(2026, 1, 1, tzinfo=UTC)
    out: list[Bar] = []
    p = price
    for i in range(n):
        o = p
        c = o * float(np.exp(rng.normal(0, vol)))
        h = max(o, c) * (1 + abs(rng.normal(0, vol / 3)))
        lo = min(o, c) * (1 - abs(rng.normal(0, vol / 3)))
        out.append(Bar(start + timedelta(minutes=step_min * i), o, h, lo, c, float(rng.uniform(1, 10))))
        p = c
    return out


def bars_frame(bars: list[Bar]) -> pd.DataFrame:
    return pd.DataFrame([{"ts": pd.Timestamp(b.ts), "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                          "volume": b.volume} for b in bars]).set_index("ts")
