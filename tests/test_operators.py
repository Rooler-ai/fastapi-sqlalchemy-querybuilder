"""Unit tests for the operator dispatch table (expression-level)."""

import pytest
from sqlalchemy.dialects import sqlite

from querybuilder.operators import (
    COMPARISON_OPERATORS,
    NULL_OPERATORS,
    get_comparison_operators,
)
from querybuilder.errors import FilterError

from models import User, Stage


def _sql(expr) -> str:
    return str(expr.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


def test_registered_operator_set_is_exactly_the_spec():
    assert set(COMPARISON_OPERATORS) == {
        "$eq", "$ne", "$gt", "$gte", "$lt", "$lte",
        "$in", "$nin",
        "$contains", "$ncontains", "$startswith", "$endswith",
        "$isnull", "$isnotnull",
    }


def test_no_isanyof_or_isempty_aliases():
    # Dropped from the fork.
    assert "$isanyof" not in COMPARISON_OPERATORS
    assert "$isempty" not in COMPARISON_OPERATORS
    assert "$isnotempty" not in COMPARISON_OPERATORS


def test_eq_empty_string_is_equality_not_null():
    sql = _sql(COMPARISON_OPERATORS["$eq"](User.username, ""))
    assert "IS NULL" not in sql.upper()
    assert "= ''" in sql


def test_eq_case_sensitive_variant():
    ops = get_comparison_operators(case_sensitive=True)
    assert "users.username = 'x'" in _sql(ops["$eq"](User.username, "x"))


def test_eq_enum_resolves_member_by_value():
    # name != value: operand is the VALUE; it resolves to the member and compares
    # natively against the stored representation (the member name).
    sql = _sql(COMPARISON_OPERATORS["$eq"](User.stage, "accountsetup"))
    assert "users.stage IN ('ACCOUNT_SETUP')" in sql


def test_eq_enum_also_accepts_member_name():
    sql = _sql(COMPARISON_OPERATORS["$eq"](User.stage, "ACCOUNT_SETUP"))
    assert "users.stage IN ('ACCOUNT_SETUP')" in sql


def test_eq_enum_unknown_value_is_false_predicate():
    # No member matches -> empty IN -> a false predicate, never a crash.
    sql = _sql(COMPARISON_OPERATORS["$eq"](User.stage, "nope"))
    assert "1!=1" in sql.replace(" ", "")


def test_ne_enum_resolves_member():
    sql = _sql(COMPARISON_OPERATORS["$ne"](User.stage, "accountsetup"))
    assert "NOT IN" in sql.upper()
    assert "ACCOUNT_SETUP" in sql


def test_in_enum_resolves_members():
    sql = _sql(COMPARISON_OPERATORS["$in"](User.stage, ["accountsetup", "profilesetup"]))
    assert "users.stage IN ('ACCOUNT_SETUP', 'PROFILE_SETUP')" in sql


def test_in_requires_list():
    with pytest.raises(FilterError):
        COMPARISON_OPERATORS["$in"](User.username, "not-a-list")


def test_nin_compiles_not_in():
    assert "NOT IN" in _sql(COMPARISON_OPERATORS["$nin"](User.username, ["a"])).upper()


def test_null_operators_take_only_column():
    assert "users.age IS NULL" in _sql(COMPARISON_OPERATORS["$isnull"](User.age))
    assert "users.age IS NOT NULL" in _sql(COMPARISON_OPERATORS["$isnotnull"](User.age))
    assert NULL_OPERATORS == {"$isnull", "$isnotnull"}


def test_contains_enum_matches_by_value():
    # "setup" is a substring of both stage VALUES -> both members selected.
    sql = _sql(COMPARISON_OPERATORS["$contains"](User.stage, "setup"))
    assert "ACCOUNT_SETUP" in sql and "PROFILE_SETUP" in sql


def test_gt_on_datetime_with_date_only_string_shifts_day():
    # $gt on a date-only string advances to the next day boundary.
    sql = _sql(COMPARISON_OPERATORS["$gt"](User.created_at, "2024-01-15"))
    assert "2024-01-16" in sql
