"""querybuilder — deny-by-default declarative filtering, sorting, and
searching for FastAPI + SQLAlchemy 2.0 (async-safe).

Derivative work adapting the engine concepts and JSON wire format of
fastapi-querybuilder (bhadri01, MIT). See NOTICE.
"""

from __future__ import annotations

from .allowlist import validate_queryable, validate_queryables
from .builder import build_query
from .config import FieldConfig, QueryConfig, build_query_config
from .errors import (
    FilterError,
    QueryBuilderError,
    QueryConfigurationError,
    SearchError,
    SortError,
)
from .mixin import Queryable
from .pagination import (
    Page,
    PageMeta,
    PageParams,
    build_page_meta,
    page_params,
    paginate,
)
from .params import QueryParams
from .runner import ScopeFn, list_and_paginate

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
    # pagination
    "Page",
    "PageMeta",
    "PageParams",
    "page_params",
    "paginate",
    "build_page_meta",
    # query-config introspection
    "QueryConfig",
    "FieldConfig",
    "build_query_config",
    # turnkey runner
    "list_and_paginate",
    "ScopeFn",
]

__version__ = "0.3.0"
