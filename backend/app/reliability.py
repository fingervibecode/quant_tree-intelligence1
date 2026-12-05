"""Reliability primitives: structured logging, retries with capped exponential backoff, circuit breakers,
component health registry and persistent error capture. Errors are recorded and surfaced, never hidden."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import sys
import time
import traceback
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

T = TypeVar("T")


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; every datetime we store is UTC, so re-attach it on read."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k in ("component", "provider", "job", "duration_ms"):
            if hasattr(record, k):
                payload[k] = getattr(record, k)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)


log = logging.getLogger("qti.reliability")


# ---------------------------------------------------------------- errors
class CircuitOpenError(RuntimeError):
    pass


class TransientError(RuntimeError):
    """An error worth retrying (timeouts, 5xx, 429)."""


@dataclass
class CircuitBreaker:
    name: str
    failure_threshold: int = 4
    reset_timeout: float = 60.0
    failures: int = 0
    state: str = "closed"  # closed | open | half_open
    opened_at: float = 0.0

    def allow(self) -> bool:
        if self.state == "open":
            if time.monotonic() - self.opened_at >= self.reset_timeout:
                self.state = "half_open"
                return True
            return False
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.state = "closed"

    def record_failure(self) -> None:
        self.failures += 1
        if self.state == "half_open" or self.failures >= self.failure_threshold:
            self.state = "open"
            self.opened_at = time.monotonic()


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
    retry_on: tuple[type[BaseException], ...] = (TransientError,),
) -> T:
    """Retry transient failures with capped exponential backoff + jitter. Bounded: never loops forever."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    last: BaseException | None = None
    for i in range(attempts):
        try:
            return await fn()
        except retry_on as e:  # noqa: PERF203
            last = e
            if i == attempts - 1:
                break
            delay = min(max_delay, base_delay * (2**i)) * (0.5 + random.random() / 2)
            await asyncio.sleep(delay)
    assert last is not None
    raise last


# ---------------------------------------------------------------- health registry
@dataclass
class ComponentHealth:
    name: str
    kind: str
    status: str = "unknown"  # ok | degraded | down | unknown | disabled
    last_success: datetime | None = None
    last_failure: datetime | None = None
    last_error: str | None = None
    error_count: int = 0
    consecutive_failures: int = 0
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "status": self.status,
            "last_success": self.last_success.isoformat() if self.last_success else None,
            "last_failure": self.last_failure.isoformat() if self.last_failure else None,
            "last_error": self.last_error,
            "error_count": self.error_count,
            "consecutive_failures": self.consecutive_failures,
            "detail": self.detail,
        }


class HealthRegistry:
    def __init__(self) -> None:
        self._c: dict[str, ComponentHealth] = {}
        self.recent_errors: deque[dict[str, Any]] = deque(maxlen=200)
        self.breakers: dict[str, CircuitBreaker] = {}

    def get(self, name: str, kind: str = "component") -> ComponentHealth:
        if name not in self._c:
            self._c[name] = ComponentHealth(name=name, kind=kind)
        return self._c[name]

    def breaker(self, name: str, **kw: Any) -> CircuitBreaker:
        if name not in self.breakers:
            self.breakers[name] = CircuitBreaker(name=name, **kw)
        return self.breakers[name]

    def success(self, name: str, kind: str = "component", **detail: Any) -> None:
        c = self.get(name, kind)
        c.status = "ok"
        c.last_success = utcnow()
        c.consecutive_failures = 0
        c.detail.update(detail)

    def disabled(self, name: str, kind: str, reason: str) -> None:
        c = self.get(name, kind)
        c.status = "disabled"
        c.detail["reason"] = reason

    def failure(self, name: str, exc: BaseException | str, kind: str = "component", **ctx: Any) -> None:
        c = self.get(name, kind)
        c.last_failure = utcnow()
        c.error_count += 1
        c.consecutive_failures += 1
        msg = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
        c.last_error = msg[:500]
        c.status = "down" if c.consecutive_failures >= 3 else "degraded"
        entry = {
            "ts": c.last_failure.isoformat(),
            "component": name,
            "error_type": "message" if isinstance(exc, str) else type(exc).__name__,
            "message": msg[:1000],
            "context": ctx,
        }
        self.recent_errors.appendleft(entry)
        log.warning("component failure", extra={"component": name})
        _persist_error(entry, exc)

    def snapshot(self) -> list[dict[str, Any]]:
        return [c.as_dict() for c in sorted(self._c.values(), key=lambda x: (x.kind, x.name))]


def _persist_error(entry: dict[str, Any], exc: BaseException | str) -> None:
    """Best-effort durable error record. A DB failure here is logged, not raised (avoid error loops)."""
    try:
        from app.db import session_scope
        from app.models import ErrorEvent

        ctx = dict(entry.get("context") or {})
        if isinstance(exc, BaseException):
            ctx["traceback"] = "".join(traceback.format_exception(exc))[-4000:]
        with session_scope() as s:
            s.add(
                ErrorEvent(
                    component=entry["component"],
                    error_type=entry["error_type"],
                    message=entry["message"],
                    context=json.loads(json.dumps(ctx, default=str)),
                )
            )
    except Exception:  # noqa: BLE001
        log.exception("could not persist error event")


health = HealthRegistry()
