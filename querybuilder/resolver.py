"""Path-aware relationship resolver — the fork's central correctness fix.

The join cache is keyed by ``(relationship_path_tuple, target_model)`` rather than
by target model class alone, so two distinct paths to the same model (e.g.
``home_address.city`` and ``work_address.city``, both to ``Address``) get two
distinct aliases instead of colliding into one. The cache is shared across filters, search, and
sort within a single ``build_query`` call so a relationship is joined at most once.

To-one relationships use a path-aliased LEFT OUTER JOIN. To-many relationships are
rejected here — the correlated-EXISTS strategy for to-many lands in Phase 3.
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
                # A plain join across a to-many would multiply root rows and
                # corrupt the count. Filters handle to-many via correlated EXISTS
                # (see builder._relationship_predicate); sorting/searching by a
                # to-many column is not supported (you can't ORDER BY / ILIKE it).
                raise QueryConfigurationError(
                    "To-many relationship paths are not supported for sorting or searching."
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
