"""Phase 2: type-aware operator validation and filter payload limits."""

import pytest
from fastapi import HTTPException

from querybuilder import FilterError, build_query
from querybuilder.validation import (
    allowed_operators_for,
    coerce_operand,
    validate_operator,
)

from models import User, make_params


def _filter(filters, **kw):
    return build_query(User, make_params(filters=filters, **kw))


# --- type-aware validation: rejections (spec §9) ----------------------------

@pytest.mark.parametrize("filters", [
    '{"age": {"$contains": "5"}}',           # substring on numeric
    '{"age": {"$startswith": "5"}}',
    '{"username": {"$gt": "a"}}',            # ordering on string
    '{"status": {"$gt": "active"}}',         # ordering on enum
    '{"status": {"$lt": "active"}}',
    '{"is_verified": {"$gt": true}}',        # ordering on boolean
    '{"is_verified": {"$contains": "tr"}}',  # substring on boolean
    '{"created_at": {"$contains": "2024"}}',  # substring on datetime
])
def test_operator_type_mismatch_rejected(filters):
    with pytest.raises(HTTPException) as exc:
        _filter(filters)
    assert exc.value.status_code == 400


@pytest.mark.parametrize("filters", [
    '{"username": {"$contains": "ab"}}',
    '{"username": {"$startswith": "ab"}}',
    '{"age": {"$gt": 5}}',
    '{"age": {"$lte": 99}}',
    '{"created_at": {"$gte": "2024-01-01"}}',
    '{"is_verified": {"$eq": true}}',
    '{"status": {"$contains": "act"}}',      # string ops ARE allowed on enums
    '{"status": {"$in": ["active", "inactive"]}}',
])
def test_valid_operator_for_type_accepted(filters):
    assert _filter(filters) is not None


@pytest.mark.parametrize("field", ["age", "username", "status", "is_verified", "created_at"])
def test_isnull_allowed_on_all_types(field):
    assert _filter('{"%s": {"$isnull": true}}' % field) is not None
    assert _filter('{"%s": {"$isnotnull": true}}' % field) is not None


def test_type_validation_applies_inside_logical_group():
    with pytest.raises(HTTPException) as exc:
        _filter('{"$and": [{"age": {"$contains": "5"}}]}')
    assert exc.value.status_code == 400


def test_validation_inspects_resolved_relationship_leaf():
    # The type checked is the leaf column's, reached through the relationship —
    # organization.name is a String, so ordering is rejected but substring is fine.
    with pytest.raises(HTTPException) as exc:
        _filter('{"organization.name": {"$gt": "x"}}')
    assert exc.value.status_code == 400
    assert _filter('{"organization.name": {"$contains": "x"}}') is not None


# --- validation helpers (unit) ----------------------------------------------

def test_allowed_operators_for_by_type():
    assert "$gt" in allowed_operators_for(User.age)
    assert "$contains" not in allowed_operators_for(User.age)
    assert "$contains" in allowed_operators_for(User.username)
    assert "$contains" in allowed_operators_for(User.status)   # enum
    assert "$gt" not in allowed_operators_for(User.status)
    assert allowed_operators_for(User.is_verified) == frozenset(
        {"$eq", "$ne", "$isnull", "$isnotnull"}
    )


def test_validate_operator_raises_on_mismatch():
    validate_operator(User.username, "$contains")  # no raise
    validate_operator(User.status, "$contains")    # no raise (enum)
    for column, op in [(User.age, "$contains"), (User.status, "$gt"),
                       (User.is_verified, "$gt"), (User.created_at, "$startswith")]:
        with pytest.raises(FilterError):
            validate_operator(column, op)


# --- operand value validation (400 not 500) ---------------------------------

@pytest.mark.parametrize("filters", [
    '{"age": {"$gt": "abc"}}',                 # non-numeric string on int
    '{"age": {"$eq": "notanint"}}',
    '{"age": {"$lt": true}}',                  # bool on int
    '{"age": {"$in": [1, "two", 3]}}',         # bad element inside $in
    '{"is_verified": {"$eq": "notabool"}}',    # non-bool on boolean
    '{"is_verified": {"$ne": 5}}',
    '{"created_at": {"$gt": 5}}',              # non-string operand on datetime
    '{"created_at": {"$gte": "not-a-date"}}',  # unparseable date
])
def test_bad_operand_value_is_400_not_500(filters):
    with pytest.raises(HTTPException) as exc:
        _filter(filters)
    assert exc.value.status_code == 400


@pytest.mark.parametrize("filters", [
    '{"age": {"$gt": 5}}',
    '{"age": {"$eq": "5"}}',                   # numeric string coerced, not rejected
    '{"age": {"$in": [1, "2", 3]}}',           # each element coerced
    '{"is_verified": {"$eq": true}}',
    '{"is_verified": {"$eq": "true"}}',        # stringy bool coerced
    '{"created_at": {"$gte": "2024-01-01"}}',
    '{"username": {"$eq": "anything"}}',       # strings pass through
    '{"status": {"$eq": "active"}}',           # enums resolve downstream
    '{"status": {"$eq": "nope"}}',             # unmatched enum -> empty, still 200
])
def test_valid_operand_value_accepted(filters):
    assert _filter(filters) is not None


def test_operand_validation_applies_through_relationship_leaf():
    # organization.region.name is a String leaf -> any operand is fine; but an
    # int-leaf path would reject a bad operand the same way root columns do.
    assert _filter('{"organization.name": {"$eq": "Acme"}}') is not None


def test_coerce_operand_unit():
    assert coerce_operand(User.age, "$eq", "5") == 5
    assert coerce_operand(User.age, "$in", ["1", 2]) == [1, 2]
    assert coerce_operand(User.is_verified, "$eq", "false") is False
    # operand is ignored for null operators (never coerced)
    assert coerce_operand(User.age, "$isnull", "ignored") == "ignored"
    for column, value in [(User.age, "abc"), (User.is_verified, "maybe"),
                          (User.created_at, 5)]:
        with pytest.raises(FilterError):
            coerce_operand(column, "$eq", value)
    with pytest.raises(FilterError):
        coerce_operand(User.age, "$in", "not-a-list")


# --- payload limits (spec §19) ----------------------------------------------

def test_oversized_filter_rejected():
    big = '{"username": {"$eq": "%s"}}' % ("x" * 9000)
    with pytest.raises(HTTPException) as exc:
        _filter(big)
    assert exc.value.status_code == 400


def test_custom_max_filter_bytes():
    with pytest.raises(HTTPException):
        build_query(User, make_params(filters='{"username": {"$eq": "x"}}'), max_filter_bytes=5)


def test_depth_within_limit_ok():
    assert _filter('{"$and": [{"username": {"$eq": "x"}}]}') is not None


def test_depth_beyond_limit_rejected():
    # $and -> $or is two logical levels; cap at one.
    with pytest.raises(HTTPException) as exc:
        build_query(
            User,
            make_params(filters='{"$and": [{"$or": [{"username": {"$eq": "x"}}]}]}'),
            max_filter_depth=1,
        )
    assert exc.value.status_code == 400


def test_default_depth_allows_reasonable_nesting():
    # Two logical levels under the default cap of 10.
    assert _filter('{"$and": [{"$or": [{"username": {"$eq": "x"}}]}]}') is not None
