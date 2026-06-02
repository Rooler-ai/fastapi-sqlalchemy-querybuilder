"""Exception types for querybuilder.

Client-input failures subclass :class:`fastapi.HTTPException` so FastAPI renders
them as HTTP 400 with a generic, schema-free message — never a model class name
or a column list (see spec §19). Programmer mistakes (e.g. an endpoint widening
past the model allowlist, or a malformed allowlist entry) raise
:class:`QueryConfigurationError`, which is *not* an HTTPException because it is a
bug to fix at deploy time, not a client error to report.
"""

from __future__ import annotations

from fastapi import HTTPException


class QueryBuilderError(HTTPException):
    """Base for client-facing query errors. Always HTTP 400, always generic."""

    def __init__(self, detail: str = "Invalid query.") -> None:
        super().__init__(status_code=400, detail=detail)


class FilterError(QueryBuilderError):
    def __init__(self, detail: str = "Invalid filter.") -> None:
        super().__init__(detail=detail)


class SortError(QueryBuilderError):
    def __init__(self, detail: str = "Invalid sort.") -> None:
        super().__init__(detail=detail)


class SearchError(QueryBuilderError):
    def __init__(self, detail: str = "Invalid search.") -> None:
        super().__init__(detail=detail)


class QueryConfigurationError(Exception):
    """Raised for developer misconfiguration (not a client error).

    Surfaces as an unhandled 500 in production, which is correct: it means the
    code declared an allowlist or path that the library cannot honor.
    """
