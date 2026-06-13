"""End-to-end pagination over async SQLite (``paginate`` + ``list_and_paginate``).

Uses ``asyncio.run`` rather than pytest-asyncio; ``StaticPool`` keeps ``create_all``
and the queries on a single in-memory connection (otherwise each checkout is a
fresh, empty database).
"""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from querybuilder import build_query, list_and_paginate, paginate
from querybuilder.pagination import PageParams

from models import Address, Base, Organization, Region, Status, User, make_params


def _run(coro):
    return asyncio.run(coro)


async def _fresh_session() -> AsyncSession:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return AsyncSession(engine)


async def _seed(session: AsyncSession) -> None:
    org = Organization(name="acme", region=Region(name="west"))
    addr = Address(city="A")
    session.add_all([org, addr])
    await session.flush()
    for i in range(5):
        session.add(
            User(
                username=f"u{i}",
                status=Status.ACTIVE if i % 2 == 0 else Status.INACTIVE,
                home_address=addr,
                work_address=addr,
                organization=org,
            )
        )
    await session.commit()


async def _paginate_scenario():
    session = await _fresh_session()
    async with session:
        await _seed(session)
        stmt = build_query(User, make_params(sort="username:asc"))
        rows, meta = await paginate(session, stmt, PageParams(page=1, limit=2))
        return [r.username for r in rows], meta


async def _scoped_scenario():
    session = await _fresh_session()
    async with session:
        await _seed(session)

        def scope(stmt):
            return stmt.where(User.status == Status.ACTIVE)

        rows, meta = await list_and_paginate(
            session, User, make_params(), PageParams(page=1, limit=10), scope=scope
        )
        return meta.total, len(rows)


def test_paginate_returns_first_page_and_full_total():
    usernames, meta = _run(_paginate_scenario())
    assert usernames == ["u0", "u1"]  # order_by stripped from count, kept on fetch
    assert meta.total == 5
    assert meta.total_pages == 3
    assert meta.has_next is True
    assert meta.has_prev is False


def test_scope_constrains_the_pagination_count():
    total, returned = _run(_scoped_scenario())
    # 3 ACTIVE users (i = 0, 2, 4). A correct count means the scope landed inside
    # stmt and reached the count subquery — not just the fetch.
    assert total == 3
    assert returned == 3
