# Guide

## The `Queryable` mixin (deny-by-default)

A model declares what may be filtered, sorted, and searched — and nothing else is
allowed. Add the mixin and the three frozensets:

```python
from querybuilder import Queryable

class User(Base, Queryable):
    __filterable__ = frozenset({
        "username", "status", "age", "created_at",
        "organization.name", "organization.region.name",  # to-one chains
        "posts.title",                                     # to-many (EXISTS)
    })
    __sortable__   = frozenset({"username", "status", "created_at", "organization.name"})
    __searchable__ = frozenset({"username", "organization.name", "posts.title"})
```

- A field path absent from the relevant set produces a **400**.
- The three sets are independent: a field can be sortable without being filterable.
- Relationship paths use dotted notation; every segment must be a real
  relationship and the leaf must be a real column.

## Endpoint-level narrowing

The model declares the maximum; an endpoint may expose a **subset** (never a
superset):

```python
stmt = build_query(User, params, allowed_filters={"status", "username"})
```

Passing a field the model never declared is a configuration error
(`QueryConfigurationError`), not a client 400.

## Startup validation

Catch typos and misconfigured allowlists at deploy time rather than per request:

```python
from querybuilder import validate_queryables

validate_queryables(User, Order, Invoice)   # in app startup, after models import
```

It checks every declared path resolves to a real leaf column, and that
`__sortable__` contains no to-many path (you can't `ORDER BY` a to-many). Run it
**after** all models are imported (mappers must be configured).

## Relationships (EXISTS)

Relationship paths in **filters and search** compile to a correlated `EXISTS`,
chosen automatically by relationship direction:

- to-one → `.has(...)`
- to-many → `.any(...)`
- chains nest, e.g. `posts.category.name` → `posts.any(category.has(name == ...))`

```text
{"posts.title": {"$contains": "hello"}}
  ->  EXISTS (SELECT 1 FROM posts WHERE posts.author_id = users.id
                                    AND lower(posts.title) LIKE lower('%hello%'))
```

This never multiplies root rows (no fan-out, no `DISTINCT`), and two paths to the
same model — e.g. `home_address.city` and `work_address.city` — are independent
EXISTS that cannot collide.

**Semantics.** A predicate on `rel.col` matches rows that *have a related row
satisfying it*. A row with **no related row matches no relationship predicate** —
including negatives: `{"organization.name": {"$ne": "acme"}}` means "has an org
whose name ≠ acme", and `{"organization.region.name": {"$isnull": true}}` means
"has a region whose name is null" (not "has no region"). A relationship-level
"has / has-no related row" filter is out of scope for now.

## Sorting

```text
sort=created_at:desc,organization.name:asc       # dot notation
sort=organization__name:asc                       # double-underscore also accepted
```

- Validated against `__sortable__`; unknown field or bad direction → 400.
- String sorting is case-insensitive by default (`case_sensitive=true` to opt out);
  enums are cast to text before `lower(...)`; real date/datetime columns sort
  directly.
- Relationship sort paths use a **path-keyed LEFT JOIN** (sorting must never drop
  rows, and the column must be projected to be ordered). To-many sort paths are
  rejected.

## Searching

A single `search` term is OR-combined across the declared `__searchable__` set:

- string → `ILIKE '%term%'`; enum → matched **by value** (same as `$contains`);
  integer → exact match when the term is a number; boolean → `true` / `false`.
- Relationship search paths use the same `EXISTS` as filters, so **to-many search**
  works without fan-out.
- Only declared paths are searched — the client supplies the term, never the field
  list.

## Errors

All client-input failures return **HTTP 400** with a generic, schema-free message
— never a model class name or column list. Examples: `Unknown or disallowed
filter field.`, `Operator not allowed for this field.`, `Invalid filter format.`
Developer misconfiguration (e.g. widening an endpoint past the model) raises
`QueryConfigurationError`, which is a bug to fix, not a client error.

## Payload limits

`build_query` bounds the filter payload (spec-driven, overridable):

```python
build_query(User, params, max_filter_bytes=8192, max_filter_depth=10)
```

- `max_filter_bytes` — reject oversized filter JSON → `Filter payload too large.`
- `max_filter_depth` — reject deep `$and`/`$or` nesting → `Filter nesting too deep.`

## Caller-owned base scope

`build_query` returns `select(model)` plus the filter/search/sort predicates. It
**never** adds or inspects your mandatory scope — tenant, soft-delete, visibility.
AND your own `WHERE` onto the result:

```python
stmt = build_query(User, params)
stmt = stmt.where(User.org_id == ctx.org_id, User.is_deleted.is_(False))
```
