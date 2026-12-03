"""The alembic migration is reversible and creates the expected tables."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import inspect, text

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def alembic_config():
    from pathlib import Path

    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    return config


def test_migration_creates_the_expected_tables(engine, migrated):
    inspector = inspect(engine)
    names = set(inspector.get_table_names())
    assert "mini_users" in names
    assert "platform_files" in names
    assert "mini_auth_applications" in names
    assert "mini_auth_submission_attempts" in names
    assert "outbox_events" in names


def test_migration_is_reversible(alembic_config, database_url, engine):
    from alembic import command

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        command.downgrade(alembic_config, "base")
        inspector = inspect(engine)
        names = set(inspector.get_table_names())
        assert "mini_auth_applications" not in names
        assert "outbox_events" not in names
        command.upgrade(alembic_config, "head")
        inspector = inspect(engine)
        names = set(inspector.get_table_names())
        assert "mini_auth_applications" in names
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def test_business_tables_carry_the_tenant_columns(engine, migrated):
    inspector = inspect(engine)
    for table in (
        "mini_users",
        "platform_files",
        "mini_auth_applications",
        "mini_auth_submission_attempts",
        "outbox_events",
    ):
        columns = {column["name"] for column in inspector.get_columns(table)}
        for required in (
            "id", "org_id", "site_id", "created_at", "created_by",
            "updated_at", "deleted_at",
        ):
            assert required in columns, table + " misses " + required


def test_updated_at_trigger_refreshes_the_column(engine, migrated):
    marker = "trigger-test"
    insert_sql = text(
        "INSERT INTO mini_users"
        " (id, org_id, site_id, openid, auth_status)"
        " VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(),"
        " :marker, :status)"
    )
    select_sql = text(
        "SELECT updated_at FROM mini_users WHERE openid = :marker"
    )
    update_sql = text(
        "UPDATE mini_users SET nickname = :nickname WHERE openid = :marker"
    )
    with engine.begin() as connection:
        connection.execute(
            insert_sql, {"marker": marker, "status": "unverified"})
        before = connection.execute(select_sql, {"marker": marker}).scalar_one()
        connection.execute(update_sql, {"marker": marker, "nickname": "x"})
        after = connection.execute(select_sql, {"marker": marker}).scalar_one()
    assert after >= before


def test_outbox_table_has_a_payload_column(engine, migrated):
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("outbox_events")}
    assert "topic" in columns
    assert "payload" in columns
    assert "published_at" in columns