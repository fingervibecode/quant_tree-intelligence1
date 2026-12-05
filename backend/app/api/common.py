from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from fastapi import HTTPException

from app.config import get_settings
from app.ml.crypto_engine import InsufficientData
from app.services.market import NoDataError
from app.services.paper import PaperError

T = TypeVar("T")
ASSET_RE = re.compile(r"^[A-Z0-9]{2,10}$")


def asset_param(asset: str) -> str:
    a = asset.upper()
    if not ASSET_RE.match(a) or a not in get_settings().crypto_asset_list:
        raise HTTPException(404, f"unsupported asset {asset!r}; supported: {get_settings().crypto_asset_list}")
    return a


async def guarded(fn: Callable[[], Awaitable[T]]) -> T:
    """Map domain errors to honest HTTP statuses (503 = data unavailable, never fabricated)."""
    try:
        return await fn()
    except NoDataError as e:
        raise HTTPException(503, {"detail": "data unavailable", "reason": str(e)[:300]}) from e
    except InsufficientData as e:
        raise HTTPException(409, {"detail": "insufficient data / no model", "reason": str(e)[:300]}) from e
    except (PaperError, ValueError) as e:
        raise HTTPException(400, str(e)[:300]) from e
    except KeyError as e:
        raise HTTPException(404, f"not found: {e}") from e


def sync(fn: Callable[[], T]) -> Callable[[], Awaitable[T]]:
    async def _w() -> T:
        return fn()
    return _w


def clean(obj: Any) -> Any:
    """Replace NaN/inf with None so responses are valid JSON."""
    import math

    import numpy as np

    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [clean(v) for v in obj]
    if isinstance(obj, np.generic):
        obj = obj.item()
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj
