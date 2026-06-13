# Pagination & query-config

Beyond building the `Select`, the library ships the two things every list endpoint
also needs: a standard **offset-pagination** envelope, and a **query-config**
introspection so a frontend filter-builder can render itself.

## The response envelope

Every list endpoint returns the same shape:

```json
{
  "items": [ ... ],
  "meta": { "total": 137, "page": 2, "limit": 25, "total_pages": 6, "has_next": true, "has_prev": true }
}
```

`Page[T]` and `PageMeta` are the Pydantic models for it:

```python
from querybuilder import Page, PageMeta

@router.get("/users", response_model=Page[UserRead])
async def list_users(...):
    rows, meta = await ...        # see below
    return Page[UserRead](items=[UserRead.model_validate(r) for r in rows], meta=meta)
```

## Request params

`PageParams` is a FastAPI dependency exposing `page` (1-based) and `limit`:

```python
from fastapi import Depends
from querybuilder import PageParams

@router.get("/users")
async def list_users(p: PageParams = Depends(), ...):
    ...
```

Defaults are `page=1`, `limit=25`, capped at `100`. For a different default/cap,
build a variant with the `page_params` factory:

```python
from querybuilder import page_params

p: PageParams = Depends(page_params(default=50, max_=200))
```

## Two ways to paginate

### Turnkey — `list_and_paginate`

The common case: build the query, apply your base scope, eager-load, and paginate
in one call.

```python
from sqlalchemy.orm import selectinload
from querybuilder import QueryParams, PageParams, list_and_paginate

# data/query layer
async def list_users(db, company_id: int, q: QueryParams, p: PageParams):
    def scope(stmt):                                  # caller-owned base scope
        return stmt.where(User.company_id == company_id, User.is_deleted.is_(False))

    return await list_and_paginate(
        db, User, q, p,
        scope=scope,
        options=[selectinload(User.posts)],           # to-many → selectinload
    )
```

`list_and_paginate` runs `build_query` → your `scope` → eager `options` →
`paginate`, and returns `(rows, meta)`.

`scope` is a `ScopeFn` — a `Select -> Select` callable that applies your mandatory
predicates. The builder is purely additive and **never** injects tenant / soft-delete
/ visibility scope; that is always the caller's `scope`. For directly-scoped models
it is a `.where(...)`; for indirectly-scoped models it can be a `.join(...).where(...)`
chain.

!!! warning "The scope must live inside the statement"
    `paginate` counts with `select(func.count()).select_from(stmt.order_by(None).subquery())`.
    The outer count statement has **no ORM mapper**, so any scope you rely on *outside*
    the statement — e.g. a session-level scoping ORM event — will not fire on the count
    path even if it fires on the fetch. Apply tenant/visibility predicates **inside**
    `stmt` (which `scope` does) or the `total` is computed unscoped and leaks across
    tenants.

!!! note "Eager loading"
    Use `selectinload` for to-many relations — it runs a separate query and is safe
    under `LIMIT`. A `joinedload` of a collection truncates rows under `LIMIT`.

### Bring-your-own query — `build_page_meta`

When an endpoint keeps its own count/fetch logic (aggregates, raw SQL, a union)
but should still emit the standard envelope:

```python
from querybuilder import build_page_meta

total = await db.scalar(my_count_query)
rows = (await db.execute(my_page_query)).scalars().all()
meta = build_page_meta(total=total, page=p.page, limit=p.limit)
return Page[UserRead](items=[...], meta=meta)
```

You can also call `paginate(db, stmt, p)` directly if you have a `Select` but don't
need the `scope`/`options` plumbing of `list_and_paginate`.

## Describing the query surface — `build_query_config`

`build_query_config(model)` introspects a `Queryable` model's allowlists into a
frontend-facing config: for each filterable field, its logical type, the operators
valid for that type, and (for enums) the allowed values. It is derived from the same
`describe_path` and `allowed_operators_for` rules `build_query` enforces, so the
config can never drift from what the API actually accepts.

```python
from querybuilder import build_query_config, QueryConfig

@router.get("/users/query-config", response_model=QueryConfig)
async def users_query_config():
    return build_query_config(User)
```

```json
{
  "filterable": {
    "status":           { "type": "enum",    "operators": ["$eq","$ne","$in","$nin","$contains", ...], "values": ["active","inactive"] },
    "age":              { "type": "integer", "operators": ["$eq","$ne","$gt","$gte","$lt","$lte","$in","$nin","$isnull","$isnotnull"], "values": null },
    "organization.name":{ "type": "string",  "operators": ["$eq","$ne","$in","$nin","$contains", ...], "values": null }
  },
  "sortable": ["created_at", "username"],
  "searchable": ["username", "organization.name"]
}
```

Enum `values` are the member **values** (what you filter by), not the stored member
names — consistent with how enum filtering works (see the
[operator reference](operators.md)).
