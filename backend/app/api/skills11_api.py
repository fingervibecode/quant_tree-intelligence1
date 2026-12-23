"""11SKILL intelligence center endpoints. Read-only research: nothing here places, queues or sends an order."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.common import clean
from app.providers.stocks import normalize_symbol
from app.services import intel_store
from app.services.skills11 import discovery, funds, pelosi, performance, registry

router = APIRouter(prefix="/skills11", tags=["11skill"])
_refresh: asyncio.Task[Any] | None = None


def _doc() -> dict[str, Any]:
    return intel_store.latest("skill11_discovery") or {}


def _slim(a: dict[str, Any]) -> dict[str, Any]:
    c = a["consensus"]
    return {"symbol": a["symbol"], "name": a["name"], "asset_class": a["asset_class"], "category": a["category"],
            "subcategories": a.get("subcategories", []), "horizon": a["horizon"], "horizon_label": a["horizon_label"],
            "price": a.get("price"), "score": c["score"], "classification": c["classification"],
            "classification_label": c["classification_label"], "conclusion_label": c["conclusion_label"],
            "coverage": c["coverage"], "supporting": [s["skill"] for s in c["supporting"]],
            "contradicting": [s["skill"] for s in c["contradicting"]], "critical": bool(c["critical"]),
            "why": (c["why"] or [""])[0], "entry_status": ((a.get("day") or {}).get("entry") or {}).get("status")}


@router.get("/overview")
async def overview() -> dict[str, Any]:
    d = _doc()
    return clean({"skills": registry.public(), "status": d.get("skills", []), "generated_at": d.get("generated_at"),
                  "counts": d.get("counts"), "regime": d.get("regime"), "top": d.get("top"),
                  "top_message": d.get("top_message"), "rankings": d.get("rankings"),
                  "data_labels": d.get("data_labels"), "disclaimer": d.get("disclaimer"),
                  "refreshing": bool(_refresh and not _refresh.done()), "excluded": d.get("excluded", []),
                  "source": {"repo": registry.SOURCE_REPO, "commit": registry.SOURCE_COMMIT, "licence": registry.LICENCE},
                  "pdf_parsing": d.get("pdf_parsing")})


@router.get("/assets")
async def assets(horizon: str | None = Query(None, pattern="^(day|long)$"),
                 asset_class: str | None = Query(None, pattern="^(stock|etf|fund)$"),
                 category: str | None = None) -> dict[str, Any]:
    d = _doc()
    xs = [a for a in d.get("assets", []) if (not horizon or a["horizon"] == horizon)
          and (not asset_class or a["asset_class"] == asset_class)
          and (not category or category in a.get("subcategories", []) or a["category"] == category)]
    cats = sorted({c for a in d.get("assets", []) for c in a.get("subcategories", [])})
    return clean({"generated_at": d.get("generated_at"), "assets": [_slim(a) for a in
                                                                     sorted(xs, key=lambda a: -a["consensus"]["score"])],
                  "categories": cats, "note": "Day-trading and long-term scores are separate scales; never compare them."})


@router.get("/top")
async def top() -> dict[str, Any]:
    """Full research views of the top AI-discovered opportunities (separately for day trading and long-term)."""
    d = _doc()
    by = {(a["symbol"], a["horizon"]): a for a in d.get("assets", [])}
    out = {h: [by[(x["symbol"], h)] for x in (d.get("top") or {}).get(h, []) if (x["symbol"], h) in by]
           for h in ("day", "long")}
    return clean({"generated_at": d.get("generated_at"), "day": out["day"], "long": out["long"],
                  "message": d.get("top_message"),
                  "note": "Research candidates, not guaranteed signals. Day-trading and long-term scores are separate scales."})


@router.get("/asset/{symbol}")
async def asset(symbol: str) -> dict[str, Any]:
    try:
        sym = normalize_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    r = await discovery.asset_detail(sym)
    if r is None:
        raise HTTPException(404, f"{sym} is not in the latest 11SKILL scan.")
    return clean(r)


@router.post("/refresh")
async def refresh() -> dict[str, Any]:
    """Start a full re-scan in the background (takes several minutes)."""
    global _refresh
    if _refresh and not _refresh.done():
        return {"started": False, "message": "A scan is already running."}
    _refresh = asyncio.create_task(discovery.run(force=True))
    return {"started": True, "message": "Scan started; results appear when it finishes."}


@router.get("/performance")
async def perf() -> dict[str, Any]:
    return clean({"skills": performance.stats(), "timemachine": performance.tm_calibration(),
                  "rules": intel_store.latest("skill11_rule_validation")})


@router.get("/pelosi")
async def disclosures() -> dict[str, Any]:
    return clean(intel_store.latest("pelosi_index") or {"filings": [], "trades": [], "message": "Not loaded yet."})


@router.get("/funds/catalog")
async def catalog() -> dict[str, Any]:
    return {"catalog": funds.CATALOG, "note": "Instruments without reliable data are excluded at scan time."}


@router.get("/alerts")
async def skill_alerts() -> dict[str, Any]:
    from app.services import alerts

    a = alerts.list_alerts(active_only=False, limit=300)
    items = [x for x in a.get("alerts", []) if x.get("source") == "11skill"][:60]
    return clean({"alerts": items})


__all__ = ["router", "pelosi"]
