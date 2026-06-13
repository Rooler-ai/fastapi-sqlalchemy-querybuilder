"""Turnkey list path: ``build_query`` → caller ``scope`` → eager ``options`` → paginate.

A thin convenience over :func:`querybuilder.build_query` and
:func:`querybuilder.pagination.paginate` for the common list-endpoint shape. The
caller supplies the mandatory base scope (tenant / soft-delete / visibility) as a
``Select -> Select`` callable; the builder never adds it.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Optional, Sequence, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from .builder import build_query
from .pagination import PageMeta, PageParams, paginate
from .params import QueryParams

# A scope callable receives the built Select and returns it with the caller's
# mandatory predicates applied (tenant / company, soft-delete, visibility). For
# directly-scoped models this is a ``.where(...)``; for indirectly-scoped models it
# is a ``.join(...).where(...)`` chain. It is REQUIRED for correct tenant isolation
# — the builder never adds it, and it must be applied here (inside ``stmt``) so it
# also constrains the pagination count. See :func:`querybuilder.pagination.paginate`.
ScopeFn = Callable[[Select], Select]


async def list_and_paginate(
    db: AsyncSession,
    model: Any,
    q: QueryParams,
    p: PageParams,
    *,
    scope: Optional[ScopeFn] = None,
    options: Optional[Iterable[Any]] = None,
) -> Tuple[Sequence[Any], PageMeta]:
    """Turnkey list path: ``build_query`` → caller ``scope`` → eager ``options`` → paginate.

    Returns ``(rows, meta)``. ``options`` should use ``selectinload`` for to-many
    relations (see :func:`querybuilder.pagination.paginate`).
    """
    stmt = build_query(model, q)
    if scope is not None:
        stmt = scope(stmt)
    if options:
        stmt = stmt.options(*options)
    return await paginate(db, stmt, p)
