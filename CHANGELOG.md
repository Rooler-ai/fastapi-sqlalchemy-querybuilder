# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project aims to follow
[Semantic Versioning](https://semver.org/).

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
