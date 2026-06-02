"""FastAPI-injectable query parameters.

Routers depend on :class:`QueryParams` and pass it through to ``build_query`` in
your data/query layer (keep the builder out of route handlers).
"""

from __future__ import annotations

from typing import Optional

from fastapi import Query


class QueryParams:
    def __init__(
        self,
        filters: Optional[str] = Query(
            None,
            description='JSON filter object, e.g. {"status":{"$eq":"active"},"organization.name":{"$contains":"acme"}}.',
        ),
        sort: Optional[str] = Query(
            None,
            description="Comma-separated sort clauses, e.g. created_at:desc,username:asc.",
        ),
        search: Optional[str] = Query(
            None,
            description="Search term applied across the model's declared searchable fields.",
        ),
        case_sensitive: bool = Query(
            False,
            description="When true, string filters and sorting are case-sensitive (default: case-insensitive).",
        ),
    ):
        self.filters = filters
        self.sort = sort
        self.search = search
        # Guard direct (non-FastAPI) instantiation, where an unset bool default
        # would arrive as a Query() FieldInfo rather than a real bool.
        self.case_sensitive = case_sensitive if isinstance(case_sensitive, bool) else False
