"""Sorting: allowlist, case-insensitivity, enum/datetime handling, nested paths."""

import pytest
from fastapi import HTTPException

from querybuilder import build_query
from querybuilder.builder import _parse_sort_clauses

from models import User, make_params, to_sql, to_pg_sql


def _sql(sort, **kw):
    return to_sql(build_query(User, make_params(sort=sort, **kw)))


def test_string_sort_is_case_insensitive_by_default():
    assert "order by lower(users.username) asc" in _sql("username:asc").lower()


def test_sort_defaults_to_asc():
    assert "asc" in _sql("username").lower()


def test_datetime_sorts_directly_without_lower_or_cast():
    sql = _sql("created_at:desc")
    assert "ORDER BY users.created_at DESC" in sql
    assert "lower(users.created_at)" not in sql.lower()
    assert "CAST(users.created_at" not in sql


def test_enum_sort_casts_to_text_then_lowers_on_postgres():
    sql = to_pg_sql(build_query(User, make_params(sort="status:asc")))
    assert "lower(CAST(users.status AS VARCHAR)) ASC" in sql


def test_case_sensitive_sort_opt_out():
    sql = _sql("username:asc", case_sensitive=True)
    assert "ORDER BY users.username ASC" in sql
    assert "lower(users.username)" not in sql.lower()


def test_multi_sort_with_nested_path_and_double_underscore():
    sql = _sql("username:asc,organization__name:desc")
    assert "ORDER BY" in sql.upper()
    assert "lower(users.username) asc" in sql.lower()
    assert "lower(organizations_1.name) desc" in sql.lower()


def test_unlisted_sort_field_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(sort="age:asc"))  # age is filterable, not sortable
    assert exc.value.status_code == 400


def test_invalid_direction_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(sort="username:up"))
    assert exc.value.status_code == 400


def test_parse_sort_clauses_formats():
    assert _parse_sort_clauses("a:asc, b.c:desc, d__e__f:asc") == [
        (["a"], "asc"),
        (["b", "c"], "desc"),
        (["d", "e", "f"], "asc"),
    ]
