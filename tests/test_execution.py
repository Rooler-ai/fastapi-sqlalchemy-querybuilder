"""Row-level execution tests against in-memory SQLite.

The rest of the suite compiles Selects to SQL strings; these prove the generated
queries actually *return the right rows*. Sync engine is fine — the Select is
identical to the async path, without the ceremony.
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from querybuilder import build_query

from models import Address, Base, Organization, Region, Stage, Status, User, make_params


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _rows(session, **params):
    return session.execute(build_query(User, make_params(**params))).scalars().all()


def _seed_two_users(session):
    """U1: home=A work=B; U2: home=B work=A — mirror images."""
    a, b = Address(city="A"), Address(city="B")
    org = Organization(name="acme", region=Region(name="west"))
    session.add_all([a, b, org])
    session.flush()
    session.add_all([
        User(username="U1", status=Status.ACTIVE, age=10,
             home_address=a, work_address=b, organization=org),
        User(username="U2", status=Status.INACTIVE, age=20,
             home_address=b, work_address=a, organization=org),
    ])
    session.commit()


# --- THE headline proof: row-correctness, not just SQL text -----------------

def test_same_model_two_paths_returns_correct_row(session):
    _seed_two_users(session)
    rows = _rows(session, filters='{"home_address.city": {"$eq": "A"}, "work_address.city": {"$eq": "B"}}')
    # Only U1 matches home=A AND work=B. The fork's collapsed alias would apply
    # both predicates to one Address and return nothing.
    assert [r.username for r in rows] == ["U1"]


def test_eq_string_returns_correct_row(session):
    _seed_two_users(session)
    rows = _rows(session, filters='{"username": {"$eq": "U1"}}')
    assert [r.username for r in rows] == ["U1"]


def test_gt_integer_returns_correct_row(session):
    _seed_two_users(session)
    rows = _rows(session, filters='{"age": {"$gt": 15}}')
    assert [r.username for r in rows] == ["U2"]


def test_relationship_and_chain_filter_returns_rows(session):
    _seed_two_users(session)
    assert len(_rows(session, filters='{"organization.name": {"$eq": "acme"}}')) == 2
    assert len(_rows(session, filters='{"organization.region.name": {"$eq": "west"}}')) == 2


def test_between_idiom_two_operators_on_one_field(session):
    _seed_two_users(session)
    rows = _rows(session, filters='{"age": {"$gte": 5, "$lt": 15}}')
    assert [r.username for r in rows] == ["U1"]


# --- enums: name==value works; name!=value is the discriminating case -------

def test_enum_eq_when_name_equals_value(session):
    _seed_two_users(session)
    rows = _rows(session, filters='{"status": {"$eq": "active"}}')
    assert [r.username for r in rows] == ["U1"]


def test_enum_storage_is_member_name(session):
    """Document what SQLAlchemy actually persists for an enum (informational)."""
    _seed_two_users(session)
    session.execute(text("UPDATE users SET stage='ACCOUNT_SETUP' WHERE username='U1'"))
    session.commit()
    stored = session.execute(
        text("SELECT stage FROM users WHERE username='U1'")
    ).scalar_one()
    # SQLAlchemy's Enum persists the member NAME by default, not its .value.
    assert stored == "ACCOUNT_SETUP"


def test_enum_eq_by_value_when_name_differs_from_value(session):
    """User sends the enum VALUE ("accountsetup"); the row must come back.

    This is the case a coincidental name==value enum (Status) cannot reveal.
    """
    a, b = Address(city="A"), Address(city="B")
    org = Organization(name="acme")
    session.add_all([a, b, org])
    session.flush()
    session.add(User(username="S1", status=Status.ACTIVE, stage=Stage.ACCOUNT_SETUP,
                     home_address=a, work_address=b, organization=org))
    session.commit()
    rows = _rows(session, filters='{"stage": {"$eq": "accountsetup"}}')
    assert [r.username for r in rows] == ["S1"]
