"""Relationship-existence filters: ``$isnull`` / ``$isnotnull`` on a path that
terminates on a relationship compile to NOT EXISTS / EXISTS — "has no related
row" / "has one"."""

import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import ForeignKey, Integer, String, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import (
    Mapped,
    declarative_base,
    mapped_column,
    relationship,
)

from querybuilder import Queryable, build_query, build_query_config, validate_queryable
from models import make_params

Base = declarative_base()


class Org(Base):
    __tablename__ = "re_orgs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)


class Tag(Base):
    __tablename__ = "re_tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String)
    driver_id: Mapped[int] = mapped_column(ForeignKey("re_drivers.id"))


class Driver(Base, Queryable):
    __tablename__ = "re_drivers"
    __filterable__ = frozenset({"name", "org", "tags"})
    __sortable__ = frozenset()
    __searchable__ = frozenset()
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    org_id: Mapped[int] = mapped_column(ForeignKey("re_orgs.id"), nullable=True)
    org: Mapped["Org"] = relationship("Org")            # to-one
    tags: Mapped[list["Tag"]] = relationship("Tag")     # to-many


def _filter(filters):
    return build_query(Driver, make_params(filters=filters))


def _sql(filters):
    return str(_filter(filters).compile(compile_kwargs={"literal_binds": True}))


# --- startup validation accepts relationship-terminal filterable paths -------

def test_startup_accepts_relationship_filterable():
    validate_queryable(Driver)  # no raise


# --- compiles to (NOT) EXISTS -----------------------------------------------

def test_to_one_isnull_is_not_exists():
    sql = _sql('{"org": {"$isnull": true}}').upper()
    assert "NOT (EXISTS" in sql or "NOT EXISTS" in sql


def test_to_one_isnotnull_is_exists():
    sql = _sql('{"org": {"$isnotnull": true}}').upper()
    assert "EXISTS" in sql and "NOT (EXISTS" not in sql


def test_to_many_isnull_is_not_exists():
    sql = _sql('{"tags": {"$isnull": true}}').upper()
    assert "EXISTS" in sql


# --- non-null operators on a relationship path are still rejected ------------

@pytest.mark.parametrize("filters", [
    '{"org": {"$eq": 1}}',
    '{"org": {"$contains": "x"}}',
    '{"tags": {"$eq": 1}}',
])
def test_value_operators_on_relationship_rejected(filters):
    with pytest.raises(HTTPException) as exc:
        _filter(filters)
    assert exc.value.status_code == 400


# --- query-config surfaces relationship fields ------------------------------

def test_query_config_marks_relationship_fields():
    cfg = build_query_config(Driver)
    assert cfg.filterable["org"].type == "relationship"
    assert set(cfg.filterable["org"].operators) == {"$isnull", "$isnotnull"}
    assert cfg.filterable["tags"].type == "relationship"
    assert cfg.filterable["name"].type == "string"


# --- executes correctly against a real session ------------------------------

def test_executes_has_no_related_row():
    async def run():
        eng = create_async_engine("sqlite+aiosqlite://")
        async with eng.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        async with AsyncSession(eng) as s:
            o = Org(id=1, name="Acme")
            s.add_all([
                Driver(id=1, name="with-org", org=o),
                Driver(id=2, name="no-org", org=None),
            ])
            await s.commit()
            no_org = (await s.execute(_filter('{"org": {"$isnull": true}}'))).scalars().all()
            has_org = (await s.execute(_filter('{"org": {"$isnotnull": true}}'))).scalars().all()
            return [d.id for d in no_org], [d.id for d in has_org]

    no_org, has_org = asyncio.run(run())
    assert no_org == [2]
    assert has_org == [1]
