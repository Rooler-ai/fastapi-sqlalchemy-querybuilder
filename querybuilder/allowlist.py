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
