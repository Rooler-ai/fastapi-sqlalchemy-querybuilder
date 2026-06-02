"""Path-keyed join resolver: alias reuse, distinct aliases per path, to-many guard."""

import pytest
from sqlalchemy import select

from querybuilder.errors import FilterError, QueryConfigurationError
from querybuilder.resolver import resolve_path

from models import User, to_sql


def test_same_path_reuses_one_join():
    joins = {}
    q = select(User)
    _, q = resolve_path(User, ["organization", "name"], q, joins)
    _, q = resolve_path(User, ["organization", "id"], q, joins)
    assert to_sql(q).upper().count("JOIN ORGANIZATIONS") == 1
    assert len(joins) == 1


def test_two_paths_to_same_model_get_two_aliases():
    joins = {}
    q = select(User)
    _, q = resolve_path(User, ["home_address", "city"], q, joins)
    _, q = resolve_path(User, ["work_address", "city"], q, joins)
    assert to_sql(q).upper().count("JOIN ADDRESSES") == 2
    assert len(joins) == 2


def test_to_many_path_is_rejected():
    with pytest.raises(QueryConfigurationError):
        resolve_path(User, ["posts", "title"], select(User), {})


def test_unknown_attribute_raises_filter_error():
    with pytest.raises(FilterError):
        resolve_path(User, ["nonexistent"], select(User), {})


def test_column_in_middle_of_path_raises_filter_error():
    # username is a column, not a relationship — it can't be traversed.
    with pytest.raises(FilterError):
        resolve_path(User, ["username", "nope"], select(User), {})
