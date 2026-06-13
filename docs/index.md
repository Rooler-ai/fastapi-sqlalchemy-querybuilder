# fastapi-sqlalchemy-querykit

Deny-by-default declarative **filtering, sorting, and searching** for **FastAPI +
SQLAlchemy 2.0** (async-safe).

A list endpoint accepts a structured request — a JSON filter object, a sort
string, a search term — and the library turns it into a safe SQLAlchemy `Select`.
A field is queryable **only** if the model explicitly declares it; everything else
is a generic `400`.

```bash
pip install fastapi-sqlalchemy-querykit
```

!!! note
    The distribution is **`fastapi-sqlalchemy-querykit`**; the import package is
    **`querybuilder`** (`from querybuilder import build_query`).

## Why

- **Deny by default.** Undeclared fields return a generic 400 — never a silent or
  accidental query. The opposite of the open-by-default libraries this derives from.
- **Policy on the model.** A `Queryable` mixin lists the allowed fields once;
  endpoints may narrow but never widen.
- **Correct relationships.** Filters and search across relationships compile to
  correlated `EXISTS` (`.has()` / `.any()`) — no row fan-out, no `DISTINCT`,
  to-many supported. Two paths to the same model never collide.
- **Type-aware.** Operators are validated against the column type (`$contains` on
  an integer → 400). Enums match by value and are Postgres-safe.
- **Caller-owned scope.** The builder is purely additive — it never adds or
  inspects your tenant / soft-delete / visibility `WHERE`.
- **Tiny surface.** Runtime dependencies: `fastapi`, `sqlalchemy`, and `pydantic`
  (which `fastapi` already requires). Ships `py.typed`.

## 60-second example

```python
from querybuilder import Queryable, QueryParams, build_query

class User(Base, Queryable):
    __filterable__ = frozenset({"status", "username", "age", "organization.name"})
    __sortable__   = frozenset({"created_at", "username"})
    __searchable__ = frozenset({"username", "organization.name"})

# in your data/query layer
async def list_users(db, params: QueryParams):
    stmt = build_query(User, params)               # filters + search + sort
    stmt = stmt.where(User.is_deleted.is_(False))   # your base scope, untouched
    return (await db.execute(stmt)).scalars().all()
```

```text
GET /users?filters={"status":{"$eq":"active"},"organization.name":{"$contains":"acme"}}
          &sort=created_at:desc&search=jdoe
```

## Where to next

- **[Operator reference](operators.md)** — the JSON wire format and every operator.
- **[Guide](guide.md)** — the `Queryable` mixin, relationships, search, sort,
  errors, limits, and startup validation.
- **[FastAPI integration](integration.md)** — wiring `QueryParams` into endpoints.

## Credits

A derivative work of
[fastapi-querybuilder](https://github.com/bhadri01/fastapi-querybuilder) by
bhadri01 (MIT). MIT licensed — see `LICENSE` and `NOTICE`.
