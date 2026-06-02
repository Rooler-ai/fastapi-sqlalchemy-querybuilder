"""Row-level execution tests against in-memory SQLite.

The rest of the suite compiles Selects to SQL strings; these prove the generated
queries actually *return the right rows*. Sync engine is fine — the Select is
identical to the async path, without the ceremony.
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from querybuilder import build_query

from models import (
    Address, Base, Category, Organization, Post, Region, Stage, Status, User, make_params,
)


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


# --- to-many EXISTS (Phase 3) -----------------------------------------------

def _seed_for_posts(session):
    a = Address(city="A")
    org = Organization(name="acme")
    session.add_all([a, org])
    session.flush()
    u1 = User(username="U1", status=Status.ACTIVE, home_address=a, work_address=a, organization=org)
    u2 = User(username="U2", status=Status.ACTIVE, home_address=a, work_address=a, organization=org)
    session.add_all([u1, u2])
    session.flush()
    return u1, u2


def test_to_many_filter_returns_matching_user_once(session):
    # THE fan-out proof: U1 has TWO posts that both match; it must come back
    # exactly once. A plain join would duplicate the row and inflate the count.
    u1, u2 = _seed_for_posts(session)
    session.add_all([
        Post(title="hello world", author=u1),
        Post(title="hello again", author=u1),
        Post(title="goodbye", author=u2),
    ])
    session.commit()
    rows = _rows(session, filters='{"posts.title": {"$contains": "hello"}}')
    assert [r.username for r in rows] == ["U1"]


def test_to_many_no_match_excludes_user(session):
    u1, u2 = _seed_for_posts(session)
    session.add(Post(title="hello", author=u1))
    session.commit()
    # No post with this title -> excluded (and U2, with no posts, is excluded too).
    assert _rows(session, filters='{"posts.title": {"$eq": "absent"}}') == []


def test_to_many_chain_filter_returns_correct_row(session):
    tech, news = Category(name="tech"), Category(name="news")
    u1, u2 = _seed_for_posts(session)
    session.add_all([tech, news])
    session.flush()
    session.add_all([
        Post(title="p1", author=u1, category=tech),
        Post(title="p2", author=u2, category=news),
    ])
    session.commit()
    rows = _rows(session, filters='{"posts.category.name": {"$eq": "tech"}}')
    assert [r.username for r in rows] == ["U1"]


def test_to_many_negative_operator_is_operator_inside_exists(session):
    # "$ne x" on a to-many means "has a post whose title != x" (operator inside
    # the EXISTS), so U1 (only "x") is excluded and U2 (has a "y") is included.
    u1, u2 = _seed_for_posts(session)
    session.add_all([
        Post(title="x", author=u1),
        Post(title="x", author=u2),
        Post(title="y", author=u2),
    ])
    session.commit()
    rows = _rows(session, filters='{"posts.title": {"$ne": "x"}}')
    assert [r.username for r in rows] == ["U2"]


def test_isnull_on_relationship_path_requires_a_related_row(session):
    # Phase 3 semantics: "$isnull on organization.region.name" means "has an org
    # that has a region whose name is null" — NOT "has no region". A user whose
    # org has no region is therefore excluded (under the old LEFT JOIN it matched).
    west = Region(name="west")
    org_with = Organization(name="acme", region=west)
    org_without = Organization(name="beta")            # region_id stays NULL
    a = Address(city="A")
    session.add_all([west, org_with, org_without, a])
    session.flush()
    u1 = User(username="U1", status=Status.ACTIVE, home_address=a, work_address=a, organization=org_with)
    u2 = User(username="U2", status=Status.ACTIVE, home_address=a, work_address=a, organization=org_without)
    session.add_all([u1, u2])
    session.commit()

    # No region has a NULL name, and "no region" no longer counts as null -> empty.
    assert _rows(session, filters='{"organization.region.name": {"$isnull": true}}') == []
    # $isnotnull matches the user whose org has a region with a non-null name.
    matched = _rows(session, filters='{"organization.region.name": {"$isnotnull": true}}')
    assert [r.username for r in matched] == ["U1"]


def test_to_many_search_finds_user_once(session):
    # search hits posts.title (a to-many searchable path) via EXISTS; U1 has two
    # matching posts but must come back exactly once.
    u1, u2 = _seed_for_posts(session)
    session.add_all([
        Post(title="hello world", author=u1),
        Post(title="hello again", author=u1),
        Post(title="unrelated", author=u2),
    ])
    session.commit()
    rows = _rows(session, search="hello")
    assert [r.username for r in rows] == ["U1"]
