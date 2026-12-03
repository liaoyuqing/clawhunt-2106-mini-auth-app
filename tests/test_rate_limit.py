"""AC1: the rolling 24 hour submission window.

The window is a rolling window over persisted rows, the test moves a frozen
clock instead of sleeping."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models import SubmissionAttempt

pytestmark = pytest.mark.db


def _submit(client, member, submission_body, member_headers):
    return client.post(
        "/api/mini/auth/applications",
        json=submission_body(member),
        headers=member_headers(member.id),
    )


def _withdraw(client, member, member_headers, application_id):
    return client.post(
        f"/api/mini/auth/applications/{application_id}/withdraw",
        headers=member_headers(member.id),
    )


def test_second_submission_inside_window_is_accepted(
    client, member, submission_body, member_headers
):
    first = _submit(client, member, submission_body, member_headers)
    assert first.status_code == 201
    _withdraw(client, member, member_headers, first.json()["application_id"])
    second = _submit(client, member, submission_body, member_headers)
    assert second.status_code == 201


def test_third_submission_inside_window_is_accepted(
    client, member, submission_body, member_headers
):
    for _ in range(2):
        response = _submit(client, member, submission_body, member_headers)
        assert response.status_code == 201
        _withdraw(client, member, member_headers, response.json()["application_id"])
    third = _submit(client, member, submission_body, member_headers)
    assert third.status_code == 201


def test_fourth_submission_inside_window_returns_429(
    client, member, submission_body, member_headers
):
    for _ in range(3):
        response = _submit(client, member, submission_body, member_headers)
        assert response.status_code == 201
        _withdraw(client, member, member_headers, response.json()["application_id"])
    fourth = _submit(client, member, submission_body, member_headers)
    assert fourth.status_code == 429
    assert fourth.json()["error"]["code"] == "RATE_LIMITED"


def test_rate_limited_response_carries_retry_after(
    client, member, submission_body, member_headers
):
    for _ in range(3):
        response = _submit(client, member, submission_body, member_headers)
        _withdraw(client, member, member_headers, response.json()["application_id"])
    fourth = _submit(client, member, submission_body, member_headers)
    assert fourth.status_code == 429
    assert "Retry-After" in fourth.headers
    assert int(fourth.headers["Retry-After"]) > 0


def test_submission_is_allowed_again_after_the_window_slides_out(
    client, member, submission_body, member_headers, clock
):
    for _ in range(3):
        response = _submit(client, member, submission_body, member_headers)
        _withdraw(client, member, member_headers, response.json()["application_id"])
    assert _submit(client, member, submission_body, member_headers).status_code == 429
    clock.advance(hours=24, seconds=1)
    after_window = _submit(client, member, submission_body, member_headers)
    assert after_window.status_code == 201


def test_rate_limit_counts_persisted_attempt_rows(
    client, member, submission_body, member_headers, db_session
):
    for _ in range(3):
        response = _submit(client, member, submission_body, member_headers)
        _withdraw(client, member, member_headers, response.json()["application_id"])
    count = db_session.execute(
        select(func.count(SubmissionAttempt.id)).where(
            SubmissionAttempt.mini_user_id == member.id)
    ).scalar_one()
    assert count == 3


def test_rate_limit_window_is_rolling_not_calendar_day(
    client, member, submission_body, member_headers, clock
):
    response = _submit(client, member, submission_body, member_headers)
    assert response.status_code == 201
    _withdraw(client, member, member_headers, response.json()["application_id"])
    clock.advance(hours=23, minutes=59)
    second = _submit(client, member, submission_body, member_headers)
    assert second.status_code == 201
    _withdraw(client, member, member_headers, second.json()["application_id"])
    clock.advance(hours=23, minutes=59)
    third = _submit(client, member, submission_body, member_headers)
    assert third.status_code == 201


def test_rate_limit_is_per_member(
    client, make_member, submission_body, member_headers
):
    first_member = make_member()
    second_member = make_member()
    for _ in range(3):
        response = _submit(client, first_member, submission_body, member_headers)
        _withdraw(client, first_member, member_headers, response.json()["application_id"])
    assert _submit(
        client, first_member, submission_body, member_headers).status_code == 429
    assert _submit(
        client, second_member, submission_body, member_headers).status_code == 201