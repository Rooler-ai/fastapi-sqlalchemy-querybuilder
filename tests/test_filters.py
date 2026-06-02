"""Filter parsing, operators through the pipeline, and the join-correctness fixes."""

import pytest
from fastapi import HTTPException

from querybuilder import build_query

from models import User, make_params, to_sql


def _sql(filters, **kw):
    return to_sql(build_query(User, make_params(filters=filters, **kw)))


# --- basic operators --------------------------------------------------------

def test_eq_string_is_case_insensitive_by_default():
    assert "lower(users.username) = 'x'" in _sql('{"username": {"$eq": "X"}}').lower()


def test_eq_case_sensitive_opt_out():
    sql = _sql('{"username": {"$eq": "X"}}', case_sensitive=True)
    assert "users.username = 'X'" in sql
    assert "lower(users.username)" not in sql.lower()


def test_gt_integer():
    assert "users.age > 18" in _sql('{"age": {"$gt": 18}}')


def test_in_list_case_insensitive():
    sql = _sql('{"username": {"$in": ["A", "B"]}}').lower()
    assert "lower(users.username) in ('a', 'b')" in sql


def test_nin_list():
    assert "not in" in _sql('{"username": {"$nin": ["A"]}}').lower()


def test_contains():
    sql = _sql('{"username": {"$contains": "ab"}}')
    assert "ab" in sql and "LIKE" in sql.upper()


def test_isnull_and_isnotnull():
    assert "users.age IS NULL" in _sql('{"age": {"$isnull": true}}')
    assert "users.age IS NOT NULL" in _sql('{"age": {"$isnotnull": true}}')


# --- the removed footgun: $eq "" is NOT IS NULL -----------------------------

def test_eq_empty_string_is_not_null():
    sql = _sql('{"username": {"$eq": ""}}')
    assert "IS NULL" not in sql.upper()
    assert "= ''" in sql


# --- logical operators ------------------------------------------------------

def test_and_operator():
    sql = _sql('{"$and": [{"age": {"$gte": 18}}, {"username": {"$eq": "X"}}]}')
    assert "users.age >= 18" in sql
    assert "lower(users.username) = 'x'" in sql.lower()
    assert "AND" in sql.upper()


def test_or_operator():
    sql = _sql('{"$or": [{"username": {"$eq": "A"}}, {"username": {"$eq": "B"}}]}')
    assert "OR" in sql.upper()
    assert "'a'" in sql.lower() and "'b'" in sql.lower()


def test_top_level_multiple_fields_are_anded():
    sql = _sql('{"age": {"$gte": 18}, "is_verified": {"$eq": true}}')
    assert "AND" in sql.upper()


# --- enums ------------------------------------------------------------------

def test_enum_eq_resolves_to_member():
    # Operand is the enum VALUE; resolves to the member, compares against the
    # stored representation (the member name) — works regardless of name vs value.
    sql = _sql('{"status": {"$eq": "active"}}')
    assert "users.status IN ('ACTIVE')" in sql


# --- date range expansion ---------------------------------------------------

def test_date_only_eq_expands_to_day_range():
    sql = _sql('{"created_at": {"$eq": "2024-01-15"}}')
    assert "2024-01-15" in sql
    assert "2024-01-16" in sql
    assert ">=" in sql and "<" in sql


# --- relationship filters compile to correlated EXISTS (no joins, no fan-out) -

def test_to_one_relationship_filter_uses_exists():
    sql = _sql('{"organization.name": {"$eq": "acme"}}')
    assert "EXISTS" in sql.upper()
    assert "JOIN" not in sql.upper()
    assert "users.organization_id" in sql.lower()
    assert "lower(organizations.name) = 'acme'" in sql.lower()


def test_two_level_relationship_chain_nests_exists():
    sql = _sql('{"organization.region.name": {"$eq": "west"}}')
    assert sql.upper().count("EXISTS") == 2
    assert "organizations" in sql.lower() and "regions" in sql.lower()
    assert "west" in sql.lower()


def test_to_many_filter_uses_exists_any():
    sql = _sql('{"posts.title": {"$contains": "hi"}}')
    assert "EXISTS" in sql.upper()
    assert "JOIN" not in sql.upper()
    # Correlated on the to-many FK — no fan-out join.
    assert "users.id = posts.author_id" in sql.lower()


def test_to_many_chain_nests_exists():
    sql = _sql('{"posts.category.name": {"$eq": "tech"}}')
    assert sql.upper().count("EXISTS") == 2
    assert "posts" in sql.lower() and "categories" in sql.lower()


# --- THE Phase 1 headline, now via independent EXISTS -----------------------

def test_same_model_two_paths_are_independent_exists():
    sql = _sql('{"home_address.city": {"$eq": "A"}, "work_address.city": {"$eq": "B"}}')
    # Two independent correlated EXISTS — there is no shared alias to collide
    # (the fork's bug); each correlates to its own FK.
    assert sql.upper().count("EXISTS") == 2
    assert "users.home_address_id" in sql.lower()
    assert "users.work_address_id" in sql.lower()
    assert "'a'" in sql.lower() and "'b'" in sql.lower()


def test_or_of_two_relationship_conditions():
    sql = _sql('{"$or": [{"organization.name": {"$eq": "x"}}, {"posts.title": {"$eq": "y"}}]}')
    assert "OR" in sql.upper()
    assert sql.upper().count("EXISTS") == 2


def test_filter_exists_and_sort_join_coexist():
    # Filters use EXISTS; sort still uses a path-keyed JOIN — independent now.
    sql = to_sql(build_query(User, make_params(
        filters='{"organization.name": {"$eq": "acme"}}', sort="organization.name:asc")))
    assert "EXISTS" in sql.upper()
    assert sql.upper().count("JOIN ORGANIZATIONS") == 1


# --- error handling ---------------------------------------------------------

def test_invalid_operator_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(filters='{"username": {"$bogus": 1}}'))
    assert exc.value.status_code == 400


def test_invalid_json_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(filters="{not json}"))
    assert exc.value.status_code == 400


def test_non_object_filter_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(filters='[1, 2, 3]'))
    assert exc.value.status_code == 400
