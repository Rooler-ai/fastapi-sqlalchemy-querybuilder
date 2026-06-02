"""Date parsing and date-only range expansion (ported from the fork's utils).

A date-only string (``"2024-01-15"``) compared against a DateTime column expands
to a full-day range, so ``$eq`` on a date matches the whole day rather than only
midnight. Full datetimes are used as-is.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Tuple

from sqlalchemy import DateTime
from sqlalchemy.sql import and_, or_

from .errors import FilterError

_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ")


@lru_cache(maxsize=512)
def parse_datetime(value: str) -> datetime:
    for fmt in _FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise FilterError("Invalid date value.")


def adjust_date_range(column: Any, value: Any, operator: str) -> Tuple[Any, bool]:
    """Return ``(value_or_expression, is_range)``.

    For a date-only string on a DateTime column, returns a full-day range
    expression (``is_range=True``) for ``$eq``/``$ne`` or a shifted boundary for
    the ordering operators. Otherwise returns the parsed/raw value unchanged.
    """
    if not isinstance(getattr(column, "type", None), DateTime) or not isinstance(value, str):
        return value, False

    dt = parse_datetime(value)
    is_date_only = ("T" not in value) and (" " not in value)
    if is_date_only:
        if operator == "$eq":
            return and_(column >= dt, column < dt + timedelta(days=1)), True
        if operator == "$ne":
            return or_(column < dt, column >= dt + timedelta(days=1)), True
        if operator == "$gt":
            return dt + timedelta(days=1), False
        if operator == "$gte":
            return dt, False
        if operator == "$lt":
            return dt, False
        if operator == "$lte":
            return dt + timedelta(days=1), False
    return dt, False
