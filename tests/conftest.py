"""Shared fixtures for the member authentication test-suite.

The database tests run against a real PostgreSQL 16 instance.  Point
DATABASE_URL at an empty database and the suite creates the schema with
alembic and truncates the tables between the test cases.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.clock import FrozenClock  # noqa: E402
from app.config import Settings  # noqa: E402
from app.identity import sign_token  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import MiniUser, PlatformFile  # noqa: E402

TEST_SIGNING_KEY = b"test-only-identity-signing-key-2106"
FROZEN_NOW = datetime(2026, 12, 3, 2, 0, 0, tzinfo=timezone.utc)
TABLES = (
    "mini_auth_applications",
    "mini_auth_submission_attempts",
    "outbox_events",
    "platform_files",
    "mini_users",
)


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    return url


@pytest.fixture(scope="session")
def engine(database_url: str):
    eng = create_engine(database_url, pool_pre_ping=True, future=True)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture(scope="session")
def migrated(engine, database_url: str):
    """Bring the test database to the alembic head."""
    from alembic import command
    from alembic.config import Config

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    try:
        command.downgrade(config, "base")
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    return True


@pytest.fixture(autouse=True)
def clean_tables(request):
    """Every database test starts with empty tables.

    Tests without the db marker never touch the database, so the pure unit
    subset stays runnable on a machine that has no PostgreSQL at all.
    """
    if "db" not in request.keywords:
        yield
        return
    engine = request.getfixturevalue("engine")
    request.getfixturevalue("migrated")
    with engine.begin() as connection:
        connection.execute(
            text("TRUNCATE TABLE " + ", ".join(TABLES) + " CASCADE")
        )
    yield


@pytest.fixture()
def db_session(session_factory) -> Session:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def clock() -> FrozenClock:
    return FrozenClock(FROZEN_NOW)


@pytest.fixture()
def settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url, identity_signing_key=TEST_SIGNING_KEY
    )


@pytest.fixture()
def app(settings, clock, session_factory):
    return create_app(settings=settings, clock=clock, session_factory=session_factory)


@pytest.fixture()
def client(app) -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def site_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def make_member(db_session, org_id, site_id):
    """Factory creating a member row with a chosen auth_status."""

    def factory(*, auth_status: str = "unverified", openid: str | None = None,
               member_org_id=None, member_site_id=None):
        member = MiniUser(
            id=uuid.uuid4(),
            org_id=member_org_id or org_id,
            site_id=member_site_id or site_id,
            openid=openid or ("wx_" + uuid.uuid4().hex),
            nickname="测试会员",
            auth_status=auth_status,
            created_by=uuid.uuid4(),
        )
        db_session.add(member)
        db_session.commit()
        return member

    return factory


@pytest.fixture()
def member(make_member):
    """A member with the default auth_status unverified."""
    return make_member()


@pytest.fixture()
def make_file(db_session, org_id, site_id):
    """Factory creating a proof file row owned by a member."""

    def factory(*, owner_id: uuid.UUID, content_type: str = "image/png",
               size_bytes: int = 1024, file_name: str = "proof.png",
               file_org_id=None, file_site_id=None):
        row = PlatformFile(
            id=uuid.uuid4(),
            org_id=file_org_id or org_id,
            site_id=file_site_id or site_id,
            owner_mini_user_id=owner_id,
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            storage_key="proof/" + uuid.uuid4().hex,
            created_by=owner_id,
        )
        db_session.add(row)
        db_session.commit()
        return row

    return factory


@pytest.fixture()
def member_token(clock):
    """Build a signed member token for the frozen clock."""

    def factory(mini_user_id: uuid.UUID, *, agent_id: str = "agent-2106"):
        ts = str(int(clock.now().timestamp()))
        return sign_token(
            TEST_SIGNING_KEY, agent_id, "member", ts, mini_user_id
        )

    return factory


@pytest.fixture()
def staff_token(clock):
    """Build a signed staff token for the frozen clock."""

    def factory(*, agent_id: str = "staff-2106", role: str = "staff"):
        ts = str(int(clock.now().timestamp()))
        return sign_token(TEST_SIGNING_KEY, agent_id, role, ts)

    return factory


@pytest.fixture()
def member_headers(member_token, org_id, site_id):
    """Build the three mandatory headers for a member request."""

    def factory(mini_user_id: uuid.UUID, *, token: str | None = None,
               org: uuid.UUID | None = None, site: uuid.UUID | None = None):
        return {
            "X-Agent-Token": token if token is not None else member_token(mini_user_id),
            "X-Org-Id": str(org or org_id),
            "X-Site-Id": str(site or site_id),
        }

    return factory


@pytest.fixture()
def staff_headers(staff_token, org_id, site_id):
    """Build the three mandatory headers for a staff request."""

    def factory(*, token: str | None = None):
        return {
            "X-Agent-Token": token if token is not None else staff_token(),
            "X-Org-Id": str(org_id),
            "X-Site-Id": str(site_id),
        }

    return factory


@pytest.fixture()
def submission_body(make_file):
    """Build a valid submission body with own proof files."""

    def factory(member, **overrides):
        proof = make_file(owner_id=member.id)
        body = {
            "real_name": "张三",
            "enterprise_name": "示例科技有限公司",
            "position": "运营经理",
            "proof_file_ids": [str(proof.id)],
            "remark": "营业执照与授权书",
        }
        body.update(overrides)
        return body

    return factory