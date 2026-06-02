"""Search: OR across the declared searchable set, relationship EXISTS, per-type rules."""

from sqlalchemy.dialects import sqlite

from querybuilder import build_query
from querybuilder.builder import _search_leaf

from models import User, make_params, to_sql


def _expr_sql(expr) -> str:
    return str(expr.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


def test_search_ors_across_declared_fields():
    sql = to_sql(build_query(User, make_params(search="acme")))
    assert "acme" in sql
    assert "OR" in sql.upper()


def test_search_relationship_paths_use_exists_not_joins():
    sql = to_sql(build_query(User, make_params(search="acme")))
    # organization.name (to-one) and posts.title (to-many) are searchable -> EXISTS,
    # never a fan-out join.
    assert "EXISTS" in sql.upper()
    assert "JOIN" not in sql.upper()


def test_search_to_many_path_uses_exists_any():
    sql = to_sql(build_query(User, make_params(search="hi"))).lower()
    # posts.title is a to-many searchable path -> correlated .any() EXISTS.
    assert "users.id = posts.author_id" in sql


def test_search_uses_ilike_on_strings():
    sql = to_sql(build_query(User, make_params(search="ab"))).upper()
    assert "LIKE" in sql


def test_no_search_term_no_where():
    sql = to_sql(build_query(User, make_params()))
    assert "WHERE" not in sql.upper()


# --- _search_leaf per-type branches -----------------------------------------

def test_search_leaf_integer_matches_digit():
    sql = _expr_sql(_search_leaf(User.age, "42"))
    assert "users.age = 42" in sql


def test_search_leaf_integer_ignores_non_digit():
    assert _search_leaf(User.age, "abc") is None


def test_search_leaf_boolean_true():
    assert _search_leaf(User.is_verified, "true") is not None


def test_search_leaf_boolean_ignores_non_boolean_term():
    assert _search_leaf(User.is_verified, "maybe") is None


def test_search_leaf_enum_matches_by_value_not_name():
    # stage value "accountsetup" differs from member name "ACCOUNT_SETUP"; a
    # value-based search resolves it (a name-based text match would miss it).
    sql = _expr_sql(_search_leaf(User.stage, "accountsetup"))
    assert "users.stage IN ('ACCOUNT_SETUP')" in sql


def test_search_leaf_enum_unknown_term_matches_nothing():
    # No member value contains "zzz" -> empty IN (false predicate), not a crash.
    sql = _expr_sql(_search_leaf(User.status, "zzz"))
    assert "1!=1" in sql.replace(" ", "")
