"""Shared resilient HTTP access for all providers: timeouts, retries, circuit breaker, health reporting,
per-provider minimum request spacing (rate-limit courtesy) and short TTL caching."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from app.config import get_settings
from app.reliability import CircuitOpenError, TransientError, health, retry_async

_client: httpx.AsyncClient | None = None
_last_call: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}
_cache: dict[str, tuple[float, Any]] = {}

DEFAULT_UA = "QuantTreeIntelligence/0.1 (open-source research dashboard)"

MIN_INTERVAL = {  # seconds between requests per provider
    "coinbase": 0.12,
    "kraken": 1.0,
    "okx": 0.2,
    "yahoo": 0.4,
    "sec": 0.15,  # SEC fair access: <= 10 req/s
    "fred": 0.5,
    "finnhub": 1.1,
    "kalshi": 0.2,
    "coingecko": 2.5,  # public API, low rate limit
    "solana_rpc": 1.0,
}


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(get_settings().http_timeout_seconds),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_UA},
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def reset_cache() -> None:
    _cache.clear()


async def _throttle(provider: str) -> None:
    gap = MIN_INTERVAL.get(provider, 0.0)
    if gap <= 0:
        return
    lock = _locks.setdefault(provider, asyncio.Lock())
    async with lock:
        wait = _last_call.get(provider, 0.0) + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call[provider] = time.monotonic()


async def fetch(
    provider: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    as_json: bool = True,
    cache_ttl: float = 0.0,
    attempts: int = 3,
) -> Any:
    """GET with retry/backoff on transient errors. Raises on failure: callers decide on fallback;
    nothing here ever substitutes invented data."""
    key = f"{url}|{sorted((params or {}).items())}|{as_json}"
    if cache_ttl > 0:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < cache_ttl:
            return hit[1]

    br = health.breaker(provider)
    if not br.allow():
        raise CircuitOpenError(f"circuit open for {provider}")

    async def _once() -> Any:
        await _throttle(provider)
        try:
            r = await client().get(url, params=params, headers=headers)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise TransientError(f"{provider} transport error: {type(e).__name__}") from e
        if r.status_code == 429 or r.status_code >= 500:
            raise TransientError(f"{provider} HTTP {r.status_code}")
        r.raise_for_status()
        return r.json() if as_json else r.text

    try:
        data = await retry_async(_once, attempts=attempts)
    except Exception as e:
        br.record_failure()
        health.failure(f"provider:{provider}", e, kind="provider", url=url.split("?")[0])
        raise
    br.record_success()
    health.success(f"provider:{provider}", kind="provider", circuit=br.state)
    if cache_ttl > 0:
        _cache[key] = (time.monotonic(), data)
    return data
