"""Type-aware operator validation (spec §9).

After a field passes the allowlist and resolves to a column, its operator is
checked against the column's type. This is the second safety layer: even an
allowlisted column cannot be probed with an operator that makes no sense for its
type (e.g. ``$contains`` on an integer, or ordering on an enum), which closes the
blind-enumeration surface.

``$isnull`` / ``$isnotnull`` are allowed on every type — a column reached through a
LEFT JOIN is effectively nullable in the result (the row may have no related
record), so "nullable only" would wrongly reject valid queries.
"""

from __future__ import annotations

from typing import Any

from .columns import (
    is_boolean_column,
    is_datetime_like_column,
    is_enum_column,
    is_numeric_column,
    is_string_column,
)
from .errors import FilterError

_EQUALITY = frozenset({"$eq", "$ne", "$in", "$nin"})
_NULL = frozenset({"$isnull", "$isnotnull"})
_SUBSTRING = frozenset({"$contains", "$ncontains", "$startswith", "$endswith"})
_ORDERING = frozenset({"$gt", "$gte", "$lt", "$lte"})

_STRING_OPS = _EQUALITY | _SUBSTRING | _NULL
_NUMERIC_OPS = _EQUALITY | _ORDERING | _NULL
_DATETIME_OPS = _EQUALITY | _ORDERING | _NULL
_BOOLEAN_OPS = frozenset({"$eq", "$ne"}) | _NULL
#: Conservative default for column types we don't specifically recognize.
_OTHER_OPS = _EQUALITY | _NULL


def allowed_operators_for(column: Any) -> frozenset:
    """The operators permitted for a column, by its SQLAlchemy type."""
    # Enum subclasses String, so enum and string share the same set; checking
    # either first is fine.
    if is_enum_column(column) or is_string_column(column):
        return _STRING_OPS
    if is_boolean_column(column):
        return _BOOLEAN_OPS
    if is_numeric_column(column):
        return _NUMERIC_OPS
    if is_datetime_like_column(column):
        return _DATETIME_OPS
    return _OTHER_OPS


def validate_operator(column: Any, operator: str) -> None:
    """Raise a generic 400 if ``operator`` is not valid for ``column``'s type."""
    if operator not in allowed_operators_for(column):
        raise FilterError("Operator not allowed for this field.")
