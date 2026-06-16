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

from datetime import datetime
from typing import Any

from .columns import (
    is_boolean_column,
    is_datetime_like_column,
    is_enum_column,
    is_integer_column,
    is_numeric_column,
    is_string_column,
    is_time_column,
)
from .dates import parse_datetime
from .errors import FilterError

_EQUALITY = frozenset({"$eq", "$ne", "$in", "$nin"})
_NULL = frozenset({"$isnull", "$isnotnull"})
_SUBSTRING = frozenset({"$contains", "$ncontains", "$startswith", "$endswith"})
_ORDERING = frozenset({"$gt", "$gte", "$lt", "$lte"})

_STRING_OPS = _EQUALITY | _SUBSTRING | _NULL
_NUMERIC_OPS = _EQUALITY | _ORDERING | _NULL
_DATETIME_OPS = _EQUALITY | _ORDERING | _NULL
_TIME_OPS = _EQUALITY | _ORDERING | _NULL  # clock-time ordering, no substring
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
    if is_time_column(column):
        return _TIME_OPS
    return _OTHER_OPS


def validate_operator(column: Any, operator: str) -> None:
    """Raise a generic 400 if ``operator`` is not valid for ``column``'s type."""
    if operator not in allowed_operators_for(column):
        raise FilterError("Operator not allowed for this field.")


def operators_for_field(
    column: Any,
    field_path: Any = None,
    filter_operators: Any = None,
) -> frozenset:
    """Operators permitted for a field: the type-allowed set, intersected with any
    per-field restriction declared in ``__filter_operators__``.

    ``filter_operators`` is the model's ``{field_path: {operators}}`` map (or None).
    A field with no entry keeps its full type-allowed set; a restricted field is
    narrowed to the declared operators (never widened past what the type allows).
    """
    allowed = allowed_operators_for(column)
    if filter_operators:
        restriction = filter_operators.get(field_path)
        if restriction is not None:
            allowed = allowed & frozenset(restriction)
    return allowed


def validate_field_operator(
    column: Any,
    operator: str,
    field_path: Any = None,
    filter_operators: Any = None,
) -> None:
    """Type-aware validation *and* the per-field operator restriction in one gate.

    Raises a generic 400 if ``operator`` is not valid for ``column``'s type or is
    excluded by the field's ``__filter_operators__`` entry. The message names no
    field or type, so a probe cannot tell "wrong type" from "restricted".
    """
    if operator not in operators_for_field(column, field_path, filter_operators):
        raise FilterError("Operator not allowed for this field.")


_LIST_OPERATORS = frozenset({"$in", "$nin"})


def coerce_operand(column: Any, operator: str, operand: Any) -> Any:
    """Validate and coerce a filter operand against the leaf column's Python type.

    ``validate_operator`` gates operator-vs-type; this is the *value* gate. Without
    it a type-mismatched operand (``{"age": {"$gt": "abc"}}``) sails straight into
    SQL as ``age > 'abc'`` and surfaces as an asyncpg error — an **HTTP 500** for
    what is plainly bad client input. Here it becomes a generic ``FilterError``
    (400) instead.

    Returns the coerced operand to build the predicate with (e.g. ``"5"`` -> ``5``
    for an integer column), so numeric strings still compare correctly rather than
    reaching the database as text. ``$isnull``/``$isnotnull`` ignore the operand;
    ``$in``/``$nin`` coerce each element. Enum, string, and unrecognized columns
    are passed through untouched — enum operands resolve to members downstream
    (an unmatched value yields no rows, never a 500) and string columns accept any
    text. The message never names a type, to stay a generic 400.
    """
    if operator in _NULL:
        return operand
    if operator in _LIST_OPERATORS:
        if not isinstance(operand, (list, tuple)):
            raise FilterError("This operator expects a list value.")
        return [_coerce_scalar(column, element) for element in operand]
    return _coerce_scalar(column, operand)


def _coerce_scalar(column: Any, value: Any) -> Any:
    if is_enum_column(column):
        return value
    if is_boolean_column(column):
        return _coerce_bool(value)
    if is_integer_column(column):
        return _coerce_int(value)
    if is_numeric_column(column):
        return _coerce_number(value)
    if is_datetime_like_column(column):
        return _coerce_datetime(value)
    if is_time_column(column):
        return _coerce_time(value)
    return value


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().casefold()
        if low in ("true", "1"):
            return True
        if low in ("false", "0"):
            return False
    raise FilterError("Invalid filter value.")


def _coerce_int(value: Any) -> int:
    # bool is a subclass of int but is never a valid integer operand.
    if isinstance(value, bool):
        raise FilterError("Invalid filter value.")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            raise FilterError("Invalid filter value.") from None
    raise FilterError("Invalid filter value.")


def _coerce_number(value: Any) -> Any:
    if isinstance(value, bool):
        raise FilterError("Invalid filter value.")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            raise FilterError("Invalid filter value.") from None
    raise FilterError("Invalid filter value.")


def _coerce_datetime(value: Any) -> str:
    # The string is parsed/range-expanded downstream by ``dates.adjust_date_range``
    # (which keys off date-only vs full strings), so return it as-is once validated.
    # A non-string operand would otherwise reach SQL as ``ts > 5`` -> 500.
    if isinstance(value, str):
        parse_datetime(value)  # raises FilterError (400) on a bad format
        return value
    raise FilterError("Invalid filter value.")


_TIME_FORMATS = ("%H:%M:%S", "%H:%M")


def _coerce_time(value: Any):
    # Returns a ``datetime.time`` so comparisons compile to ``time_col > '14:30'``
    # correctly rather than reaching SQL as a type-mismatched string.
    if isinstance(value, str):
        for fmt in _TIME_FORMATS:
            try:
                return datetime.strptime(value, fmt).time()
            except ValueError:
                continue
    raise FilterError("Invalid filter value.")
