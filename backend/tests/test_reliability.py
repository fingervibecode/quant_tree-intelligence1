from __future__ import annotations

import pytest

from app import scheduler
from app.db import session_scope
from app.models import ErrorEvent
from app.reliability import CircuitBreaker, HealthRegistry, TransientError, retry_async


async def test_retry_recovers_from_transient_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.reliability.asyncio.sleep", _no_sleep)
    calls = {"n": 0}

    async def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise TransientError("503")
        return "ok"

    assert await retry_async(flaky, attempts=3) == "ok"
    assert calls["n"] == 3


async def test_retry_is_bounded_and_does_not_retry_permanent_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.reliability.asyncio.sleep", _no_sleep)
    calls = {"n": 0}

    async def always() -> None:
        calls["n"] += 1
        raise TransientError("down")

    with pytest.raises(TransientError):
        await retry_async(always, attempts=4)
    assert calls["n"] == 4

    async def permanent() -> None:
        calls["n"] += 1
        raise ValueError("bad request")

    calls["n"] = 0
    with pytest.raises(ValueError):
        await retry_async(permanent, attempts=4)
    assert calls["n"] == 1


async def _no_sleep(_: float) -> None:
    return None


def test_circuit_breaker_opens_and_half_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    t = {"now": 0.0}
    monkeypatch.setattr("app.reliability.time.monotonic", lambda: t["now"])
    cb = CircuitBreaker("p", failure_threshold=2, reset_timeout=10)
    cb.record_failure()
    assert cb.allow()
    cb.record_failure()
    assert cb.state == "open" and not cb.allow()
    t["now"] = 11
    assert cb.allow() and cb.state == "half_open"
    cb.record_failure()  # a failed trial re-opens immediately
    assert cb.state == "open"
    t["now"] = 22
    assert cb.allow()
    cb.record_success()
    assert cb.state == "closed" and cb.failures == 0


def test_health_registry_degrades_then_marks_down_and_persists_errors() -> None:
    h = HealthRegistry()
    h.success("feed:x", kind="feed")
    h.failure("feed:x", RuntimeError("boom"), kind="feed")
    assert h.get("feed:x").status == "degraded"
    h.failure("feed:x", "again", kind="feed")
    h.failure("feed:x", "again", kind="feed")
    assert h.get("feed:x").status == "down"
    h.success("feed:x", kind="feed")
    assert h.get("feed:x").status == "ok" and h.get("feed:x").consecutive_failures == 0
    with session_scope() as s:
        rows = s.query(ErrorEvent).filter(ErrorEvent.component == "feed:x").all()
        assert len(rows) == 3
        assert "traceback" in rows[0].context or "traceback" in rows[-1].context


def test_job_lease_prevents_duplicate_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert scheduler.acquire("job-a", ttl=60)
    assert scheduler.acquire("job-a", ttl=60)  # same owner may renew
    monkeypatch.setattr(scheduler, "OWNER", "other-host:1")
    assert not scheduler.acquire("job-a", ttl=60)  # another worker is blocked while the lease is valid
    monkeypatch.undo()
    scheduler.release("job-a", success=True)
    monkeypatch.setattr(scheduler, "OWNER", "other-host:1")
    assert scheduler.acquire("job-a", ttl=60)  # released lease can be taken over


async def test_run_job_records_failures_without_raising() -> None:
    async def boom() -> None:
        raise RuntimeError("provider exploded")

    await scheduler.run_job("job-fail", boom, timeout=5)
    st = scheduler.job_state["job-fail"]
    assert st["ok"] is False and "provider exploded" in st["error"]

    async def fine() -> dict:
        return {"n": 1}

    await scheduler.run_job("job-ok", fine, timeout=5)
    assert scheduler.job_state["job-ok"]["ok"] is True
