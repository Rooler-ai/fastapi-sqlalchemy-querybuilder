"""Column type predicates, centralized so operators, resolver, and builder agree
on what counts as a string / enum / numeric / boolean / datetime column.

These are deliberately the single source of truth: the fork duplicated this logic
across modules and they drifted.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, Enum, String, Time


def _python_type(column: Any):
    """Best-effort Python type for a column, or None if undefined.

    ``column.type.python_type`` raises ``NotImplementedError`` for some types, so
    this is guarded.
    """
    col_type = getattr(column, "type", None)
    try:
        return col_type.python_type
    except (NotImplementedError, AttributeError):
        return None


def is_enum_column(column: Any) -> bool:
    return isinstance(getattr(column, "type", None), Enum)


def is_string_column(column: Any) -> bool:
    """True for string columns.

    NOTE: SQLAlchemy's ``Enum`` subclasses ``String``, so this also returns True
    for enum columns. Callers that must treat enums differently should check
    :func:`is_enum_column` first.
    """
    return isinstance(getattr(column, "type", None), String)


def is_string_like_column(column: Any) -> bool:
    return is_string_column(column) or is_enum_column(column)


def is_datetime_like_column(column: Any) -> bool:
    return isinstance(getattr(column, "type", None), (Date, DateTime))


def is_time_column(column: Any) -> bool:
    """True for ``Time`` columns (clock time, no date). Ordering and range apply,
    but the date-only full-day expansion (which is ``DateTime``-specific) does not,
    so ``Time`` is kept distinct from :func:`is_datetime_like_column`."""
    return isinstance(getattr(column, "type", None), Time)


def is_integer_column(column: Any) -> bool:
    # Identity check keeps Boolean (python_type is bool) out, even though bool is
    # a subclass of int.
    return _python_type(column) is int


def is_boolean_column(column: Any) -> bool:
    return _python_type(column) is bool


def is_numeric_column(column: Any) -> bool:
    # bool is excluded: its python_type is bool, which is not in this set
    # (membership compares by ==, and bool != int as type objects).
    return _python_type(column) in (int, float, Decimal)
