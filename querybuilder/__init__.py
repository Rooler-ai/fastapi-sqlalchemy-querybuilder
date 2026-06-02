"""querybuilder — deny-by-default declarative filtering, sorting, and
searching for FastAPI + SQLAlchemy 2.0 (async-safe).

Derivative work adapting the engine concepts and JSON wire format of
fastapi-querybuilder (bhadri01, MIT). See NOTICE.
"""

from __future__ import annotations

from .allowlist import validate_queryable, validate_queryables
from .builder import build_query
from .errors import (
    FilterError,
    QueryBuilderError,
    QueryConfigurationError,
    SearchError,
    SortError,
)
from .mixin import Queryable
from .params import QueryParams

__all__ = [
    "build_query",
    "Queryable",
    "QueryParams",
    "validate_queryable",
    "validate_queryables",
    "QueryBuilderError",
    "FilterError",
    "SortError",
    "SearchError",
    "QueryConfigurationError",
]

__version__ = "0.0.1"
