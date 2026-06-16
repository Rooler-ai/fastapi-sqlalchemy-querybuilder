"""Phase 4: startup validation of Queryable allowlists (spec §8)."""

import pytest
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, declarative_base, mapped_column, relationship

from querybuilder import (
    Queryable,
    QueryConfigurationError,
    validate_queryable,
    validate_queryables,
)

Base = declarative_base()


class Tag(Base):
    __tablename__ = "v_tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String)
    item_id: Mapped[int] = mapped_column(ForeignKey("v_items.id"))


class Item(Base, Queryable):
    __tablename__ = "v_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    tags: Mapped[list["Tag"]] = relationship("Tag")  # one-to-many (to-many)

    __filterable__ = frozenset({"name", "tags.label"})  # to-many filter is OK
    __searchable__ = frozenset({"name", "tags.label"})  # to-many search is OK
    __sortable__ = frozenset({"name"})


def test_valid_model_passes():
    validate_queryable(Item)   # no raise
    validate_queryables(Item)  # no raise


def test_typo_path_raises(monkeypatch):
    monkeypatch.setattr(Item, "__filterable__", frozenset({"nmae"}))
    with pytest.raises(QueryConfigurationError):
        validate_queryable(Item)


def test_path_through_non_relationship_raises(monkeypatch):
    # "name" is a column and cannot be traversed further.
    monkeypatch.setattr(Item, "__filterable__", frozenset({"name.length"}))
    with pytest.raises(QueryConfigurationError):
        validate_queryable(Item)


def test_bare_relationship_path_allowed_in_filterable(monkeypatch):
    # A relationship-terminal path is valid in __filterable__: it compiles to
    # $isnull/$isnotnull -> NOT EXISTS / EXISTS ("has no related row").
    monkeypatch.setattr(Item, "__filterable__", frozenset({"tags"}))
    validate_queryable(Item)  # no raise


def test_bare_relationship_path_rejected_in_searchable(monkeypatch):
    # Search and sort still require a column leaf — a bare relationship is invalid.
    monkeypatch.setattr(Item, "__searchable__", frozenset({"tags"}))
    with pytest.raises(QueryConfigurationError):
        validate_queryable(Item)


def test_to_many_in_sortable_raises(monkeypatch):
    monkeypatch.setattr(Item, "__sortable__", frozenset({"tags.label"}))
    with pytest.raises(QueryConfigurationError):
        validate_queryable(Item)


def test_to_many_in_filterable_and_searchable_is_allowed(monkeypatch):
    monkeypatch.setattr(Item, "__filterable__", frozenset({"tags.label"}))
    monkeypatch.setattr(Item, "__searchable__", frozenset({"tags.label"}))
    validate_queryable(Item)   # no raise — to-many compiles to EXISTS
