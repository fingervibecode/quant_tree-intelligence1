"""QUANT TREE INTELLIGENCE API - research & paper-trading only. This service never places real orders, never
connects wallets and never requests private keys."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app import scheduler
from app.api import (
    agent_api,
    crypto,
    intel_api,
    models_api,
    news_api,
    paper_api,
    quant_api,
    research_api,
    skills11_api,
    stocks_api,
    system,
)
from app.config import get_settings
from app.db import create_all, init_engine
from app.providers.http import close_client
from app.reliability import configure_logging, health
from app.services import broker

log = logging.getLogger("qti.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    init_engine()
    create_all()
    scheduler.seed_watchlist()
    broker.recover_inflight()
    tasks: list[asyncio.Task[None]] = []
    if get_settings().scheduler_enabled:
        tasks = scheduler.start()
    health.success("backend", kind="service")
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await close_client()


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title="QUANT TREE INTELLIGENCE API",
        version="0.1.0",
        description="Quantitative market research & SIMULATED paper trading. No real-money execution.",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(GZipMiddleware, minimum_size=2000)
    app.add_middleware(
        CORSMiddleware, allow_origins=cfg.cors_origin_list, allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"],
    )

    buckets: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Simple per-client sliding-window rate limit (per process). Health checks exempt.
        if request.url.path not in ("/api/health",):
            ip = request.client.host if request.client else "unknown"
            q = buckets[ip]
            now = time.monotonic()
            while q and now - q[0] > 60:
                q.popleft()
            limit = cfg.rate_limit_per_minute
            if len(q) >= limit:
                return JSONResponse({"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "30"})
            q.append(now)
            if len(buckets) > 10_000:
                buckets.clear()
        t0 = time.monotonic()
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Response-Time-ms"] = f"{(time.monotonic() - t0) * 1000:.0f}"
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "invalid request", "errors": exc.errors()[:5]}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        err_id = uuid.uuid4().hex[:10]
        health.failure("api", exc, kind="service", path=request.url.path, error_id=err_id)
        log.exception("unhandled error %s", err_id)
        # Safe message: no stack traces or internals leak to clients.
        return JSONResponse({"detail": "internal error", "error_id": err_id}, status_code=500)

    for r in (system.router, crypto.router, models_api.router, quant_api.router, news_api.router, paper_api.router,
              stocks_api.router, agent_api.router, intel_api.router, research_api.router,
              skills11_api.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
