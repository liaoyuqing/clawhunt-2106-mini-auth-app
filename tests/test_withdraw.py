"""AC4 and the withdrawal rules: withdrawing rolls the auth_status back to
the value captured before the submission."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models import AuthApplication, MiniUser

pytestmark = pytest.mark.db


def _submit(client, member, submission_body, member_headers):
    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert response.status_code == 201
    return response.json()


def _auth_status(db_session, member_id) -> str:
    db_session.expire_all()
    member = db_session.execute(
        select(MiniUser).where(MiniUser.id == member_id)
    ).scalar_one()
    return member.auth_status


def test_withdraw_restores_previous_auth_status(
    client, make_member, submission_body, member_headers, db_session
):
    """AC4: an unverified member submits, then withdraws, and auth_status
    returns to unverified (the value captured before submission)."""
    member = make_member(auth_status="unverified")
    payload = _submit(client, member, submission_body, member_headers)
    assert _auth_status(db_session, member.id) == "pending"

    withdrawn = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["restored_auth_status"] == "unverified"
    assert _auth_status(db_session, member.id) == "unverified"

def test_withdraw_after_rejection_restores_rejected_status(
    client, make_member, submission_body, member_headers, staff_headers, db_session
):
    member = make_member(auth_status="unverified")
    first = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{first['application_id']}/decide",
        json={"decision": "reject", "reason": "材料不清晰"},
        headers=staff_headers(),
    )
    assert _auth_status(db_session, member.id) == "rejected"

    second = _submit(client, member, submission_body, member_headers)
    assert _auth_status(db_session, member.id) == "pending"
    withdrawn = client.post(
        f"/api/mini/auth/applications/{second['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["restored_auth_status"] == "rejected"
    assert _auth_status(db_session, member.id) == "rejected"


def test_withdraw_marks_the_application_withdrawn(
    client, member, submission_body, member_headers, db_session
):
    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    db_session.expire_all()
    row = db_session.execute(
        select(AuthApplication).where(
            AuthApplication.id == uuid.UUID(payload["application_id"]))
    ).scalar_one()
    assert row.status == "withdrawn"
    assert row.withdrawn_at is not None


def test_withdraw_of_an_unknown_application_returns_404(
    client, member, member_headers
):
    response = client.post(
        f"/api/mini/auth/applications/{uuid.uuid4()}/withdraw",
        headers=member_headers(member.id),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "APPLICATION_NOT_FOUND"


def test_withdraw_of_another_member_application_returns_404(
    client, make_member, submission_body, member_headers
):
    member = make_member()
    other = make_member()
    payload = _submit(client, other, submission_body, member_headers)
    response = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert response.status_code == 404


def test_withdraw_twice_returns_409(
    client, member, submission_body, member_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    first = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "INVALID_STATE"


def test_withdraw_writes_an_outbox_event(
    client, member, submission_body, member_headers, db_session
):
    from sqlalchemy import select

    from app.models import OutboxEvent

    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    event = db_session.execute(
        select(OutboxEvent).where(
            OutboxEvent.topic == "member_auth.withdrawn")
    ).scalar_one()
    assert event.payload["application_id"] == payload["application_id"]