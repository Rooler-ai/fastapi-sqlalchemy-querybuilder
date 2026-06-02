"""Operator dispatch table.

Differences from the fork (per spec §6):
- ``$isempty``/``$isnotempty`` renamed to ``$isnull``/``$isnotnull``.
- Added ``$nin`` (not-in); dropped the ``$isanyof`` alias.
- Removed the ``$eq: "" -> IS NULL`` transform — empty string and NULL are
  different; callers use ``$isnull`` explicitly.

Enum handling (refines spec §18): SQLAlchemy persists the enum member *name* by
default, so the fork's "cast to text and compare to the operand" silently returned
zero rows whenever ``name.lower() != value``. Instead, for enum columns that carry
a Python enum class we resolve the operand to the matching member(s) and compare
natively (``col.in_(members)``) — correct regardless of whether the database stores
names or values. Equality matches the operand against member value *or* name;
substring operators match the member value. Raw ``Enum("a", "b")`` columns with no
Python class fall back to the text comparison (there the stored text *is* the value).

Per-type operator *validation* (rejecting e.g. ``$contains`` on an integer) lives
in ``validation.py``; this module only defines the operators themselves.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

from sqlalchemy import String, and_, cast, func, or_
from sqlalchemy.sql import operators as sa_operators

from .columns import is_enum_column, is_string_like_column
from .dates import adjust_date_range
from .errors import FilterError

LOGICAL_OPERATORS: Dict[str, Callable] = {"$and": and_, "$or": or_}

#: Operators that take only a column (the JSON operand is ignored).
NULL_OPERATORS = frozenset({"$isnull", "$isnotnull"})


# --- enum resolution --------------------------------------------------------

def _enum_class(column):
    """The Python enum class behind an Enum column, or None (raw value enums)."""
    return getattr(getattr(column, "type", None), "enum_class", None)


def _member_value(member) -> str:
    value = member.value
    return value.casefold() if isinstance(value, str) else str(value).casefold()


def _enum_members(enum_class, value: Any, match: str) -> List[Any]:
    """Members of ``enum_class`` matching ``value`` under ``match``.

    ``exact`` matches the operand against member value *or* name; the substring
    matches (``contains``/``startswith``/``endswith``) match the member value.
    An operand that is already a member is taken as-is.
    """
    if isinstance(value, enum_class):
        return [value]
    target = (value if isinstance(value, str) else str(value)).casefold()
    out = []
    for member in enum_class:
        mv = _member_value(member)
        if match == "exact":
            ok = target == mv or target == member.name.casefold()
        elif match == "contains":
            ok = target in mv
        elif match == "startswith":
            ok = mv.startswith(target)
        elif match == "endswith":
            ok = mv.endswith(target)
        else:  # pragma: no cover - guarded by callers
            ok = False
        if ok:
            out.append(member)
    return out


def _enum_match(enum_class, values: List[Any], match: str) -> List[Any]:
    """Resolve a list of operands to a de-duplicated member list."""
    seen = set()
    result = []
    for value in values:
        for member in _enum_members(enum_class, value, match):
            if member not in seen:
                seen.add(member)
                result.append(member)
    return result


def enum_value_members(column, term: str):
    """Members of an enum column whose ``.value`` contains ``term`` (case-insensitive),
    or ``None`` if the column's Enum has no Python class (a raw value enum). Lets
    value-based search reuse the same member resolution as ``$contains`` filtering."""
    enum_class = _enum_class(column)
    if enum_class is None:
        return None
    return _enum_match(enum_class, [term], "contains")


# --- string helpers ---------------------------------------------------------

def _casefold_string_like(value: Any):
    """Casefold plain strings and enum-member ``.value`` strings; else None."""
    if isinstance(value, str):
        return value.casefold()
    enum_value = getattr(value, "value", None)
    if isinstance(enum_value, str):
        return enum_value.casefold()
    return None


def _ci_expr(column):
    """Case-insensitive comparison target (enum-safe, for raw value enums)."""
    if is_enum_column(column):
        return func.lower(cast(column, String))
    return func.lower(column)


def _ilike_target(column):
    """ILIKE target (enums cast to text so Postgres doesn't choke)."""
    if is_enum_column(column):
        return cast(column, String)
    return column


def _require_list(value: Any) -> None:
    if not isinstance(value, (list, tuple)):
        raise FilterError("This operator expects a list value.")


def _normalized_list(column, value):
    return [
        (_casefold_string_like(v) if _casefold_string_like(v) is not None else v)
        for v in value
    ]


# --- comparison -------------------------------------------------------------

def _eq(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, [value], "exact"))
    adjusted, is_range = adjust_date_range(column, value, "$eq")
    return adjusted if is_range else column == adjusted


def _eq_ci(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, [value], "exact"))
    norm = _casefold_string_like(value)
    if norm is not None and is_string_like_column(column):
        return _ci_expr(column) == norm
    adjusted, is_range = adjust_date_range(column, value, "$eq")
    return adjusted if is_range else column == adjusted


def _ne(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.not_in(_enum_match(enum_class, [value], "exact"))
    adjusted, is_range = adjust_date_range(column, value, "$ne")
    return adjusted if is_range else column != adjusted


def _ne_ci(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.not_in(_enum_match(enum_class, [value], "exact"))
    norm = _casefold_string_like(value)
    if norm is not None and is_string_like_column(column):
        return _ci_expr(column) != norm
    adjusted, is_range = adjust_date_range(column, value, "$ne")
    return adjusted if is_range else column != adjusted


def _gt(column, value):
    return sa_operators.gt(column, adjust_date_range(column, value, "$gt")[0])


def _gte(column, value):
    return sa_operators.ge(column, adjust_date_range(column, value, "$gte")[0])


def _lt(column, value):
    return sa_operators.lt(column, adjust_date_range(column, value, "$lt")[0])


def _lte(column, value):
    return sa_operators.le(column, adjust_date_range(column, value, "$lte")[0])


def _in(column, value):
    _require_list(value)
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, list(value), "exact"))
    return column.in_(value)


def _in_ci(column, value):
    _require_list(value)
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, list(value), "exact"))
    if is_string_like_column(column):
        return _ci_expr(column).in_(_normalized_list(column, value))
    return column.in_(value)


def _nin(column, value):
    _require_list(value)
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.not_in(_enum_match(enum_class, list(value), "exact"))
    return column.not_in(value)


def _nin_ci(column, value):
    _require_list(value)
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.not_in(_enum_match(enum_class, list(value), "exact"))
    if is_string_like_column(column):
        return _ci_expr(column).not_in(_normalized_list(column, value))
    return column.not_in(value)


# --- string -----------------------------------------------------------------

def _contains(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, [value], "contains"))
    return _ilike_target(column).ilike(f"%{value}%")


def _ncontains(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.not_in(_enum_match(enum_class, [value], "contains"))
    return ~_ilike_target(column).ilike(f"%{value}%")


def _startswith(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, [value], "startswith"))
    return _ilike_target(column).ilike(f"{value}%")


def _endswith(column, value):
    enum_class = _enum_class(column)
    if enum_class is not None:
        return column.in_(_enum_match(enum_class, [value], "endswith"))
    return _ilike_target(column).ilike(f"%{value}")


# --- null -------------------------------------------------------------------

def _isnull(column):
    return column.is_(None)


def _isnotnull(column):
    return column.is_not(None)


def get_comparison_operators(case_sensitive: bool = False) -> Dict[str, Callable]:
    eq = _eq if case_sensitive else _eq_ci
    ne = _ne if case_sensitive else _ne_ci
    in_ = _in if case_sensitive else _in_ci
    nin = _nin if case_sensitive else _nin_ci
    return {
        "$eq": eq,
        "$ne": ne,
        "$gt": _gt,
        "$gte": _gte,
        "$lt": _lt,
        "$lte": _lte,
        "$in": in_,
        "$nin": nin,
        "$contains": _contains,
        "$ncontains": _ncontains,
        "$startswith": _startswith,
        "$endswith": _endswith,
        "$isnull": _isnull,
        "$isnotnull": _isnotnull,
    }


COMPARISON_OPERATORS = get_comparison_operators(case_sensitive=False)
