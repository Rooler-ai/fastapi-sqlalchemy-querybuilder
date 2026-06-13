"""Offset pagination: request params, response envelope, and a turnkey runner.

Standard list shape::

    { "items": [...], "meta": { total, page, limit, total_pages, has_next, has_prev } }

Two modes: a turnkey :func:`paginate` (and :func:`querybuilder.runner.list_and_paginate`)
that runs the count + page query for you, or :func:`build_page_meta` for endpoints
that keep their own query logic but still want the standard envelope.
"""

from __future__ import annotations

import math
from typing import Any, Generic, List, Sequence, Tuple, TypeVar

from fastapi import Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

T = TypeVar("T")

DEFAULT_LIMIT = 25
MAX_LIMIT = 100


class PageMeta(BaseModel):
    """Pagination metadata for a single page of results."""

    total: int = Field(..., description="Total rows matching the query (all pages)")
    page: int = Field(..., description="Current 1-based page number")
    limit: int = Field(..., description="Page size used for this query")
    total_pages: int = Field(..., description="Total number of pages")
    has_next: bool = Field(..., description="Whether a next page exists")
    has_prev: bool = Field(..., description="Whether a previous page exists")


class Page(BaseModel, Generic[T]):
    """Generic paginated response envelope: ``{items, meta}``."""

    items: List[T] = Field(default_factory=list)
    meta: PageMeta


def build_page_meta(total: int, page: int, limit: int) -> PageMeta:
    """Compute :class:`PageMeta` from raw counts (Mode 2: bring-your-own query).

    Use when an endpoint keeps its own count/fetch logic but should still emit the
    standard envelope.
    """
    limit = max(1, limit)
    total_pages = math.ceil(total / limit) if total else 0
    return PageMeta(
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_prev=page > 1,
    )


class PageParams:
    """FastAPI dependency exposing ``page`` + ``limit`` query params (offset paging).

    Use directly — ``p: PageParams = Depends()`` — or build a variant with a custom
    default/max page size via :func:`page_params`.
    """

    def __init__(
        self,
        page: int = Query(1, ge=1, description="1-based page number"),
        limit: int = Query(
            DEFAULT_LIMIT, ge=1, le=MAX_LIMIT, description="Items per page"
        ),
    ):
        self.page = page
        self.limit = limit

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


def page_params(default: int = DEFAULT_LIMIT, max_: int = MAX_LIMIT):
    """Factory for a :class:`PageParams` dependency with a custom default/max size.

    Mirrors Spatie's configurable ``default_size`` / ``max_results``::

        p: PageParams = Depends(page_params(default=50, max_=200))
    """

    def _dep(
        page: int = Query(1, ge=1, description="1-based page number"),
        limit: int = Query(default, ge=1, le=max_, description="Items per page"),
    ) -> PageParams:
        return PageParams(page=page, limit=limit)

    return _dep


async def paginate(
    db: AsyncSession, stmt: Select, params: PageParams
) -> Tuple[Sequence[Any], PageMeta]:
    """Mode 1 (turnkey): run ``COUNT`` + ``LIMIT/OFFSET`` over ``stmt``.

    Returns ``(rows, meta)``; the endpoint wraps ``rows`` in ``Page[Read]``.

    SCOPE FOOTGUN: the count is built as
    ``select(count()).select_from(stmt.order_by(None).subquery())``, whose outer
    statement has no ORM mapper. Any scope you rely on *outside* ``stmt`` — e.g. a
    session-level scoping ORM event — will NOT fire on this count path even if it
    fires on the fetch. So tenant / soft-delete / visibility predicates MUST live
    INSIDE ``stmt`` (via the ``scope`` callable in
    :func:`querybuilder.runner.list_and_paginate`) to land in the count subquery
    too — otherwise ``total`` is computed unscoped and leaks across tenants.

    Eager-loading rule: to-many relations must use ``selectinload`` (a separate
    query, safe under ``LIMIT``); ``joinedload`` of a collection truncates rows under
    ``LIMIT``. ``.unique()`` defensively dedups joined to-one rows.
    """
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    if total == 0:
        return [], build_page_meta(0, params.page, params.limit)

    rows = (
        (await db.execute(stmt.limit(params.limit).offset(params.offset)))
        .unique()
        .scalars()
        .all()
    )
    return rows, build_page_meta(total, params.page, params.limit)
