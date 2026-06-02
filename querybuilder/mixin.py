"""The Queryable mixin: declarative, deny-by-default policy declared on the model.

This is the Pythonic equivalent of a Spatie/Eloquent trait — the model declares
the maximum set of fields that may ever be filtered, sorted, or searched. An
endpoint may narrow these further (see ``build_query``'s ``allowed_*`` arguments)
but can never widen beyond them.
"""

from __future__ import annotations


class Queryable:
    """Declarative allowlist for query building. Deny-by-default.

    A field path is filterable / sortable / searchable **only** if it appears in
    the matching frozenset. Relationship paths use dotted notation, e.g.
    ``"organization.name"``. The three sets are independent: a field may be
    sortable without being filterable.

    Example::

        class User(Base, Queryable):
            __filterable__ = frozenset({"status", "username", "organization.name"})
            __sortable__   = frozenset({"created_at", "username"})
            __searchable__ = frozenset({"username", "organization.name"})
    """

    __filterable__: frozenset[str] = frozenset()
    __sortable__: frozenset[str] = frozenset()
    __searchable__: frozenset[str] = frozenset()
