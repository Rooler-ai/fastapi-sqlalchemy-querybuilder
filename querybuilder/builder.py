"""The build pipeline: ``build_query`` turns request params into a SQLAlchemy
``Select``, additively.

Pipeline order (spec §10):
1. Start from ``select(model)``. The caller owns the mandatory base scope
   (e.g. tenant / soft-delete / visibility filters); the builder never adds nor
   inspects it — it ANDs cleanly onto whatever the caller has.
2. Filters — deny-by-default allowlist, then a predicate per field. Relationship
   paths compile to correlated EXISTS (``.has()`` for to-one, ``.any()`` for
   to-many), so they never join or fan-out the root; root columns compile directly.
3. Search — OR across the declared searchable set (path-keyed JOINs).
4. Sort — validated against the sortable set (path-keyed JOINs).

Search and sort share one path-keyed join cache so a relationship is joined at
most once across them; filters add no joins.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import String, asc, cast, desc, func, or_, select
from sqlalchemy.orm import RelationshipProperty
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
from .operators import LOGICAL_OPERATORS, NULL_OPERATORS, get_comparison_operators
from .resolver import JoinCache, resolve_path
from .validation import validate_operator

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
    joins: JoinCache = {}  # shared across filters + search + sort (spec §10)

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
        expr, query = _build_search(model, search, query, joins, searchable)
        if expr is not None:
            query = query.where(expr)

    sort = getattr(params, "sort", None)
    if sort:
        query = _apply_sort(
            model, sort, query, joins, sortable,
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

    def make_leaf(column):
        validate_operator(column, operator)  # type-aware (spec §9), on the leaf
        if operator in NULL_OPERATORS:
            return operators[operator](column)
        return operators[operator](column, operand)

    if len(parts) == 1:
        return make_leaf(_root_column(model, parts[0]))
    return _relationship_predicate(model, parts, make_leaf)


def _root_column(model, name: str) -> Any:
    attr = getattr(model, name, None)
    if attr is None or isinstance(getattr(attr, "property", None), RelationshipProperty):
        # Missing, or a bare relationship with no leaf column.
        raise FilterError("Unknown or disallowed filter field.")
    return attr


def _relationship_predicate(model, parts: List[str], make_leaf) -> Any:
    """Compose ``.has()`` (to-one) / ``.any()`` (to-many) from the leaf outward, so
    the path becomes a correlated EXISTS that never multiplies root rows.
    Auto-selected by ``uselist`` — the caller never chooses join vs EXISTS."""
    name, rest = parts[0], parts[1:]
    rel_attr = getattr(model, name, None)
    prop = getattr(rel_attr, "property", None)
    if not isinstance(prop, RelationshipProperty):
        raise FilterError("Unknown or disallowed filter field.")

    related = prop.mapper.class_
    if len(rest) == 1:
        leaf = getattr(related, rest[0], None)
        if leaf is None or isinstance(getattr(leaf, "property", None), RelationshipProperty):
            raise FilterError("Unknown or disallowed filter field.")
        inner = make_leaf(leaf)
    else:
        inner = _relationship_predicate(related, rest, make_leaf)

    return rel_attr.any(inner) if prop.uselist else rel_attr.has(inner)


def _build_search(
    model,
    term: str,
    query: Select,
    joins: JoinCache,
    searchable: frozenset,
) -> Tuple[Optional[Any], Select]:
    """OR a single search term across the declared searchable paths.

    Iterates the declared set (sorted for deterministic SQL); the client supplies
    only the term, never the field list, so there is no per-field allowlist check
    here. To-one paths join without fan-out, so no DISTINCT is needed.
    """
    expressions = []
    for field_path in sorted(searchable):
        column, query = resolve_path(model, field_path.split("."), query, joins)
        expr = _search_expr(column, term)
        if expr is not None:
            expressions.append(expr)
    return (or_(*expressions) if expressions else None), query


def _search_expr(column: Any, term: str):
    """Per-column-type search expression, or None when the term doesn't apply."""
    if is_enum_column(column):
        return cast(column, String).ilike(f"%{term}%")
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
    joins: JoinCache,
    sortable: frozenset,
    *,
    case_sensitive: bool,
) -> Select:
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
