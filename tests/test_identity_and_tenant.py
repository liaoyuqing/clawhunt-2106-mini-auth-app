"""Identity and tenant isolation of the mini endpoints."""

from __future__ import annotations

import uuid

import pytest

from app.identity import sign_token

from conftest import TEST_SIGNING_KEY

pytestmark = pytest.mark.db


def test_missing_agent_token_returns_401(
    client, member, org_id, site_id
):
    response = client.post(
        "/api/mini/auth/applications",
        json={"real_name": "李四", "enterprise_name": "示例科技有限公司",
              "proof_file_ids": [str(uuid.uuid4())]},
        headers={"X-Org-Id": str(org_id), "X-Site-Id": str(site_id)},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AGENT_TOKEN_MISSING"


def test_tampered_signature_returns_401(
    client, member, member_headers
):
    token = member_headers(member.id)["X-Agent-Token"]
    parts = token.split("|")
    parts[-1] = "0" * 64
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id, token="|".join(parts)),
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AGENT_TOKEN_INVALID"


def test_expired_token_returns_401(
    client, member, member_headers, clock
):
    old = str(int(clock.now().timestamp()) - 3600)
    token = sign_token(TEST_SIGNING_KEY, "agent-2106", "member", old, member.id)
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id, token=token),
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AGENT_TOKEN_EXPIRED"


def test_missing_org_header_returns_422(
    client, member, member_headers
):
    headers = member_headers(member.id)
    headers.pop("X-Org-Id")
    response = client.get(
        "/api/mini/auth/applications/current", headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TENANT_CONTEXT_MISSING"


def test_missing_site_header_returns_422(
    client, member, member_headers
):
    headers = member_headers(member.id)
    headers.pop("X-Site-Id")
    response = client.get(
        "/api/mini/auth/applications/current", headers=headers)
    assert response.status_code == 422


def test_non_uuid_tenant_header_returns_422(
    client, member, member_headers
):
    response = client.get(
        "/api/mini/auth/applications/current",
        headers=member_headers(member.id, org="not-a-uuid"),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TENANT_CONTEXT_INVALID"


def test_staff_token_cannot_use_the_member_endpoint(
    client, staff_headers
):
    response = client.get(
        "/api/mini/auth/applications/current", headers=staff_headers())
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MEMBER_ROLE_REQUIRED"


def test_member_token_cannot_use_the_decide_endpoint(
    client, member, member_headers
):
    response = client.post(
        f"/api/mini/auth/applications/{uuid.uuid4()}/decide",
        json={"decision": "approve"},
        headers=member_headers(member.id),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "STAFF_ROLE_REQUIRED"


def test_cross_tenant_submission_is_not_found(
    client, member, submission_body, member_headers, db_session
):
    from sqlalchemy import func, select

    from app.models import AuthApplication

    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id, org=uuid.uuid4()),
    )
    assert response.status_code == 404
    count = db_session.execute(select(func.count(AuthApplication.id))).scalar_one()
    assert count == 0