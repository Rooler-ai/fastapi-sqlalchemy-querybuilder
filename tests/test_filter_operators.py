"""Per-field operator allowlist (``__filter_operators__``).

Closes the enumeration-oracle gap: a String field can be exposed for exact-match
filtering without also exposing the substring family (``$startswith`` et al.),
which leaks stored values via result counts.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, declarative_base, mapped_column

from querybuilder import (
    FilterError,
    QueryConfigurationError,
    build_query,
    build_query_config,
    validate_queryable,
    Queryable,
)
from querybuilder.validation import operators_for_field, validate_field_operator

from models import make_params

Base = declarative_base()


class Account(Base, Queryable):
    __tablename__ = "accounts"
    __filterable__ = frozenset({"email", "age"})
    __sortable__ = frozenset()
    __searchable__ = frozenset()
    # email: exact-match / set only — no substring enumeration oracle.
    __filter_operators__ = {"email": frozenset({"$eq", "$in"})}

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String)
    age: Mapped[int] = mapped_column(Integer, nullable=True)


def _filter(filters):
    return build_query(Account, make_params(filters=filters))


# --- enforcement ------------------------------------------------------------

@pytest.mark.parametrize("filters", [
    '{"email": {"$startswith": "a"}}',   # the oracle — now rejected
    '{"email": {"$contains": "a"}}',
    '{"email": {"$endswith": "a"}}',
    '{"email": {"$ncontains": "a"}}',
    '{"email": {"$isnull": true}}',      # not listed -> rejected (set is complete)
])
def test_restricted_operators_rejected(filters):
    with pytest.raises(HTTPException) as exc:
        _filter(filters)
    assert exc.value.status_code == 400


@pytest.mark.parametrize("filters", [
    '{"email": {"$eq": "a@b.com"}}',
    '{"email": {"$in": ["a@b.com", "c@d.com"]}}',
])
def test_listed_operators_accepted(filters):
    assert _filter(filters) is not None


def test_unrestricted_field_keeps_full_type_set():
    # age has no entry -> all numeric operators still work.
    assert _filter('{"age": {"$gt": 5}}') is not None
    assert _filter('{"age": {"$eq": 5}}') is not None


def test_restriction_message_is_generic():
    # The 400 must not reveal whether it was a type or a restriction mismatch.
    with pytest.raises(FilterError) as exc:
        validate_field_operator(Account.email, "$startswith", "email",
                                Account.__filter_operators__)
    assert "email" not in str(exc.value)
    assert "type" not in str(exc.value).lower()


# --- query-config reflects the restriction ----------------------------------

def test_query_config_shows_restricted_operators():
    cfg = build_query_config(Account)
    assert set(cfg.filterable["email"].operators) == {"$eq", "$in"}
    # the unrestricted field still advertises its full numeric set
    assert "$gt" in cfg.filterable["age"].operators


# --- unit -------------------------------------------------------------------

def test_operators_for_field_intersects():
    fo = {"email": frozenset({"$eq", "$in"})}
    assert operators_for_field(Account.email, "email", fo) == frozenset({"$eq", "$in"})
    # no map / no entry -> unchanged type set
    assert operators_for_field(Account.email, "email", None) == operators_for_field(Account.email)
    # a restriction never widens past the type's set
    fo_wide = {"age": frozenset({"$contains"})}  # $contains invalid for int
    assert operators_for_field(Account.age, "age", fo_wide) == frozenset()


# --- startup validation -----------------------------------------------------

def test_startup_rejects_restriction_on_unfilterable_field():
    class Bad(Base, Queryable):
        __tablename__ = "bad1"
        __filterable__ = frozenset({"name"})
        __filter_operators__ = {"other": frozenset({"$eq"})}
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String)

    with pytest.raises(QueryConfigurationError):
        validate_queryable(Bad)


def test_startup_rejects_operator_invalid_for_type():
    class Bad2(Base, Queryable):
        __tablename__ = "bad2"
        __filterable__ = frozenset({"age"})
        __filter_operators__ = {"age": frozenset({"$contains"})}  # invalid for int
        id: Mapped[int] = mapped_column(primary_key=True)
        age: Mapped[int] = mapped_column(Integer)

    with pytest.raises(QueryConfigurationError):
        validate_queryable(Bad2)
