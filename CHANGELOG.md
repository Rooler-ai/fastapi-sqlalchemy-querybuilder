# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project aims to follow
[Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-06-16

### Added
- **`Time` column support**: clock-time (`Time`) columns now accept ordering and
  range operators (`$gt`/`$gte`/`$lt`/`$lte`) plus equality, instead of falling to
  equality/null only. Operands are coerced to `datetime.time` (rejecting malformed
  values with a 400), and `build_query_config` labels them `type:"time"`. The
  date-only full-day expansion (which is `DateTime`-specific) does not apply.
- **Relationship-existence filters**: a filter path may now terminate on a
  **relationship** for `$isnull` / `$isnotnull` only, compiling to NOT EXISTS /
  EXISTS — i.e. "has no related row" (`{"dispatcher": {"$isnull": true}}`) and
  "has one". To-one uses `~rel.has()` / `rel.has()`, to-many uses `~rel.any()` /
  `rel.any()`. Intermediate to-many segments remain unsupported (a "has no X"
  across a to-many chain is ambiguous). Such paths are now legal in
  `__filterable__` (still rejected in `__sortable__` / `__searchable__`, which
  require a column), `validate_queryable` accepts them, and `build_query_config`
  surfaces them as `type:"relationship"` with `["$isnull","$isnotnull"]`. New
  resolver helper `describe_relationship_leaf`.
- **Per-field operator allowlist** (`__filter_operators__`): a model may declare
  `{field_path: {operators}}` to restrict which operators a filterable field
  accepts, intersected with what its type already allows. This closes the
  enumeration-oracle gap — a String field could be exposed for exact-match
  filtering (`$eq`/`$in`) without also exposing the substring family
  (`$startswith`/`$contains`/…), which leaks stored values (emails, phones) via
  result counts even without read access to the field. The declared set is the
  complete whitelist for that field (operators not listed, including `$isnull`,
  are rejected); fields absent from the map keep their full type-allowed set.
  `build_query_config` reflects the restriction, and `validate_queryable` rejects
  at startup a restriction on a non-filterable field or one naming operators the
  field's type forbids. New helpers `validation.operators_for_field` /
  `validate_field_operator`.

### Fixed
- **Operand values are now type-checked → bad input is a 400, not a 500.** A
  filter operand that did not match its column's Python type (e.g.
  `{"age": {"$gt": "abc"}}` on an integer column, or a non-numeric element inside
  `$in`) previously passed straight through to SQLAlchemy and raised at the
  database (`operator does not exist: integer > character varying`), surfacing as
  an **HTTP 500**. Operands are now validated/coerced against the leaf column's
  Python type before the predicate is built, raising a generic `FilterError`
  (400) on mismatch. Numeric strings are coerced (`"5"` → `5`) so legitimate
  string-encoded numbers still compare correctly; enum, string, and unrecognized
  column types are passed through unchanged (enum operands already resolve to
  members downstream, never a 500). Non-string operands on datetime columns
  (which would compile to `ts > 5`) are likewise rejected. Closes the class of
  bug where any client could trivially 500 every list endpoint with malformed
  input.

## [0.2.0] - 2026-06-13

### Added
- **Offset pagination** (`querybuilder.pagination`): the `Page[T]` / `PageMeta`
  response envelope, the `PageParams` dependency (plus a `page_params(default=, max_=)`
  factory), a turnkey `paginate(db, stmt, params)` runner, and `build_page_meta`
  for bring-your-own-query endpoints.
- **Query-config introspection** (`querybuilder.config`): `build_query_config(model)`
  returns a `QueryConfig` / `FieldConfig` description of a `Queryable` model's
  filterable fields (logical type, valid operators, enum values), derived from the
  same `describe_path` / `allowed_operators_for` rules `build_query` enforces — so a
  filter-builder UI can never drift from what the API actually accepts.
- **Turnkey list runner** (`querybuilder.runner`): `list_and_paginate(...)`
  (`build_query` → caller `scope` → eager `options` → `paginate`) and the `ScopeFn`
  type alias for the caller-owned base scope.

### Changed
- `pydantic>=2` is now an explicit runtime dependency (already required transitively
  by `fastapi`); the pagination and query-config models use it.

## [0.1.0] - 2026-06-02

First public release. A deny-by-default query builder for FastAPI + SQLAlchemy 2.0,
derived from [fastapi-querybuilder](https://github.com/bhadri01/fastapi-querybuilder)
(bhadri01, MIT) and hardened throughout.

### Added
- `Queryable` mixin with deny-by-default `__filterable__` / `__sortable__` /
  `__searchable__` allowlists, and endpoint-level narrowing via `build_query`'s
  `allowed_*` arguments.
- Filter operators: `$eq` `$ne` `$gt` `$gte` `$lt` `$lte` `$in` `$nin`,
  `$contains` `$ncontains` `$startswith` `$endswith`, `$isnull` `$isnotnull`, and
  logical `$and` / `$or`.
- Type-aware operator validation (per-column-type matrix) and enum matching by
  value (Postgres-safe), case-insensitive string comparison by default with a
  `case_sensitive` escape hatch, and date-only range expansion.
- Correlated `EXISTS` for relationship filters and search (`.has()` to-one,
  `.any()` to-many, auto-selected by `uselist`) — no fan-out, no `DISTINCT`,
  to-many supported; path-keyed LEFT JOIN for relationship sorting.
- Search across the declared searchable set (root + relationship paths); sort with
  case-insensitive / enum-aware / datetime-aware ordering.
- `validate_queryable` / `validate_queryables` for startup allowlist validation.
- Filter payload size and `$and`/`$or` depth limits (`max_filter_bytes`,
  `max_filter_depth`).
- Generic, schema-free `400` errors; `py.typed`. Runtime dependencies limited to
  `fastapi` and `sqlalchemy`.

### Notably different from the fork
- Deny-by-default instead of open-by-default.
- Path-keyed relationship resolution (two paths to the same model no longer
  collide); correlated `EXISTS` for to-many instead of fan-out joins.
- Caller-owned base scope (no hardcoded soft-delete); generic non-leaking errors.
- Removed the `$eq: "" → IS NULL` transform, `$isanyof`, and `$isempty`/`$isnotempty`.
