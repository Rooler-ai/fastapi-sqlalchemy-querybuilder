"""Search: OR across the declared searchable set, plus per-type expression rules."""

from sqlalchemy.dialects import sqlite

from querybuilder import build_query
from querybuilder.builder import _search_expr

from models import User, make_params, to_sql


def _expr_sql(expr) -> str:
    return str(expr.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


def test_search_ors_across_declared_fields():
    sql = to_sql(build_query(User, make_params(search="acme")))
    assert "acme" in sql
    assert "OR" in sql.upper()
    # organization.name is searchable -> exactly one join to organizations, no fan-out dups.
    assert sql.upper().count("JOIN ORGANIZATIONS") == 1


def test_search_uses_ilike_on_strings():
    sql = to_sql(build_query(User, make_params(search="ab"))).upper()
    assert "LIKE" in sql


def test_no_search_term_no_where():
    sql = to_sql(build_query(User, make_params()))
    assert "WHERE" not in sql.upper()


# --- _search_expr per-type branches ----------------------------------------

def test_search_expr_integer_matches_digit():
    sql = _expr_sql(_search_expr(User.age, "42"))
    assert "users.age = 42" in sql


def test_search_expr_integer_ignores_non_digit():
    assert _search_expr(User.age, "abc") is None


def test_search_expr_boolean_true():
    assert _search_expr(User.is_verified, "true") is not None


def test_search_expr_boolean_ignores_non_boolean_term():
    assert _search_expr(User.is_verified, "maybe") is None


def test_search_expr_enum_casts_text():
    expr = _search_expr(User.status, "activ")
    assert expr is not None
