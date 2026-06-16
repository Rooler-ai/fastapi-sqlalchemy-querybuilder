"""Path-aware relationship resolver, used by **sort** (relationships in ORDER BY).

The join cache is keyed by ``(relationship_path_tuple, target_model)`` rather than
by target model class alone, so two distinct sort paths to the same model (e.g.
``home_address.city`` and ``work_address.city``, both to ``Address``) get two
distinct aliases instead of colliding into one.

To-one relationships use a path-aliased LEFT OUTER JOIN (so sorting never drops
rows). To-many relationships are rejected — you can't ``ORDER BY`` a to-many
column. Filters and search compile relationships to correlated EXISTS instead
(see ``builder``); ``describe_path`` below is the shared no-join path walker they
use to find the leaf column.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from sqlalchemy.orm import RelationshipProperty, aliased
from sqlalchemy.sql import Select

from .errors import FilterError, QueryConfigurationError

#: (relationship path tuple, target model) -> alias
JoinCache = Dict[Tuple[Tuple[str, ...], type], Any]


def resolve_path(
    model: Any,
    path_parts: List[str],
    query: Select,
    joins: JoinCache,
) -> Tuple[Any, Select]:
    """Resolve a field path to ``(column, query)``, adding path-keyed joins.

    ``path_parts`` is the already-split path, e.g. ``["organization", "name"]``. The
    final segment must be a column; every earlier segment must be a to-one
    relationship.
    """
    current = model
    rel_path: List[str] = []

    for index, attr in enumerate(path_parts):
        candidate = getattr(current, attr, None)
        prop = getattr(candidate, "property", None)

        if isinstance(prop, RelationshipProperty):
            if prop.uselist:
                # You can't ORDER BY a to-many column, and a plain join would
                # multiply root rows. (Filters/search handle to-many via EXISTS.)
                raise QueryConfigurationError(
                    "To-many relationship paths cannot be sorted."
                )
            related = prop.mapper.class_
            rel_path.append(attr)
            key = (tuple(rel_path), related)
            if key not in joins:
                alias = aliased(related)
                joins[key] = alias
                query = query.outerjoin(candidate.of_type(alias))
            current = joins[key]
            continue

        # Not a relationship: must be the terminal column.
        if index != len(path_parts) - 1:
            raise FilterError("Unknown or disallowed field.")
        if candidate is None:
            raise FilterError("Unknown or disallowed field.")
        return candidate, query

    # Path ended on a relationship rather than a column.
    raise FilterError("Unknown or disallowed field.")


def describe_relationship_leaf(model: Any, path_parts: List[str]) -> Tuple[Any, bool]:
    """If ``path_parts`` terminates on a **relationship**, return ``(rel_attr,
    is_to_many)`` where ``rel_attr`` is the final relationship bound to its owner
    class (so ``.has()`` / ``.any()`` can be called on it). Every earlier segment
    must be a to-one relationship.

    Used for relationship-existence filters (``$isnull`` / ``$isnotnull`` →
    NOT EXISTS / EXISTS). Raises :class:`FilterError` if the path does not end on a
    relationship, or if an intermediate segment is to-many (a "has no X" across a
    to-many chain is ambiguous and intentionally unsupported).
    """
    current = model
    for index, attr in enumerate(path_parts):
        candidate = getattr(current, attr, None)
        prop = getattr(candidate, "property", None)
        if not isinstance(prop, RelationshipProperty):
            raise FilterError("Unknown or disallowed field.")
        if index == len(path_parts) - 1:
            return candidate, bool(prop.uselist)
        if prop.uselist:
            raise FilterError("Unknown or disallowed field.")
        current = prop.mapper.class_
    raise FilterError("Unknown or disallowed field.")


def describe_path(model: Any, path_parts: List[str]) -> Tuple[Any, bool]:
    """Walk a dotted path WITHOUT joining; return ``(leaf_column, has_to_many)``.

    ``has_to_many`` is True if any traversed relationship is to-many. Used by the
    filter/search EXISTS builders (to find the leaf column) and by
    ``validate_queryable``. Raises :class:`FilterError` if a segment is missing, an
    intermediate segment is not a relationship, or the path does not end on a column.
    """
    current = model
    has_to_many = False
    for index, attr in enumerate(path_parts):
        candidate = getattr(current, attr, None)
        prop = getattr(candidate, "property", None)
        is_last = index == len(path_parts) - 1

        if isinstance(prop, RelationshipProperty):
            if is_last:  # path ends on a relationship, not a column
                raise FilterError("Unknown or disallowed field.")
            has_to_many = has_to_many or bool(prop.uselist)
            current = prop.mapper.class_
        else:
            if not is_last or candidate is None:
                raise FilterError("Unknown or disallowed field.")
            return candidate, has_to_many

    raise FilterError("Unknown or disallowed field.")
