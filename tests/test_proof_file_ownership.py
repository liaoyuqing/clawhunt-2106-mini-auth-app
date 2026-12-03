"""AC2: a proof file of another member must be refused with 403.

The ownership check runs before any write, so a refused submission leaves no
row behind."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.models import AuthApplication, OutboxEvent, SubmissionAttempt

pytestmark = pytest.mark.db


def test_proof_file_of_another_user_is_forbidden(
    client, make_member, make_file, member_headers, db_session
):
    member = make_member()
    other = make_member()
    stolen = make_file(owner_id=other.id)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(stolen.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PROOF_FILE_FORBIDDEN"

    applications = db_session.execute(
        select(func.count(AuthApplication.id))).scalar_one()
    assert applications == 0


def test_forbidden_submission_writes_no_outbox_event(
    client, make_member, make_file, member_headers, db_session
):
    member = make_member()
    other = make_member()
    stolen = make_file(owner_id=other.id)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(stolen.id)],
    }
    client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    events = db_session.execute(select(func.count(OutboxEvent.id))).scalar_one()
    assert events == 0


def test_forbidden_submission_writes_no_attempt_row(
    client, make_member, make_file, member_headers, db_session
):
    member = make_member()
    other = make_member()
    stolen = make_file(owner_id=other.id)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(stolen.id)],
    }
    client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    attempts = db_session.execute(
        select(func.count(SubmissionAttempt.id))).scalar_one()
    assert attempts == 0


def test_mixed_ownership_proof_files_are_forbidden(
    client, make_member, make_file, member_headers
):
    member = make_member()
    other = make_member()
    own = make_file(owner_id=member.id)
    foreign = make_file(owner_id=other.id)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(own.id), str(foreign.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 403


def test_unknown_proof_file_returns_404(
    client, member, member_headers
):
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(uuid.uuid4())],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROOF_FILE_NOT_FOUND"


def test_non_image_proof_file_is_rejected(
    client, member, make_file, member_headers
):
    bad = make_file(owner_id=member.id, content_type="application/pdf")
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(bad.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PROOF_FILE_TYPE_INVALID"


def test_proof_file_larger_than_five_mb_is_rejected(
    client, member, make_file, member_headers
):
    big = make_file(owner_id=member.id, size_bytes=5 * 1024 * 1024 + 1)
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(big.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PROOF_FILE_TOO_LARGE"


def test_proof_file_of_another_tenant_is_not_found(
    client, member, make_file, member_headers
):
    foreign_org = uuid.uuid4()
    foreign = make_file(
        owner_id=member.id, file_org_id=foreign_org, file_site_id=uuid.uuid4())
    body = {
        "real_name": "李四",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "说明",
        "proof_file_ids": [str(foreign.id)],
    }
    response = client.post(
        "/api/mini/auth/applications", json=body, headers=member_headers(member.id)
    )
    assert response.status_code == 404