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

    ``__filter_operators__`` (optional) restricts *which operators* a filterable
    field accepts, intersected with what its type already allows. Use it to expose
    a field for exact-match filtering without also exposing the substring family
    (``$startswith``/``$contains``), which on a string field is a blind-enumeration
    oracle: a caller can recover stored values (emails, phones) from result counts
    alone, even without read access to the field. The declared set is the complete
    whitelist for that field — operators not listed (including ``$isnull``) are
    rejected. Fields absent from the map keep their full type-allowed set.

    Example::

        class User(Base, Queryable):
            __filterable__ = frozenset({"status", "username", "user.email", "organization.name"})
            __sortable__   = frozenset({"created_at", "username"})
            __searchable__ = frozenset({"username", "organization.name"})
            # email: exact-match / set only — no substring enumeration
            __filter_operators__ = {"user.email": frozenset({"$eq", "$in"})}
    """

    __filterable__: frozenset[str] = frozenset()
    __sortable__: frozenset[str] = frozenset()
    __searchable__: frozenset[str] = frozenset()
    #: Optional per-field operator allowlist; field path -> permitted operators.
    __filter_operators__: dict[str, frozenset[str]] = {}
