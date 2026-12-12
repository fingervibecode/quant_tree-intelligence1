"""Macro series from FRED's public CSV download (fred.stlouisfed.org/graph/fredgraph.csv, keyless)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

from app.providers.http import fetch

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"

SERIES = {
    "DGS10": ("US 10Y Treasury yield", "%", "daily"),
    "DGS2": ("US 2Y Treasury yield", "%", "daily"),
    "T10Y2Y": ("10Y-2Y spread", "%", "daily"),
    "FEDFUNDS": ("Effective Fed funds rate", "%", "monthly"),
    "CPIAUCSL": ("CPI (all urban, SA)", "index", "monthly"),
    "PCEPI": ("PCE price index", "index", "monthly"),
    "UNRATE": ("Unemployment rate", "%", "monthly"),
    "PAYEMS": ("Nonfarm payrolls", "thousands", "monthly"),
    "GDP": ("Nominal GDP", "bn USD SAAR", "quarterly"),
    "VIXCLS": ("CBOE VIX (close)", "index", "daily"),
    "DFII10": ("10Y TIPS real yield", "%", "daily"),
    "T10YIE": ("10Y breakeven inflation", "%", "daily"),
    "DFEDTARU": ("Fed funds target range upper bound", "%", "daily"),
}


def parse_fred_csv(text: str) -> list[tuple[datetime, float]]:
    rows = list(csv.reader(io.StringIO(text)))
    out: list[tuple[datetime, float]] = []
    for r in rows[1:]:
        if len(r) < 2 or r[1] in ("", "."):
            continue  # FRED marks missing observations with "." - skipped, not filled
        try:
            out.append((datetime.fromisoformat(r[0]).replace(tzinfo=UTC), float(r[1])))
        except ValueError:
            continue
    return out


async def fred_series(series_id: str) -> list[tuple[datetime, float]]:
    if series_id not in SERIES:
        raise ValueError(f"unknown series {series_id}")
    text = await fetch("fred", FRED_CSV, params={"id": series_id}, as_json=False, cache_ttl=3600)
    obs = parse_fred_csv(text)
    if not obs:
        raise ValueError(f"FRED returned no observations for {series_id}")
    return obs
