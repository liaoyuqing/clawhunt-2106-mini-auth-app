"""The query endpoint: GET /api/mini/auth/applications/current."""

from __future__ import annotations

import uuid

import pytest

pytestmark = pytest.mark.db


def _submit(client, member, submission_body, member_headers):
    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert response.status_code == 201
    return response.json()


def test_current_returns_the_latest_application(
    client, member, submission_body, member_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.status_code == 200
    assert response.json()["application_id"] == payload["application_id"]
    assert response.json()["status"] == "submitted"


def test_current_returns_rejection_reason(
    client, member, submission_body, member_headers, staff_headers
):
    payload = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{payload['application_id']}/decide",
        json={"decision": "reject", "reason": "营业执照模糊"},
        headers=staff_headers(),
    )
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["rejection_reason"] == "营业执照模糊"


def test_current_returns_the_submission_time(
    client, member, submission_body, member_headers
):
    _submit(client, member, submission_body, member_headers)
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.status_code == 200
    assert response.json()["submitted_at"]


def test_current_without_any_application_returns_404(
    client, member, member_headers
):
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "APPLICATION_NOT_FOUND"


def test_current_shows_the_newest_application_after_a_resubmission(
    client, member, submission_body, member_headers, staff_headers
):
    first = _submit(client, member, submission_body, member_headers)
    client.post(
        f"/api/mini/auth/applications/{first['application_id']}/decide",
        json={"decision": "reject", "reason": "材料不清晰"},
        headers=staff_headers(),
    )
    second = _submit(client, member, submission_body, member_headers)
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.json()["application_id"] == second["application_id"]
    assert response.json()["status"] == "submitted"


def test_current_is_scoped_to_the_calling_member(
    client, make_member, submission_body, member_headers
):
    member = make_member()
    other = make_member()
    payload = _submit(client, other, submission_body, member_headers)
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id),
    )
    assert response.status_code == 404


def test_current_of_another_tenant_returns_404(
    client, member, submission_body, member_headers, org_id, site_id
):
    _submit(client, member, submission_body, member_headers)
    other_org = uuid.uuid4()
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id, org=other_org),
    )
    assert response.status_code == 404