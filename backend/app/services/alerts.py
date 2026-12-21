"""Intelligent opportunity alerts with three levels:
  1. WATCHLIST ALERT       - an interesting setup is developing;
  2. POTENTIAL OPPORTUNITY - multiple conditions are aligning;
  3. CONFIRMED SETUP       - the required confirmations are present.

Alerts are grouped by key (source + symbol). A repeat only bumps `seen_count`; the user is notified only when an
alert is NEW or its level RISES, and several new watchlist alerts are combined into one notification. Downgrades
and expiries are recorded in the alert's history. An incomplete setup is never described as confirmed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.db import session_scope
from app.models import Alert
from app.reliability import as_utc, utcnow
from app.services.strategies import jsonable

LEVELS = {"watchlist": 1, "potential": 2, "confirmed": 3}
LABELS = {"watchlist": "WATCHLIST ALERT", "potential": "POTENTIAL OPPORTUNITY", "confirmed": "CONFIRMED SETUP",
          "expired": "EXPIRED"}


def _notify(title: str, body: str, link: str) -> None:
    from app.services.agent import notify

    notify("alert", title, body, link)


def upsert(source: str, found: list[dict[str, Any]]) -> dict[str, Any]:
    """`found` = alerts produced by one complete scan of `source`. Keys not found again are expired."""
    now = utcnow()
    new_watch: list[str] = []
    notified = 0
    seen_keys = {a["key"] for a in found}
    with session_scope() as s:
        existing = {a.key: a for a in s.scalars(select(Alert).where(Alert.source == source)).all()}
        for a in found:
            row = existing.get(a["key"])
            payload = jsonable(a["payload"])
            if row is None or not row.active:
                if row is None:
                    row = Alert(key=a["key"], symbol=a["symbol"], horizon=a["horizon"], source=source, level=a["level"],
                                title=a["title"][:200], payload=payload,
                                history=[{"t": now.isoformat(), "level": a["level"], "event": "created"}])
                    s.add(row)
                else:
                    row.active, row.level, row.title, row.payload = True, a["level"], a["title"][:200], payload
                    row.history = [*row.history, {"t": now.isoformat(), "level": a["level"], "event": "reactivated"}]
                    row.seen_count, row.updated_at = 1, now
                if a["level"] == "watchlist":
                    new_watch.append(a["symbol"])
                else:
                    _notify(f"{LABELS[a['level']]}: {a['symbol']} ({a['horizon'].replace('_', ' ')})", a["title"], a["link"])
                    notified += 1
                continue
            prev = row.level
            changed = sorted(set(a["payload"].get("passed", [])) ^ set((row.payload or {}).get("passed", [])))
            payload["indicators_changed"] = changed
            row.payload, row.title, row.seen_count = payload, a["title"][:200], row.seen_count + 1
            if LEVELS.get(a["level"], 0) != LEVELS.get(prev, 0):
                row.level, row.updated_at = a["level"], now
                ev = "upgraded" if LEVELS[a["level"]] > LEVELS.get(prev, 0) else "downgraded"
                row.history = [*row.history, {"t": now.isoformat(), "level": a["level"], "event": ev, "from": prev}]
                if ev == "upgraded":
                    _notify(f"{LABELS[a['level']]}: {a['symbol']} (was {LABELS.get(prev, prev)})", a["title"], a["link"])
                    notified += 1
        for key, row in existing.items():
            if row.active and key not in seen_keys:
                row.active, row.updated_at = False, now
                row.history = [*row.history, {"t": now.isoformat(), "level": "expired", "event": "no longer present"}]
    if new_watch:
        _notify(f"{len(new_watch)} new watchlist alert(s)", ", ".join(new_watch[:12]), "/alerts")
        notified += 1
    return {"source": source, "found": len(found), "notified": notified}


def from_daytrading(scan: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if (scan.get("session") or {}).get("state") != "regular":
        return out
    for o in scan.get("opportunities", []):
        lvl = {"confirmed": "confirmed", "potential": "potential"}.get(o["status"])
        if lvl is None and o["status"] == "watch" and o["setup_quality"] >= 55:
            lvl = "watchlist"
        if lvl is None:
            continue
        passed = [c["label"] for c in o["checks"] if c["passed"]]
        out.append({"key": f"day:{o['symbol']}", "symbol": o["symbol"], "horizon": "day_trading", "level": lvl,
                    "link": "/day-trading", "title": f"{o['symbol']} intraday pullback setup: {o['status_label']} "
                                                     f"(quality {o['setup_quality']})",
                    "payload": {"what_happened": f"{len(passed)} of {len(o['checks'])} setup checks pass.",
                                "passed": passed, "why_interesting": o["multi_timeframe"]["text"],
                                "missing": o["missing"], "invalidation": o["plan"]["invalidation"],
                                "horizon_label": "DAY TRADING", "price": o["price"]}})
    return out


def from_conviction(rank: dict[str, Any]) -> list[dict[str, Any]]:
    h = rank.get("horizon", "swing")
    out = []
    for x in rank.get("ranked", []):
        t = x["total"]
        if t["high_conviction"]:
            gates_ok = (x.get("gates") or {}).get("passed")
            lvl = "confirmed" if (h == "swing" and gates_ok) else "potential"
        elif t["label"].startswith("Interesting"):
            lvl = "watchlist"
        else:
            continue
        passed = [c["label"] for c in x["components"].values() if (c["score"] or 0) >= 65]
        out.append({"key": f"{h}:{x['symbol']}", "symbol": x["symbol"], "horizon": "long_term" if h == "long_term" else "swing",
                    "level": lvl, "link": f"/research?s={x['symbol']}",
                    "title": f"{x['symbol']} {t['label']} (score {t['score']}/100, {h.replace('_', '-')})",
                    "payload": {"what_happened": f"Opportunity score {t['score']}; supportive groups: "
                                                 f"{', '.join(t['supportive_groups']) or 'none'}.",
                                "passed": passed, "why_interesting": x["narrative"]["why_interesting"][:3],
                                "missing": x["narrative"].get("not_yet", []), "invalidation": x["narrative"]["invalidation"],
                                "horizon_label": "LONG-TERM" if h == "long_term" else "SHORT-TERM SWING TRADING"}})
    return out


def from_reversal(scan: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for r in scan.get("results", []):
        k = r["conclusion"]["key"]
        lvl = {"early": "watchlist", "confirmed": "potential"}.get(k)
        if not lvl:
            continue
        passed = [e["label"] for e in r["technical"]["early"] + r["technical"]["confirmations"]]
        out.append({"key": f"rev:{r['symbol']}", "symbol": r["symbol"], "horizon": "swing", "level": lvl,
                    "link": f"/reversals?s={r['symbol']}",
                    "title": f"{r['symbol']} near historical lows: {r['conclusion']['label']}",
                    "payload": {"what_happened": r["conclusion"]["why"], "passed": passed,
                                "why_interesting": f"{(r['lows'].get('dist_52w') or 0):.0%} above its 52-week low.",
                                "missing": r["technical"]["confirmation_required"][:4],
                                "invalidation": "A new low below the recent swing low.",
                                "horizon_label": "SHORT-TERM SWING TRADING"}})
    return out


def list_alerts(active_only: bool = True, limit: int = 200) -> dict[str, Any]:
    with session_scope() as s:
        q = select(Alert).order_by(Alert.updated_at.desc()).limit(limit)
        if active_only:
            q = q.where(Alert.active.is_(True))
        rows = s.scalars(q).all()
        items: list[dict[str, Any]] = [{"id": a.id, "key": a.key, "symbol": a.symbol, "horizon": a.horizon, "source": a.source,
                  "level": a.level if a.active else "expired", "level_label": LABELS.get(a.level if a.active else "expired"),
                  "title": a.title, "created_at": (as_utc(a.created_at) or a.created_at).isoformat(),
                  "updated_at": (as_utc(a.updated_at) or a.updated_at).isoformat(), "seen_count": a.seen_count,
                  "active": a.active, "payload": a.payload, "history": a.history[-10:]} for a in rows]
    since = utcnow() - timedelta(days=1)
    return {"alerts": items, "counts": {lv: sum(1 for a in items if a["level"] == lv) for lv in LEVELS},
            "changed_24h": sum(1 for a in items if a["updated_at"] >= since.isoformat()),
            "levels": {k: LABELS[k] for k in LEVELS},
            "rule": "Notifications only for new alerts and level upgrades; repeats are grouped (seen count)."}
