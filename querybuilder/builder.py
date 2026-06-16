"""The build pipeline: ``build_query`` turns request params into a SQLAlchemy
``Select``, additively.

Pipeline order (spec §10):
1. Start from ``select(model)``. The caller owns the mandatory base scope
   (e.g. tenant / soft-delete / visibility filters); the builder never adds nor
   inspects it — it ANDs cleanly onto whatever the caller has.
2. Filters — deny-by-default allowlist, then a predicate per field.
3. Search — OR a single term across the declared searchable set.
4. Sort — validated against the sortable set.

Relationships in a WHERE position (filters and search) compile to correlated
EXISTS (``.has()`` for to-one, ``.any()`` for to-many), so they never join or
fan-out the root. Only sort joins — relationships in ORDER BY use the path-keyed
LEFT-JOIN resolver, because a column must be projected to be ordered.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import String, asc, cast, desc, func, or_, select
from sqlalchemy.sql import Select, and_

from .allowlist import effective_allowlist, ensure_allowed
from .columns import (
    is_boolean_column,
    is_datetime_like_column,
    is_enum_column,
    is_integer_column,
    is_string_column,
)
from .errors import FilterError, SortError
from .operators import (
    LOGICAL_OPERATORS,
    NULL_OPERATORS,
    enum_value_members,
    get_comparison_operators,
)
from .resolver import (
    JoinCache,
    describe_path,
    describe_relationship_leaf,
    resolve_path,
)
from .validation import coerce_operand, validate_field_operator

#: Default bounds on the filter payload (spec §19), overridable per call.
DEFAULT_MAX_FILTER_BYTES = 8192
DEFAULT_MAX_FILTER_DEPTH = 10


def build_query(
    model,
    params,
    *,
    allowed_filters: Optional[Any] = None,
    allowed_sorts: Optional[Any] = None,
    allowed_search: Optional[Any] = None,
    max_filter_bytes: int = DEFAULT_MAX_FILTER_BYTES,
    max_filter_depth: int = DEFAULT_MAX_FILTER_DEPTH,
) -> Select:
    """Build a ``Select`` for ``model`` from ``params``.

    ``params`` is any object exposing ``filters`` / ``sort`` / ``search`` and an
    optional ``case_sensitive`` attribute (see :class:`QueryParams`).

    The ``allowed_*`` arguments optionally narrow the model's declared allowlists
    for this endpoint; each must be a subset of the model declaration.

    ``max_filter_bytes`` / ``max_filter_depth`` bound the filter payload size and
    its ``$and``/``$or`` nesting depth (spec §19).
    """
    query: Select = select(model)

    filterable = effective_allowlist(model, "__filterable__", allowed_filters)
    sortable = effective_allowlist(model, "__sortable__", allowed_sorts)
    searchable = effective_allowlist(model, "__searchable__", allowed_search)

    filters = getattr(params, "filters", None)
    if filters:
        if len(filters.encode("utf-8")) > max_filter_bytes:
            raise FilterError("Filter payload too large.")
        parsed = _parse_filter_json(filters)
        expr = _parse_filters(
            model, parsed, filterable,
            case_sensitive=getattr(params, "case_sensitive", False),
            max_depth=max_filter_depth,
        )
        if expr is not None:
            query = query.where(expr)

    search = getattr(params, "search", None)
    if search:
        expr = _build_search(model, search, searchable)
        if expr is not None:
            query = query.where(expr)

    sort = getattr(params, "sort", None)
    if sort:
        query = _apply_sort(
            model, sort, query, sortable,
            case_sensitive=getattr(params, "case_sensitive", False),
        )

    return query


@lru_cache(maxsize=1024)
def _parse_filter_json(raw: str) -> Dict:
    """Parse the filter JSON string (cached). Generic 400 on any malformation."""
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        raise FilterError("Invalid filter format.")
    if not isinstance(parsed, dict):
        raise FilterError("Invalid filter format.")
    return parsed


def _parse_filters(
    model,
    filters: Any,
    filterable: frozenset,
    *,
    case_sensitive: bool,
    depth: int = 0,
    max_depth: int = DEFAULT_MAX_FILTER_DEPTH,
) -> Optional[Any]:
    """Recursively build the filter predicate tree.

    Root-column fields compile to a direct predicate; relationship paths compile
    to correlated EXISTS, so nothing is joined onto the outer query here. ``depth``
    counts ``$and``/``$or`` nesting and is bounded by ``max_depth``.
    """
    if not isinstance(filters, dict):
        raise FilterError("Invalid filter format.")

    operators = get_comparison_operators(case_sensitive=case_sensitive)
    expressions = []

    for key, value in filters.items():
        if key in LOGICAL_OPERATORS:
            if depth + 1 > max_depth:
                raise FilterError("Filter nesting too deep.")
            if not isinstance(value, list):
                raise FilterError("Invalid filter format.")
            sub_expressions = [
                sub
                for sub in (
                    _parse_filters(
                        model, sub_filter, filterable,
                        case_sensitive=case_sensitive,
                        depth=depth + 1, max_depth=max_depth,
                    )
                    for sub_filter in value
                )
                if sub is not None
            ]
            if sub_expressions:
                expressions.append(LOGICAL_OPERATORS[key](*sub_expressions))

        elif isinstance(value, dict):
            ensure_allowed(key, filterable, FilterError, "Unknown or disallowed filter field.")
            parts = key.split(".")
            for operator, operand in value.items():
                expressions.append(
                    _field_predicate(model, parts, operator, operand, operators)
                )
        else:
            raise FilterError("Invalid filter format.")

    return and_(*expressions) if expressions else None


def _field_predicate(model, parts: List[str], operator: str, operand: Any, operators) -> Any:
    """One field predicate: a direct comparison for a root column, or a correlated
    EXISTS chain for a relationship path. Type validation runs on the leaf column."""
    if operator not in operators:
        raise FilterError("Invalid or unsupported operator.")

    filter_operators = getattr(model, "__filter_operators__", None)
    field_path = ".".join(parts)

    # A path that terminates on a relationship is valid only for $isnull/$isnotnull,
    # compiling to NOT EXISTS / EXISTS ("has no related row" / "has one").
    if operator in NULL_OPERATORS:
        rel = _maybe_relationship_existence(model, parts)
        if rel is not None:
            return _relationship_existence_predicate(
                model, parts, operator, field_path, filter_operators, rel
            )

    def make_leaf(column):
        # type-aware (spec §9) + per-field operator restriction, on the leaf
        validate_field_operator(column, operator, field_path, filter_operators)
        if operator in NULL_OPERATORS:
            return operators[operator](column)
        value = coerce_operand(column, operator, operand)  # value-type gate (400 not 500)
        return operators[operator](column, value)

    leaf, _ = describe_path(model, parts)
    predicate = make_leaf(leaf)
    return predicate if len(parts) == 1 else _wrap_relationship(model, parts, predicate)


def _maybe_relationship_existence(model, parts: List[str]):
    """``(rel_attr, is_to_many)`` if ``parts`` ends on a relationship, else None
    (a column path — handled by the normal leaf logic)."""
    try:
        return describe_relationship_leaf(model, parts)
    except FilterError:
        return None


def _relationship_existence_predicate(
    model, parts, operator, field_path, filter_operators, rel
):
    """Compile ``$isnull``/``$isnotnull`` on a relationship path to NOT EXISTS /
    EXISTS, honoring any per-field operator restriction on the path."""
    if filter_operators:
        restriction = filter_operators.get(field_path)
        if restriction is not None and operator not in restriction:
            raise FilterError("Operator not allowed for this field.")
    final_attr, is_to_many = rel
    exists = final_attr.any() if is_to_many else final_attr.has()
    inner = ~exists if operator == "$isnull" else exists
    return inner if len(parts) == 1 else _wrap_relationship(model, parts, inner)


def _wrap_relationship(model, parts: List[str], inner: Any) -> Any:
    """Wrap a prebuilt leaf predicate in the ``.has()`` (to-one) / ``.any()``
    (to-many) chain for ``parts[:-1]``, yielding a correlated EXISTS. Auto-selected
    by ``uselist`` — the caller never chooses join vs EXISTS. Shared by filters and
    search; the path is assumed already validated by ``describe_path``."""
    name, rest = parts[0], parts[1:]
    rel_attr = getattr(model, name)
    prop = rel_attr.property
    wrapped = inner if len(rest) == 1 else _wrap_relationship(prop.mapper.class_, rest, inner)
    return rel_attr.any(wrapped) if prop.uselist else rel_attr.has(wrapped)


def _build_search(model, term: str, searchable: frozenset) -> Optional[Any]:
    """OR a single search term across the declared searchable paths.

    Relationship paths compile to correlated EXISTS (to-many included); root
    columns compile directly. The client supplies only the term, never the field
    list, so there is no per-field allowlist check here.
    """
    expressions = []
    for path in sorted(searchable):
        parts = path.split(".")
        leaf, _ = describe_path(model, parts)
        expr = _search_leaf(leaf, term)
        if expr is None:
            continue
        expressions.append(expr if len(parts) == 1 else _wrap_relationship(model, parts, expr))
    return or_(*expressions) if expressions else None


def _search_leaf(column: Any, term: str):
    """Per-column-type search expression, or None when the term doesn't apply.

    Enum search matches by VALUE (resolving members whose value contains the term),
    consistent with ``$contains`` filtering — not the stored member name.
    """
    if is_enum_column(column):
        members = enum_value_members(column, term)
        if members is None:  # raw value enum (no Python class) -> text match
            return cast(column, String).ilike(f"%{term}%")
        return column.in_(members)
    if is_string_column(column):
        return column.ilike(f"%{term}%")
    if is_integer_column(column):
        return (column == int(term)) if term.isdigit() else None
    if is_boolean_column(column):
        low = term.casefold()
        if low in ("true", "false"):
            return column == (low == "true")
        return None
    return None


def _apply_sort(
    model,
    sort_value: str,
    query: Select,
    sortable: frozenset,
    *,
    case_sensitive: bool,
) -> Select:
    joins: JoinCache = {}  # path-keyed; reused across multi-clause sorts
    order_expressions = []
    for path_parts, direction in _parse_sort_clauses(sort_value):
        field_path = ".".join(path_parts)
        ensure_allowed(field_path, sortable, SortError, "Unknown or disallowed sort field.")
        column, query = resolve_path(model, path_parts, query, joins)
        expr = _sort_expr(column, case_sensitive=case_sensitive)
        order_expressions.append(asc(expr) if direction == "asc" else desc(expr))
    if order_expressions:
        query = query.order_by(*order_expressions)
    return query


def _parse_sort_clauses(sort_value: str) -> List[Tuple[List[str], str]]:
    """Parse ``"name:asc,organization.name:desc"`` (dot or double-underscore notation)."""
    if not sort_value or not sort_value.strip():
        return []

    parsed: List[Tuple[List[str], str]] = []
    for clause in (c.strip() for c in sort_value.split(",")):
        if not clause:
            continue
        if ":" in clause:
            raw_field, _, raw_dir = clause.partition(":")
            raw_field = raw_field.strip()
            raw_dir = raw_dir.strip().lower() or "asc"
        else:
            raw_field, raw_dir = clause, "asc"

        if not raw_field:
            raise SortError("Invalid sort field.")
        if raw_dir not in ("asc", "desc"):
            raise SortError("Invalid sort direction.")

        path_parts = [p.strip() for p in raw_field.replace("__", ".").split(".")]
        if any(not p for p in path_parts):
            raise SortError("Invalid sort field.")
        parsed.append((path_parts, raw_dir))

    return parsed


def _sort_expr(column: Any, *, case_sensitive: bool):
    """Sort expression. Real date/datetime columns sort directly; strings sort
    case-insensitively by default; enums are cast to text before ``lower()``.

    The fork's fragile "string column named ``*_at`` is a timestamp" heuristic is
    intentionally dropped (spec §16): fix the column type instead.
    """
    if is_datetime_like_column(column):
        return column
    if not case_sensitive:
        if is_enum_column(column):
            return func.lower(cast(column, String))
        if is_string_column(column):
            return func.lower(column)
    return column
