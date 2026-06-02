"""Deny-by-default enforcement and endpoint-level narrowing."""

import pytest
from fastapi import HTTPException

from querybuilder import QueryConfigurationError, build_query
from querybuilder.allowlist import effective_allowlist

from models import User, make_params, to_sql


# --- deny by default --------------------------------------------------------

def test_declared_filter_field_is_allowed():
    sql = to_sql(build_query(User, make_params(filters='{"username": {"$eq": "X"}}')))
    assert "users.username" in sql.lower()


def test_undeclared_filter_field_is_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(filters='{"secret": {"$eq": "X"}}'))
    assert exc.value.status_code == 400
    assert "disallowed" in exc.value.detail.lower()


def test_undeclared_sort_field_is_rejected():
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(sort="secret:asc"))
    assert exc.value.status_code == 400


def test_error_message_does_not_leak_schema():
    # No model class names or column lists in client-facing messages (spec §19).
    with pytest.raises(HTTPException) as exc:
        build_query(User, make_params(filters='{"secret": {"$eq": "X"}}'))
    detail = exc.value.detail
    assert "User" not in detail
    assert "username" not in detail


# --- endpoint narrowing -----------------------------------------------------

def test_endpoint_can_narrow_to_subset():
    # Narrowing to just username: that field works...
    sql = to_sql(build_query(
        User, make_params(filters='{"username": {"$eq": "X"}}'),
        allowed_filters={"username"},
    ))
    assert "users.username" in sql.lower()


def test_endpoint_narrowing_excludes_other_declared_fields():
    # ...but status, though filterable on the model, is excluded by the subset.
    with pytest.raises(HTTPException) as exc:
        build_query(
            User, make_params(filters='{"status": {"$eq": "active"}}'),
            allowed_filters={"username"},
        )
    assert exc.value.status_code == 400


def test_endpoint_widening_beyond_model_is_a_config_error():
    with pytest.raises(QueryConfigurationError):
        effective_allowlist(User, "__filterable__", {"username", "not_declared"})


def test_effective_allowlist_returns_declaration_without_override():
    assert effective_allowlist(User, "__filterable__", None) == User.__filterable__
