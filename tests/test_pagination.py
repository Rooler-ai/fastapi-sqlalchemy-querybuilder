"""Pagination metadata math — ``build_page_meta`` (pure, no DB)."""

from querybuilder import build_page_meta


def test_first_page_has_next_not_prev():
    m = build_page_meta(total=100, page=1, limit=25)
    assert m.total == 100
    assert m.total_pages == 4
    assert m.has_next is True
    assert m.has_prev is False


def test_middle_page_has_both_neighbors():
    m = build_page_meta(total=100, page=2, limit=25)
    assert m.has_next is True
    assert m.has_prev is True


def test_last_page_has_prev_not_next():
    m = build_page_meta(total=100, page=4, limit=25)
    assert m.has_next is False
    assert m.has_prev is True


def test_partial_last_page_rounds_up():
    m = build_page_meta(total=101, page=1, limit=25)
    assert m.total_pages == 5


def test_empty_result_has_zero_pages_and_no_neighbors():
    m = build_page_meta(total=0, page=1, limit=25)
    assert m.total_pages == 0
    assert m.has_next is False
    assert m.has_prev is False


def test_limit_is_clamped_to_at_least_one():
    # limit=0 would divide-by-zero without the max(1, limit) clamp.
    m = build_page_meta(total=10, page=1, limit=0)
    assert m.limit == 1
    assert m.total_pages == 10
