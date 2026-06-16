"""Time columns support ordering/range and equality (not just equality)."""

import asyncio
from datetime import time

import pytest
from fastapi import HTTPException
from sqlalchemy import Integer, String, Time
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Mapped, declarative_base, mapped_column

from querybuilder import build_query, build_query_config, Queryable
from querybuilder.validation import allowed_operators_for, coerce_operand
from models import make_params

Base = declarative_base()


class Hearing(Base, Queryable):
    __tablename__ = "hearings"
    __filterable__ = frozenset({"court_time"})
    __sortable__ = frozenset({"court_time"})
    __searchable__ = frozenset()
    id: Mapped[int] = mapped_column(primary_key=True)
    court_time = mapped_column(Time, nullable=True)


def _filter(filters):
    return build_query(Hearing, make_params(filters=filters))


def test_time_allows_ordering():
    ops = allowed_operators_for(Hearing.court_time)
    assert {"$gt", "$gte", "$lt", "$lte", "$eq", "$ne"} <= ops
    assert "$contains" not in ops  # no substring on a time


def test_query_config_labels_time():
    cfg = build_query_config(Hearing)
    fc = cfg.filterable["court_time"]
    assert fc.type == "time"
    assert "$gt" in fc.operators


def test_coerce_time_operand():
    assert coerce_operand(Hearing.court_time, "$gt", "14:30") == time(14, 30)
    assert coerce_operand(Hearing.court_time, "$eq", "09:05:30") == time(9, 5, 30)
    with pytest.raises(Exception):
        coerce_operand(Hearing.court_time, "$gt", "not-a-time")


def test_bad_time_operand_is_400():
    with pytest.raises(HTTPException) as exc:
        _filter('{"court_time": {"$gt": "not-a-time"}}')
    assert exc.value.status_code == 400


def test_time_ordering_executes():
    async def run():
        eng = create_async_engine("sqlite+aiosqlite://")
        async with eng.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        async with AsyncSession(eng) as s:
            s.add_all([
                Hearing(id=1, court_time=time(9, 0)),
                Hearing(id=2, court_time=time(15, 30)),
            ])
            await s.commit()
            rows = (await s.execute(_filter('{"court_time": {"$gt": "12:00"}}'))).scalars().all()
            return [h.id for h in rows]

    assert asyncio.run(run()) == [2]
