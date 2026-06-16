"""Deny-by-default allowlist enforcement and endpoint-level narrowing.

The model declares the maximum via the Queryable frozensets. An endpoint may pass
a subset through ``build_query``'s ``allowed_*`` arguments to expose less, but a
subset containing a field the model never declared is a configuration error.
"""

from __future__ import annotations

from typing import Iterable, Optional, Type


def effective_allowlist(model, attr: str, override: Optional[Iterable[str]]) -> frozenset:
    """Resolve the effective allowlist for one dimension.

    Returns the model's declared set, or — when an endpoint override is given —
    the override, after verifying it does not widen beyond the declaration.
    Raises :class:`QueryConfigurationError` (a programmer error) on widening.
    """
    from .errors import QueryConfigurationError

    declared = frozenset(getattr(model, attr, frozenset()))
    if override is None:
        return declared
    override_set = frozenset(override)
    widened = override_set - declared
    if widened:
        raise QueryConfigurationError(
            f"Endpoint {attr} allowlist widens beyond the model declaration: "
            f"{sorted(widened)}"
        )
    return override_set


def ensure_allowed(
    field_path: str,
    allowed: frozenset,
    error_cls: Type[Exception],
    message: str,
) -> None:
    """Raise ``error_cls(message)`` if ``field_path`` is not allowlisted."""
    if field_path not in allowed:
        raise error_cls(message)


def validate_queryable(model) -> None:
    """Validate a model's Queryable allowlists at startup (spec §8).

    Every declared path must resolve to a real leaf column — each segment a real
    relationship, the leaf a real column — so typos like ``"organizaton.name"``
    fail at deploy time rather than per request. ``__sortable__`` additionally may
    not cross a to-many relationship (you can't ``ORDER BY`` a to-many); to-many
    paths are fine in ``__filterable__`` / ``__searchable__`` (they compile to
    EXISTS). Raises :class:`QueryConfigurationError` naming the offending path.

    Call once at startup, e.g. ``validate_queryables(User, Order, ...)``. Run it
    *after* all models are imported (i.e. in app startup, not at a module top
    level): it reads relationship metadata, which requires SQLAlchemy mappers to
    be configured — calling it too early surfaces SQLAlchemy's own error, not a
    :class:`QueryConfigurationError`.
    """
    from .errors import FilterError, QueryConfigurationError
    from .resolver import describe_path, describe_relationship_leaf
    from .validation import allowed_operators_for

    name = getattr(model, "__name__", repr(model))
    for attr, allow_to_many in (
        ("__filterable__", True),
        ("__searchable__", True),
        ("__sortable__", False),
    ):
        for path in getattr(model, attr, frozenset()):
            try:
                _, has_to_many = describe_path(model, path.split("."))
            except FilterError:
                # In __filterable__ a path may instead terminate on a relationship
                # (valid for $isnull/$isnotnull → NOT EXISTS / EXISTS).
                if attr == "__filterable__":
                    try:
                        describe_relationship_leaf(model, path.split("."))
                        continue
                    except FilterError:
                        pass
                raise QueryConfigurationError(
                    f"{name}.{attr}: path {path!r} does not resolve to a column."
                )
            if has_to_many and not allow_to_many:
                raise QueryConfigurationError(
                    f"{name}.{attr}: path {path!r} crosses a to-many relationship, "
                    f"which cannot be sorted."
                )

    # Per-field operator restrictions must reference a filterable field and may not
    # name operators the field's type already forbids (an unreachable declaration).
    filterable = frozenset(getattr(model, "__filterable__", frozenset()))
    for path, ops in (getattr(model, "__filter_operators__", None) or {}).items():
        if path not in filterable:
            raise QueryConfigurationError(
                f"{name}.__filter_operators__: {path!r} is not in __filterable__."
            )
        leaf, _ = describe_path(model, path.split("."))
        unreachable = frozenset(ops) - allowed_operators_for(leaf)
        if unreachable:
            raise QueryConfigurationError(
                f"{name}.__filter_operators__: {sorted(unreachable)} not valid for "
                f"the type of {path!r}."
            )


def validate_queryables(*models) -> None:
    """Validate several models' allowlists — call once at app startup."""
    for model in models:
        validate_queryable(model)
