"""QueryParams public surface and the case_sensitive guard."""

from querybuilder import QueryParams


def test_explicit_values_are_stored():
    p = QueryParams(filters='{"a": {"$eq": 1}}', sort="a:asc", search="x", case_sensitive=True)
    assert p.filters == '{"a": {"$eq": 1}}'
    assert p.sort == "a:asc"
    assert p.search == "x"
    assert p.case_sensitive is True


def test_case_sensitive_guard_defaults_to_false_on_direct_construction():
    # Direct (non-FastAPI) construction leaves the bool default as a Query()
    # FieldInfo; the guard coerces anything non-bool to False.
    assert QueryParams().case_sensitive is False
