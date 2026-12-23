"""Central consensus engine: combines the eleven skills' findings (plus clearly labelled QTI research inputs).

How it decides (stated so the result can be checked):
  1. Collect every finding. Findings with stance 'context' (and skills that do not vote for this horizon) are shown
     but never move the score.
  2. Correlated evidence is counted once: findings are grouped into families (price action, statistics, events,
     fundamentals, valuation, fund structure, market). A family's value is the weighted average of its members, and
     the family weighs as much as its most relevant member - three chart rules agreeing are still one opinion.
  3. Each finding's weight is scaled by the reliability of its data (high 1.0, medium 0.8, low 0.5).
  4. Score = 50 + 50 x (weighted sum of family values / sum of family weights): 0-100, a QUALITY score, not a
     probability.
  5. Coverage = share of the expected evidence weight that was actually available; too little coverage means
     'insufficient evidence', whatever the score.
  6. Any critical risk (a Risk Manager BLOCK, a refused plan or size, a bankruptcy / delisting / restatement 8-K, a
     trading halt, financial distress) vetoes the opportunity even when every other skill supports it.
  7. Day trading never becomes a strong candidate without a real (closed-bar) trigger and a non-timing Risk PASS,
     because an interesting stock is not a confirmed setup.
"""

from __future__ import annotations

from typing import Any

from app.services.skills11.registry import BY_KEY

RELIABILITY = {"high": 1.0, "medium": 0.8, "low": 0.5}
CLASS_LABEL = {"strong": "Strong research candidate", "potential": "Potential opportunity", "watchlist": "Watchlist",
               "insufficient": "Insufficient evidence", "avoid": "Avoid / high risk"}
CONCLUSIONS = {
    "buy": ("BUY CANDIDATE", "Evidence supports further consideration."),
    "hold": ("HOLD / MONITOR", "The existing thesis remains interesting, but no new action is established."),
    "wait": ("WAIT", "More confirmation is required."),
    "sell": ("SELL / REDUCE RESEARCH ALERT", "Evidence suggests the original thesis may be weakening."),
}

# QTI research inputs (not skills): key -> (family, weight by horizon)
QTI_INPUTS: dict[str, tuple[str, dict[str, float]]] = {
    "fund": ("fund_structure", {"day": 0.0, "long": 1.0}),
    "qti_daytrading": ("price_action", {"day": 0.8, "long": 0.0}),
    "qti_reversal": ("price_action", {"day": 0.0, "long": 0.4}),
    "qti_health": ("fundamentals", {"day": 0.0, "long": 0.7}),
    "qti_valuation": ("valuation", {"day": 0.0, "long": 0.6}),
    "qti_regime": ("market", {"day": 0.5, "long": 0.3}),
}
QTI_NAMES = {"fund": "QTI fund research", "qti_daytrading": "QTI day-trading checklist", "qti_reversal": "QTI reversal engine",
             "qti_health": "QTI financial health", "qti_valuation": "QTI valuation", "qti_regime": "QTI market regime"}


def _spec(key: str, horizon: str) -> tuple[str, float]:
    if key in BY_KEY:
        s = BY_KEY[key]
        return s["family"], float(s["weight"][horizon])
    fam, w = QTI_INPUTS.get(key, ("other", {}))
    return fam, float(w.get(horizon, 0.0))


def name_of(key: str) -> str:
    return BY_KEY[key]["name"] if key in BY_KEY else QTI_NAMES.get(key, key)


def combine(findings: list[dict[str, Any]], horizon: str, *, asset_class: str, held: bool = False,
            prior_positive: bool = False, day_state: dict[str, Any] | None = None) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    fam: dict[str, dict[str, float]] = {}
    expected_w: dict[str, float] = {}
    support: list[dict[str, Any]] = []
    contradict: list[dict[str, Any]] = []
    neutral: list[dict[str, Any]] = []
    context: list[str] = []
    critical: list[dict[str, Any]] = []
    missing: list[str] = []
    timing_block = False
    for f in findings:
        key = f["skill"]
        family, w = _spec(key, horizon)
        if f.get("critical"):
            critical.append({"skill": name_of(key), "reason": f["critical"]})
        if (f.get("data") or {}).get("timing_block"):
            timing_block = True
        missing += [f"{name_of(key)}: {m}" for m in f.get("missing", [])]
        if w > 0 and f["status"] != "not_applicable":
            expected_w[family] = max(expected_w.get(family, 0.0), w)
        if w <= 0 or f["stance"] == "context" or f["status"] != "ok":
            if f["status"] == "ok":
                context.append(name_of(key))
            continue
        rel = RELIABILITY.get(f.get("reliability", "medium"), 0.8)
        v = f["strength"] if f["stance"] == "support" else -f["strength"] if f["stance"] == "contradict" else 0.0
        g = fam.setdefault(family, {"num": 0.0, "den": 0.0, "w": 0.0})
        g["num"] += v * w * rel
        g["den"] += w * rel
        g["w"] = max(g["w"], w * rel)
        item = {"skill": name_of(key), "key": key, "family": family, "summary": f["summary"]}
        (support if v > 0 else contradict if v < 0 else neutral).append(item)
    # a voting skill that reported nothing at all is missing evidence, not absent from the calculation
    seen = {f["skill"] for f in findings}
    for k, spec in BY_KEY.items():
        if k not in seen and spec["weight"][horizon] > 0:
            expected_w[spec["family"]] = max(expected_w.get(spec["family"], 0.0), float(spec["weight"][horizon]))
            missing.append(f"{spec['name']}: not run")
    tot_w = sum(g["w"] for g in fam.values())
    raw = sum(g["w"] * (g["num"] / g["den"]) for g in fam.values() if g["den"]) / tot_w if tot_w else 0.0
    score = round(50 + 50 * raw)
    exp_total = sum(expected_w.values())
    coverage = round(sum(expected_w[k] for k, g in fam.items() if k in expected_w and g["den"]) / exp_total, 2) \
        if exp_total else 0.0
    fam_view = {k: round(g["num"] / g["den"], 2) for k, g in fam.items() if g["den"]}
    supporting_families = sorted(k for k, v in fam_view.items() if v > 0.1)
    against_families = sorted(k for k, v in fam_view.items() if v < -0.1)

    reasons: list[str] = []
    if critical:
        cls = "avoid"
        score = min(score, 30)
        reasons.append("Critical risk: " + "; ".join(f"{c['skill']} - {c['reason']}" for c in critical))
    elif coverage < 0.5:
        cls = "insufficient"
        reasons.append(f"Only {coverage:.0%} of the expected evidence was available.")
    elif score >= 70 and len(supporting_families) >= 2 and coverage >= 0.7:
        cls = "strong"
    elif score >= 60:
        cls = "potential"
    elif score >= 35:
        cls = "watchlist"
    else:
        cls = "avoid"
        reasons.append("Contradicting evidence dominates.")
    triggered = bool(day_state and day_state.get("status") == "triggered" and day_state.get("live_session"))
    if horizon == "day" and cls == "strong" and (not triggered or timing_block):
        cls = "potential"
        reasons.append("Not a confirmed setup: no live closed-bar trigger with a Risk Manager PASS.")
    if horizon == "long" and asset_class == "stock" and cls == "strong" and "fundamentals" not in supporting_families:
        cls = "potential"
        reasons.append("Strong long-term candidates need supportive reported fundamentals.")
    if against_families and cls in ("strong", "potential"):
        reasons.append("Disagreement from: " + ", ".join(f.replace("_", " ") for f in against_families) + ".")

    if (held or prior_positive) and (critical or score < 40):
        concl = "sell"
    elif held:
        concl = "hold" if score >= 50 else "wait"
    elif cls == "strong" and not timing_block:
        concl = "buy"
    elif prior_positive and cls in ("potential", "strong"):
        concl = "hold"
    else:
        concl = "wait"
    label, meaning = CONCLUSIONS[concl]
    why = []
    if support:
        why.append("Supporting: " + "; ".join(f"{s['skill']} ({s['summary']})" for s in support[:5]))
    if contradict:
        why.append("Against: " + "; ".join(f"{s['skill']} ({s['summary']})" for s in contradict[:5]))
    why += reasons
    return {"horizon": horizon, "score": score, "score_note": "0-100 opportunity QUALITY score - not a probability.",
            "classification": cls, "classification_label": CLASS_LABEL[cls], "conclusion": concl,
            "conclusion_label": label, "conclusion_meaning": meaning, "coverage": coverage,
            "families": fam_view, "supporting_families": supporting_families, "against_families": against_families,
            "supporting": support, "contradicting": contradict, "neutral": neutral, "context_only": context,
            "critical": critical, "timing_block": timing_block, "missing": sorted(set(missing))[:20],
            "why": why, "held_in_paper": held, "prior_thesis": prior_positive,
            "disclaimer": "Educational research conclusion, not a buy or sell instruction. Nothing is traded automatically."}
