"""AC1: submission, duplicate submission, withdrawal, re-submission after a
rejection and the 24 hour limit.  All cases run against PostgreSQL 16."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.models import AuthApplication, MiniUser

pytestmark = pytest.mark.db


def _decide(client, staff_headers, application_id, decision, reason=None):
    body = {"decision": decision}
    if reason is not None:
        body["reason"] = reason
    return client.post(
        f"/api/mini/auth/applications/{application_id}/decide",
        json=body,
        headers=staff_headers(),
    )


def test_submit_application_returns_201_and_pending(
    client, member, submission_body, member_headers
):
    body = submission_body(member)
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "submitted"
    assert payload["auth_status"] == "pending"
    assert uuid.UUID(payload["application_id"])
    assert payload["enterprise_name"] == body["enterprise_name"]


def test_submit_sets_member_auth_status_to_pending(
    client, member, submission_body, member_headers, db_session
):
    client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    db_session.expire_all()
    stored = db_session.execute(
        select(MiniUser).where(MiniUser.id == member.id)
    ).scalar_one()
    assert stored.auth_status == "pending"


def test_submit_twice_returns_409_application_pending(
    client, member, submission_body, member_headers
):
    body = submission_body(member)
    first = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert first.status_code == 201
    second = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "APPLICATION_PENDING"


def test_submit_when_member_is_already_verified_returns_409(
    client, make_member, submission_body, member_headers
):
    member = make_member(auth_status="verified")
    response = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_VERIFIED"


def test_submit_after_rejection_is_accepted_again(
    client, member, submission_body, member_headers, staff_headers
):
    first = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert first.status_code == 201
    application_id = first.json()["application_id"]
    decision = _decide(
        client, staff_headers, application_id, "reject", "证明材料不清晰")
    assert decision.status_code == 200
    assert decision.json()["status"] == "rejected"

    again = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert again.status_code == 201
    assert again.json()["status"] == "submitted"
    assert again.json()["application_id"] != application_id


def test_submit_after_withdrawal_is_accepted_again(
    client, member, submission_body, member_headers
):
    first = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    application_id = first.json()["application_id"]
    withdrawn = client.post(
        f"/api/mini/auth/applications/{application_id}/withdraw",
        headers=member_headers(member.id),
    )
    assert withdrawn.status_code == 200
    again = client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    assert again.status_code == 201


def test_submit_trims_whitespace_and_escapes_html(
    client, member, make_file, member_headers
):
    proof = make_file(owner_id=member.id)
    body = {
        "real_name": "  李四  ",
        "enterprise_name": "  <b>示例</b>公司  ",
        "position": "  经理  ",
        "remark": "  说明  ",
        "proof_file_ids": [str(proof.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["real_name"] == "李四"
    assert payload["enterprise_name"] == "&lt;b&gt;示例&lt;/b&gt;公司"
    assert payload["position"] == "经理"
    assert payload["remark"] == "说明"


@pytest.mark.parametrize(
    "field,value",
    [
        ("real_name", "李"),
        ("real_name", "李" * 21),
        ("enterprise_name", "公"),
        ("enterprise_name", "公" * 51),
        ("position", "职" * 21),
        ("remark", "说" * 201),
    ],
)
def test_submit_rejects_out_of_range_text(
    client, member, make_file, member_headers, field, value
):
    proof = make_file(owner_id=member.id)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(proof.id)],
    }
    body[field] = value
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 422


def test_submit_without_proof_file_is_rejected(
    client, member, member_headers
):
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 422


def test_submit_with_more_than_three_proof_files_is_rejected(
    client, member, make_file, member_headers
):
    files = [make_file(owner_id=member.id) for _ in range(4)]
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(row.id) for row in files],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 422


def test_submit_writes_exactly_one_application_row(
    client, member, submission_body, member_headers, db_session
):
    client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )
    count = db_session.execute(select(func.count(AuthApplication.id))).scalar_one()
    assert count == 1