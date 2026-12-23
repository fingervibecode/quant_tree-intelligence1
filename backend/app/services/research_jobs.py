"""Background orchestration for the research system: run scans, raise grouped alerts and record predictions for
later accuracy tracking. Nothing here places orders."""

from __future__ import annotations

from typing import Any

from app.reliability import health
from app.services import (
    alerts,
    benchmark,
    confidence,
    conviction,
    daytrading,
    forensics,
    intel_store,
    lessons,
    market_hours,
    market_regime,
    reversal,
)


async def job_regime() -> dict[str, Any]:
    r = await market_regime.detect(force=True)
    return {"regime": (r.get("regime") or {}).get("key")}


async def job_daytrading() -> dict[str, Any]:
    st = market_hours.status(market_hours.PRIMARY_US)
    if st["state"] != "regular" and intel_store.latest("daytrading"):
        return {"skipped": f"market {st['state']}"}
    scan = await daytrading.scan(force=True)
    res = alerts.upsert("daytrading", alerts.from_daytrading(scan))
    rk = ((scan.get("market") or {}).get("regime") or {}).get("key", "")
    for o in scan.get("opportunities", []):
        if o["status"] == "confirmed" and st["state"] == "regular":
            confidence.record("daytrading", o["symbol"], "bullish", 1, o["price"], timeframe="5m",
                              strategy="intraday_pullback", regime=rk, score=o["setup_quality"])
    return {"opportunities": len(scan.get("opportunities", [])), "alerts": res}


async def job_conviction() -> dict[str, Any]:
    out: dict[str, Any] = {}
    bt = intel_store.latest(forensics.BACKTEST_KIND)
    p_v2 = confidence.from_engine_backtest(bt)
    for horizon, days in (("swing", 20), ("long_term", 60)):
        rank = await conviction.rank(horizon, force=True)
        out[horizon] = alerts.upsert(f"conviction_{horizon}", alerts.from_conviction(rank))
        rk = (rank.get("regime") or {}).get("key", "")
        for x in rank.get("ranked", []):
            if x.get("price") is None:
                continue
            gates_ok = bool((x.get("gates") or {}).get("passed"))
            prob = p_v2.get("probability") if (horizon == "swing" and gates_ok and p_v2.get("available")) else None
            confidence.record(f"conviction_{horizon}", x["symbol"], "bullish" if x["total"]["high_conviction"] else "neutral",
                              days, float(x["price"]), strategy=f"conviction_{horizon}", regime=rk,
                              score=x["total"]["score"], probability=prob)
    return out


async def job_reversal() -> dict[str, Any]:
    scan = await reversal.scan(force=True)
    return alerts.upsert("reversal", alerts.from_reversal(scan))


async def job_research_daily() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, coro in (("backtest", forensics.engine_backtest()), ("forensics", forensics.investigate()),
                       ("lessons", lessons.build()), ("benchmark", benchmark.report(force=True))):
        try:
            r = await coro
            out[name] = "ok" if name != "lessons" else r
        except Exception as e:  # noqa: BLE001
            health.failure(f"research:{name}", e, kind="job")
            out[name] = f"error: {e}"[:120]
    out["predictions"] = confidence.resolve_due()
    return out


async def job_skills11() -> dict[str, Any]:
    """11SKILL discovery: all skills over day-trading instruments, stocks, ETFs and funds (research only)."""
    from app.services.skills11 import discovery

    d = await discovery.run(force=True)
    return {"assets": len(d.get("assets", [])), "duration_s": d.get("duration_s")}


async def job_skills11_daily() -> dict[str, Any]:
    """House disclosures, Time Machine calibration and the rule validation (design vs hold-out)."""
    import asyncio

    from app.services.skills11 import pelosi, performance

    out: dict[str, Any] = {}
    for name, fn in (("pelosi", lambda: pelosi.refresh()), ("tm_calibration", lambda: performance.resolve_tm())):
        try:
            r = await fn()
            out[name] = {k: v for k, v in r.items() if k in ("parsed_new", "resolved", "errors")}
        except Exception as e:  # noqa: BLE001
            health.failure(f"skills11:{name}", e, kind="job")
            out[name] = f"error: {e}"[:120]
    try:
        await asyncio.to_thread(performance.rule_validation, True)
        out["rule_validation"] = "ok"
    except Exception as e:  # noqa: BLE001
        health.failure("skills11:rules", e, kind="job")
    return out
