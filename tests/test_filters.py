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


# --- relationship joins -----------------------------------------------------

def test_to_one_relationship_filter_joins():
    sql = _sql('{"organization.name": {"$eq": "acme"}}')
    assert sql.upper().count("JOIN ORGANIZATIONS") == 1
    assert "lower(organizations_1.name) = 'acme'" in sql.lower()


def test_two_level_relationship_chain_joins_both():
    sql = _sql('{"organization.region.name": {"$eq": "west"}}')
    assert sql.upper().count("JOIN ORGANIZATIONS") == 1
    assert sql.upper().count("JOIN REGIONS") == 1
    assert "regions_1.name" in sql.lower()


# --- THE headline fix: two paths to the same model get two aliases ----------

def test_same_model_two_paths_get_two_distinct_aliases():
    sql = _sql('{"home_address.city": {"$eq": "A"}, "work_address.city": {"$eq": "B"}}')
    # Two separate joins to addresses, not one collapsed alias.
    assert sql.upper().count("JOIN ADDRESSES") == 2
    assert "addresses_1.city" in sql.lower()
    assert "addresses_2.city" in sql.lower()
    # Both predicates survive, on different aliases.
    assert "'a'" in sql.lower() and "'b'" in sql.lower()


def test_shared_join_cache_across_or_recursion():
    # Same relationship referenced twice inside $or must join only once.
    sql = _sql('{"$or": [{"organization.name": {"$eq": "x"}}, {"organization.name": {"$eq": "y"}}]}')
    assert sql.upper().count("JOIN ORGANIZATIONS") == 1


def test_shared_join_cache_across_filter_and_sort_phases():
    # The join cache is shared across filter + sort (spec §10), so a relationship
    # referenced by both is joined exactly once.
    sql = to_sql(build_query(User, make_params(
        filters='{"organization.name": {"$eq": "acme"}}', sort="organization.name:asc")))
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
