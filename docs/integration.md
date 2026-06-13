# FastAPI integration

## `QueryParams`

`QueryParams` is a FastAPI-injectable dependency exposing the four query-string
parameters: `filters`, `sort`, `search`, `case_sensitive`. Depend on it in the
router and pass it through to `build_query` — keep the builder out of the route
handler and inside your data/query layer.

```python
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from querybuilder import QueryParams, build_query

router = APIRouter()

# queries/users.py — the data layer owns the builder and the base scope
async def list_users(db: AsyncSession, org_id: int, params: QueryParams):
    stmt = build_query(User, params)
    stmt = stmt.where(User.org_id == org_id, User.is_deleted.is_(False))  # base scope
    result = await db.execute(stmt)
    return result.scalars().all()

# routers/users.py — the router just forwards params
@router.get("/users")
async def get_users(
    params: QueryParams = Depends(),
    db: AsyncSession = Depends(get_db),
    ctx: CompanyContext = Depends(get_context),
):
    return await list_users(db, ctx.org_id, params)
```

The query string the client sends:

```text
GET /users?filters={"status":{"$eq":"active"}}&sort=created_at:desc&search=jdoe
```

## Pagination

The library ships an offset-pagination envelope and a turnkey runner — see
[Pagination & query-config](pagination.md):

```python
from querybuilder import list_and_paginate

rows, meta = await list_and_paginate(
    db, User, params, page_params,
    scope=lambda stmt: stmt.where(User.is_deleted.is_(False)),
)
```

Because `build_query` returns a plain `Select`, it also composes with whatever
pagination you already use — `.limit()/.offset()`, a `COUNT(*)` over the same
statement, or a library such as `fastapi-pagination`.

Relationship filters/search are correlated `EXISTS`, so the count is correct
(no fan-out duplicates).

## Validate at startup

Register a startup check so a bad allowlist entry fails fast:

```python
from contextlib import asynccontextmanager
from querybuilder import validate_queryables

@asynccontextmanager
async def lifespan(app):
    validate_queryables(User, Order, Invoice)   # raises QueryConfigurationError on a bad path
    yield
```

## OpenAPI note

The filter parameter is an opaque JSON string in Swagger (`filters: string`) — a
deliberate tradeoff: the filter-builder UI constructs the payload, and the
operator grammar is documented in the [operator reference](operators.md) rather
than via generated parameter docs.

## Notes

- `company_id` / tenant scope comes from your request context, never from the
  filter payload — the builder never reads it.
- The builder is async-safe: it only constructs a `Select`; you execute it on your
  `AsyncSession` as usual.
