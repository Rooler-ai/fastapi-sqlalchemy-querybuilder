"""Shared SQLAlchemy models and helpers for the test suite.

A deliberately generic domain so the behaviour is obvious to any reader:

- ``User`` is the root model being queried.
- ``User.home_address`` and ``User.work_address`` both point at ``Address`` — the
  two-relationships-to-one-model shape that collapsed into a single alias in the
  fork. This is the headline correctness case.
- ``User.organization`` is a to-one relationship, and ``Organization.region``
  makes ``organization.region.name`` a two-level chain.
- ``User.posts`` is a to-many relationship, used to prove to-many paths are
  rejected in Phase 1.
"""

from __future__ import annotations

import enum
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Mapped, declarative_base, mapped_column, relationship

from querybuilder import Queryable

Base = declarative_base()


class Status(enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class Stage(enum.Enum):
    # Discriminating enum: member NAME ("ACCOUNT_SETUP") differs from its value
    # ("accountsetup") by more than case — exposes name-vs-value storage bugs that
    # a coincidental name==value enum (like Status) would hide.
    ACCOUNT_SETUP = "accountsetup"
    PROFILE_SETUP = "profilesetup"


class Region(Base):
    __tablename__ = "regions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), nullable=True)
    region: Mapped["Region"] = relationship("Region")


class Address(Base):
    __tablename__ = "addresses"
    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(String)


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)


class User(Base, Queryable):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String)
    status: Mapped[Status] = mapped_column(SAEnum(Status, name="status"))
    stage: Mapped[Stage] = mapped_column(SAEnum(Stage, name="stage"), nullable=True)
    age: Mapped[int] = mapped_column(Integer, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    home_address_id: Mapped[int] = mapped_column(ForeignKey("addresses.id"))
    work_address_id: Mapped[int] = mapped_column(ForeignKey("addresses.id"))
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))

    home_address: Mapped["Address"] = relationship("Address", foreign_keys=[home_address_id])
    work_address: Mapped["Address"] = relationship("Address", foreign_keys=[work_address_id])
    organization: Mapped["Organization"] = relationship("Organization", foreign_keys=[organization_id])
    posts: Mapped[list["Post"]] = relationship("Post", back_populates="author")

    __filterable__ = frozenset({
        "username", "status", "stage", "age", "is_verified", "created_at",
        "home_address.city", "work_address.city",
        "organization.name", "organization.region.name",
        "posts.title", "posts.category.name",   # to-many -> EXISTS
    })
    __sortable__ = frozenset({"username", "status", "created_at", "organization.name"})
    __searchable__ = frozenset({"username", "organization.name", "posts.title"})


class Post(Base):
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), nullable=True)
    author: Mapped["User"] = relationship("User", back_populates="posts")
    category: Mapped["Category"] = relationship("Category")


def make_params(filters=None, sort=None, search=None, case_sensitive=False):
    """A duck-typed stand-in for QueryParams (build_query reads attributes)."""
    return SimpleNamespace(
        filters=filters, sort=sort, search=search, case_sensitive=case_sensitive
    )


def to_sql(query) -> str:
    return str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


def to_pg_sql(query) -> str:
    return str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
