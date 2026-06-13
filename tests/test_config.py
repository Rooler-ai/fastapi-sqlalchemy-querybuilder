"""build_query_config introspection over a model's Queryable allowlists."""

from querybuilder import build_query_config

from models import User


def test_filterable_keys_match_declaration():
    cfg = build_query_config(User)
    assert set(cfg.filterable) == set(User.__filterable__)


def test_sortable_and_searchable_are_sorted_declared_sets():
    cfg = build_query_config(User)
    assert cfg.sortable == sorted(User.__sortable__)
    assert cfg.searchable == sorted(User.__searchable__)


def test_enum_field_reports_values_by_value_not_name():
    cfg = build_query_config(User)
    stage = cfg.filterable["stage"]
    assert stage.type == "enum"
    # Stage.ACCOUNT_SETUP.value == "accountsetup" (name != value) — surfaced by VALUE.
    assert stage.values == ["accountsetup", "profilesetup"]
    assert "$contains" in stage.operators  # enums get substring ops
    assert "$gt" not in stage.operators     # but not ordering


def test_integer_field_gets_ordering_not_substring():
    cfg = build_query_config(User)
    age = cfg.filterable["age"]
    assert age.type == "integer"
    assert age.values is None
    assert "$gt" in age.operators
    assert "$contains" not in age.operators


def test_boolean_field_equality_and_null_only():
    cfg = build_query_config(User)
    v = cfg.filterable["is_verified"]
    assert v.type == "boolean"
    assert set(v.operators) == {"$eq", "$ne", "$isnull", "$isnotnull"}


def test_datetime_field_gets_ordering():
    cfg = build_query_config(User)
    c = cfg.filterable["created_at"]
    assert c.type == "datetime"
    assert "$gte" in c.operators
    assert "$contains" not in c.operators


def test_string_field_and_relationship_path_resolve_to_leaf_type():
    cfg = build_query_config(User)
    assert cfg.filterable["username"].type == "string"
    assert "$contains" in cfg.filterable["username"].operators
    # A dotted relationship path resolves to its leaf column's type.
    assert cfg.filterable["organization.name"].type == "string"


def test_operators_follow_canonical_order_not_alphabetical():
    cfg = build_query_config(User)
    ops = cfg.filterable["username"].operators
    assert ops.index("$eq") < ops.index("$ne") < ops.index("$contains")
