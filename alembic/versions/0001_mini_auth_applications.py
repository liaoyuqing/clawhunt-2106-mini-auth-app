"""Baseline tables of the member authentication flow.

Revision ID: 0001_mini_auth_applications
Revises:
Create Date: 2026-12-03

Tables:
    mini_users                    member account (integration point with login)
    platform_files                proof material of the platform file service
    mini_auth_applications        one certification application
    mini_auth_submission_attempts one row per accepted submission (24h window)
    outbox_events                transactional outbox for the staff side
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_mini_auth_applications"
down_revision = None
branch_labels = None
depends_on = None


def _tenant_columns() -> list:
    return [
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
    ]


def _timestamps() -> list:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "mini_users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        sa.Column("openid", sa.String(128), nullable=False),
        sa.Column("nickname", sa.String(64), nullable=True),
        sa.Column("auth_status", sa.String(32), nullable=False,
                  server_default="unverified"),
        *_timestamps(),
        sa.UniqueConstraint("org_id", "openid", name="uq_mini_users_org_openid"),
    )
    op.create_index("ix_mini_users_org_site", "mini_users", ["org_id", "site_id"])
    op.create_index("ix_mini_users_auth_status", "mini_users", ["auth_status"])

    op.create_table(
        "platform_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        sa.Column("owner_mini_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_key", sa.String(255), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_platform_files_owner", "platform_files",
                    ["owner_mini_user_id"])
    op.create_index("ix_platform_files_org_site", "platform_files",
                    ["org_id", "site_id"])

    op.create_table(
        "mini_auth_applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        sa.Column("mini_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("real_name", sa.String(64), nullable=False),
        sa.Column("enterprise_name", sa.String(255), nullable=False),
        sa.Column("position", sa.String(64), nullable=True),
        sa.Column("remark", sa.String(512), nullable=True),
        sa.Column("proof_file_ids", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("status_before_submit", sa.String(32), nullable=False),
        sa.Column("rejection_reason", sa.String(512), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_auth_applications_user", "mini_auth_applications",
                    ["org_id", "site_id", "mini_user_id"])
    op.create_index("ix_auth_applications_status", "mini_auth_applications",
                    ["status"])
    op.create_index("ix_auth_applications_submitted_at", "mini_auth_applications",
                    ["submitted_at"])

    op.create_table(
        "mini_auth_submission_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        sa.Column("mini_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_submission_attempts_window", "mini_auth_submission_attempts",
                    ["mini_user_id", "attempted_at"])

    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        sa.Column("topic", sa.String(128), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_outbox_events_topic", "outbox_events", ["topic"])
    op.create_index("ix_outbox_events_unpublished", "outbox_events",
                    ["published_at"])

    op.execute(
        """
        CREATE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at = clock_timestamp();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in (
        "mini_users",
        "platform_files",
        "mini_auth_applications",
        "mini_auth_submission_attempts",
        "outbox_events",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_updated_at
            BEFORE UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
            """
        )


def downgrade() -> None:
    for table in (
        "outbox_events",
        "mini_auth_submission_attempts",
        "mini_auth_applications",
        "platform_files",
        "mini_users",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_updated_at ON {table};")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at();")
    op.drop_table("outbox_events")
    op.drop_table("mini_auth_submission_attempts")
    op.drop_table("mini_auth_applications")
    op.drop_table("platform_files")
    op.drop_table("mini_users")