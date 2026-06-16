"""Introspection of a model's ``Queryable`` policy into a frontend-facing config.

Powers per-entity ``GET /<plural>/query-config`` endpoints: for each declared
filterable field it returns the field type, the operators valid for that type, and
(for enums) the allowed values — so a filter-builder UI can render itself.

Everything is derived from the library's OWN rules — ``resolver.describe_path`` to
resolve dotted paths to a leaf column, and ``validation.allowed_operators_for`` for
the type→operator gate — so the config can never drift from what ``build_query``
actually accepts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from sqlalchemy import Uuid as _SAUuid

from .columns import (
    is_boolean_column,
    is_datetime_like_column,
    is_enum_column,
    is_integer_column,
    is_numeric_column,
    is_string_column,
    is_time_column,
)
from .errors import FilterError
from .resolver import describe_path, describe_relationship_leaf
from .validation import operators_for_field

try:  # postgresql-specific UUID type
    from sqlalchemy.dialects.postgresql import UUID as _PGUuid
except Exception:  # pragma: no cover - dialect import guard
    _PGUuid = ()

# Canonical display order for operators (a superset; only the applicable ones are
# emitted per field). Keeps the UI stable instead of alphabetical noise.
_OP_ORDER = [
    "$eq", "$ne",
    "$gt", "$gte", "$lt", "$lte",
    "$in", "$nin",
    "$contains", "$ncontains", "$startswith", "$endswith",
    "$isnull", "$isnotnull",
]


class FieldConfig(BaseModel):
    """How one filterable field may be queried."""

    type: str = Field(..., description="Logical field type (string/enum/integer/number/boolean/datetime)")
    operators: List[str] = Field(..., description="Operators valid for this field's type")
    values: Optional[List[str]] = Field(None, description="Allowed values for enum fields")


class QueryConfig(BaseModel):
    """The filter/sort/search capabilities a list endpoint exposes for a model."""

    filterable: Dict[str, FieldConfig] = Field(default_factory=dict)
    sortable: List[str] = Field(default_factory=list)
    searchable: List[str] = Field(default_factory=list)


def _is_uuid_column(column: Any) -> bool:
    col_type = getattr(column, "type", None)
    if col_type is None:
        return False
    if isinstance(col_type, _SAUuid):  # generic SQLAlchemy 2.0 Uuid
        return True
    if _PGUuid and isinstance(col_type, _PGUuid):  # postgresql UUID
        return True
    return col_type.__class__.__name__.lower() == "uuid"


def _type_label(column: Any) -> str:
    # Enum first: an enum column is also string-like, but "enum" is the useful label.
    if is_enum_column(column):
        return "enum"
    if is_boolean_column(column):
        return "boolean"
    if is_integer_column(column):
        return "integer"
    if is_numeric_column(column):
        return "number"
    if is_datetime_like_column(column):
        return "datetime"
    if is_time_column(column):
        return "time"
    if _is_uuid_column(column):
        # Equality/set comparison only (no substring/ordering) — see allowed_operators_for.
        return "uuid"
    if is_string_column(column):
        return "string"
    return "string"


def _enum_values(column: Any) -> Optional[List[str]]:
    if not is_enum_column(column):
        return None
    col_type = getattr(column, "type", None)
    enum_class = getattr(col_type, "enum_class", None)
    if enum_class is not None:
        # Filtering matches by the enum member's VALUE (per docs/operators.md).
        return [str(m.value) for m in enum_class]
    # Raw Enum("a", "b") with no Python class.
    return [str(v) for v in (getattr(col_type, "enums", None) or [])]


def _ordered_ops(ops) -> List[str]:
    present = set(ops)
    ordered = [o for o in _OP_ORDER if o in present]
    # Surface any operator not in the canonical list (forward-compat) at the end.
    ordered.extend(sorted(present - set(ordered)))
    return ordered


def build_query_config(model: Any) -> QueryConfig:
    """Build the :class:`QueryConfig` for a ``Queryable`` model from its allowlists."""
    filter_operators = getattr(model, "__filter_operators__", None)
    filterable: Dict[str, FieldConfig] = {}
    for path in sorted(getattr(model, "__filterable__", frozenset())):
        try:
            leaf, _has_to_many = describe_path(model, path.split("."))
        except FilterError:
            # A relationship-terminal path: only $isnull/$isnotnull apply.
            describe_relationship_leaf(model, path.split("."))
            rel_ops = frozenset({"$isnull", "$isnotnull"})
            restriction = (filter_operators or {}).get(path)
            if restriction is not None:
                rel_ops = rel_ops & frozenset(restriction)
            filterable[path] = FieldConfig(
                type="relationship",
                operators=_ordered_ops(rel_ops),
                values=None,
            )
            continue
        filterable[path] = FieldConfig(
            type=_type_label(leaf),
            operators=_ordered_ops(operators_for_field(leaf, path, filter_operators)),
            values=_enum_values(leaf),
        )
    return QueryConfig(
        filterable=filterable,
        sortable=sorted(getattr(model, "__sortable__", frozenset())),
        searchable=sorted(getattr(model, "__searchable__", frozenset())),
    )
