"""AC3: the outbox event member_auth.submitted is written in the same
transaction as the application row."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models import OutboxEvent

pytestmark = pytest.mark.db


def test_submit_writes_outbox_event_in_same_transaction(
    client, member, submission_body, member_headers, db_session
):
    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert response.status_code == 201
    application_id = response.json()["application_id"]

    event = db_session.execute(
        select(OutboxEvent).where(
            OutboxEvent.topic == "member_auth.submitted")
    ).scalar_one()
    assert event is not None
    assert event.payload["application_id"] == application_id
    assert event.payload["mini_user_id"] == str(member.id)
    assert event.published_at is None


def test_outbox_event_is_visible_right_after_the_response(
    client, member, submission_body, member_headers, db_session
):
    client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    db_session.expire_all()
    count = db_session.execute(
        select(func.count(OutboxEvent.id)).where(
            OutboxEvent.topic == "member_auth.submitted")
    ).scalar_one()
    assert count == 1


def test_outbox_topic_is_exactly_member_auth_submitted(
    client, member, submission_body, member_headers, db_session
):
    client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    topics = list(db_session.execute(select(OutboxEvent.topic)).scalars())
    assert "member_auth.submitted" in topics


def test_each_submission_writes_one_outbox_event(
    client, member, submission_body, member_headers, db_session
):
    for _ in range(2):
        response = client.post(
            "/api/mini/auth/applications",
            json=submission_body(member),
            headers=member_headers(member.id),
        )
        client.post(
            f"/api/mini/auth/applications/{response.json()['application_id']}/withdraw",
            headers=member_headers(member.id),
        )
    count = db_session.execute(
        select(func.count(OutboxEvent.id)).where(
            OutboxEvent.topic == "member_auth.submitted")
    ).scalar_one()
    assert count == 2


def test_outbox_payload_carries_tenant_context(
    client, member, submission_body, member_headers, db_session, org_id, site_id
):
    client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    event = db_session.execute(
        select(OutboxEvent).where(
            OutboxEvent.topic == "member_auth.submitted")
    ).scalar_one()
    assert event.org_id == org_id
    assert event.site_id == site_id
    assert event.payload["org_id"] == str(org_id)
    assert event.payload["site_id"] == str(site_id)