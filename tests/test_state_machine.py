"""The state machine of the authentication application.

The transitions are exercised through the HTTP layer so that the service
logic and the persisted state are checked together."""

from __future__ import annotations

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


def _status(db_session, application_id) -> str:
    db_session.expire_all()
    row = db_session.execute(
        select(AuthApplication).where(
            AuthApplication.id == application_id)
    ).scalar_one()
    return row.status


def test_transition_none_to_submitted(
    client, member, submission_body, member_headers, db_session
):
    import uuid

    payload = _submit(client, member, submission_body, member_headers)
    assert _status(db_session, uuid.UUID(payload["application_id"])) == "submitted"


def test_transition_submitted_to_approved(
    client, member, submission_body, member_headers, staff_headers, db_session
):
    import uuid

    payload = _submit(client, member, submission_body, member_headers)
    response = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "approve"},
        headers=staff_headers(),
    )
    assert response.status_code == 200
    assert _status(db_session, uuid.UUID(payload["application_id"])) == "approved"


def test_transition_submitted_to_rejected(
    client, member, submission_body, member_headers, staff_headers, db_session
):
    import uuid

    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "reject", "reason": "材料不清晰"},
        headers=staff_headers(),
    )
    assert _status(db_session, uuid.UUID(payload["application_id"])) == "rejected"


def test_transition_submitted_to_withdrawn(
    client, member, submission_body, member_headers, db_session
):
    import uuid

    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/withdraw",
        headers=member_headers(member.id),
    )
    assert _status(db_session, uuid.UUID(payload["application_id"])) == "withdrawn"


def test_transition_rejected_to_submitted_keeps_the_old_row(
    client, member, submission_body, member_headers, staff_headers, db_session
):
    import uuid

    first = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{first['application_id']}/decide",
        json={"decision": "reject", "reason": "材料不清晰"},
        headers=staff_headers(),
    )
    second = _submit(client, member, submission_body, member_headers)
    assert _status(db_session, uuid.UUID(first["application_id"])) == "rejected"
    assert _status(db_session, uuid.UUID(second["application_id"])) == "submitted"


def test_approved_member_cannot_submit_again(
    client, member, submission_body, member_headers, staff_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "approve"},
        headers=staff_headers(),
    )
    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_VERIFIED"


def test_deciding_twice_returns_409(
    client, member, submission_body, member_headers, staff_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "approve"},
        headers=staff_headers(),
    )
    response = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "reject", "reason": "改主意"},
        headers=staff_headers(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_STATE"


def test_rejection_without_reason_returns_422(
    client, member, submission_body, member_headers, staff_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    response = client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "reject"},
        headers=staff_headers(),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "REJECTION_REASON_REQUIRED"


def test_decision_updates_the_member_auth_status(
    client, member, submission_body, member_headers, staff_headers, db_session
):
    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "reject", "reason": "材料不清晰"},
        headers=staff_headers(),
    )
    db_session.expire_all()
    member_row = db_session.execute(
        select(MiniUser).where(MiniUser.id == member.id)
    ).scalar_one()
    assert member_row.auth_status == "rejected"