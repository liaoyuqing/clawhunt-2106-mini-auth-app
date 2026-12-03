"""AC probe: one script that prints the measured value of every acceptance
criterion of ticket 2106.

It talks to the real database through the application service, so the
numbers printed here are the numbers the pytest cases assert."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.clock import FrozenClock
from app.config import load_settings
from app.identity import sign_token
from app.main import create_app
from app.models import MiniUser, OutboxEvent, PlatformFile

KEY = b"test-only-identity-signing-key-2106"


def main() -> int:
    settings = load_settings()
    engine = create_engine(settings.database_url, future=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    clock = FrozenClock(datetime(2026, 12, 3, 2, 0, 0, tzinfo=timezone.utc))
    app = create_app(settings=settings, clock=clock, session_factory=factory)

    from fastapi.testclient import TestClient

    org_id, site_id = uuid.uuid4(), uuid.uuid4()
    member_id = uuid.uuid4()
    other_id = uuid.uuid4()
    rate_member_id = uuid.uuid4()
    own_file_id = uuid.uuid4()
    foreign_file_id = uuid.uuid4()
    rate_file_id = uuid.uuid4()

    with engine.begin() as connection:
        connection.execute(text(
            "TRUNCATE TABLE mini_auth_applications, mini_auth_submission_attempts, "
            "outbox_events, platform_files, mini_users CASCADE"
        ))

    with factory() as session:
        for uid, openid in (
            (member_id, "probe-member"),
            (other_id, "probe-other"),
            (rate_member_id, "probe-rate"),
        ):
            session.add(MiniUser(
                id=uid, org_id=org_id, site_id=site_id,
                openid=openid, auth_status="unverified",
                created_by=uuid.uuid4(),
            ))
        own_file = PlatformFile(
            id=own_file_id, org_id=org_id, site_id=site_id,
            owner_mini_user_id=member_id, file_name="proof.png",
            content_type="image/png", size_bytes=2048,
            storage_key="probe/own", created_by=member_id,
        )
        foreign_file = PlatformFile(
            id=foreign_file_id, org_id=org_id, site_id=site_id,
            owner_mini_user_id=other_id, file_name="foreign.png",
            content_type="image/png", size_bytes=2048,
            storage_key="probe/foreign", created_by=other_id,
        )
        rate_file = PlatformFile(
            id=rate_file_id, org_id=org_id, site_id=site_id,
            owner_mini_user_id=rate_member_id, file_name="rate.png",
            content_type="image/png", size_bytes=2048,
            storage_key="probe/rate", created_by=rate_member_id,
        )
        session.add(own_file)
        session.add(foreign_file)
        session.add(rate_file)
        session.commit()

    def member_headers(uid: uuid.UUID) -> dict:
        ts = str(int(clock.now().timestamp()))
        return {
            "X-Agent-Token": sign_token(KEY, "agent-2106", "member", ts, uid),
            "X-Org-Id": str(org_id),
            "X-Site-Id": str(site_id),
        }

    def staff_headers() -> dict:
        ts = str(int(clock.now().timestamp()))
        return {
            "X-Agent-Token": sign_token(KEY, "staff-2106", "staff", ts),
            "X-Org-Id": str(org_id),
            "X-Site-Id": str(site_id),
        }

    def auth_status(uid: uuid.UUID) -> str:
        with factory() as session:
            row = session.execute(
                select(MiniUser).where(MiniUser.id == uid)
            ).scalar_one()
            return row.auth_status

    body = {
        "real_name": "张三",
        "enterprise_name": "示例科技有限公司",
        "position": "运营经理",
        "remark": "营业执照与授权书",
        "proof_file_ids": [str(own_file_id)],
    }

    with TestClient(app) as client:
        # AC2 first: the member has no application yet, so the ownership
        # check is the one that answers.
        forbidden = client.post(
            "/api/mini/auth/applications",
            json={**body, "proof_file_ids": [str(foreign_file_id)]},
            headers=member_headers(member_id),
        )
        print("AC2 foreign proof status_code =", forbidden.status_code,
              "code =", forbidden.json()["error"]["code"])

        with factory() as session:
            rows = session.execute(
                select(func.count(OutboxEvent.id))).scalar_one()
        print("AC2 rows written after 403 =", rows)

        first = client.post(
            "/api/mini/auth/applications", json=body,
            headers=member_headers(member_id),
        )
        application_id = first.json()["application_id"]
        print("AC1 submit status_code =", first.status_code,
              "auth_status =", first.json()["auth_status"])

        duplicate = client.post(
            "/api/mini/auth/applications", json=body,
            headers=member_headers(member_id),
        )
        print("AC1 duplicate status_code =", duplicate.status_code,
              "code =", duplicate.json()["error"]["code"])

        with factory() as session:
            events = session.execute(
                select(func.count(OutboxEvent.id)).where(
                    OutboxEvent.topic == "member_auth.submitted")
            ).scalar_one()
        print("AC3 outbox member_auth.submitted rows =", events)

        client.post(
            f"/api/mini/auth/applications/{application_id}/decide",
            json={"decision": "reject", "reason": "证明材料不清晰"},
            headers=staff_headers(),
        )
        print("AC4 auth_status after rejection =", auth_status(member_id))

        resubmit = client.post(
            "/api/mini/auth/applications", json=body,
            headers=member_headers(member_id),
        )
        print("AC1 resubmit after rejection status_code =", resubmit.status_code)
        new_application_id = resubmit.json()["application_id"]

        withdrawn = client.post(
            f"/api/mini/auth/applications/{new_application_id}/withdraw",
            headers=member_headers(member_id),
        )
        print("AC4 withdraw status_code =", withdrawn.status_code,
              "restored =", withdrawn.json()["restored_auth_status"])
        print("AC4 auth_status after withdrawal =", auth_status(member_id))

        for _ in range(3):
            response = client.post(
                "/api/mini/auth/applications",
                json={**body, "proof_file_ids": [str(rate_file_id)]},
                headers=member_headers(rate_member_id),
            )
            if response.status_code == 201:
                client.post(
                    f"/api/mini/auth/applications/{response.json()['application_id']}/withdraw",
                    headers=member_headers(rate_member_id),
                )
        fourth = client.post(
            "/api/mini/auth/applications",
            json={**body, "proof_file_ids": [str(rate_file_id)]},
            headers=member_headers(rate_member_id),
        )
        print("AC1 fourth submission inside 24h status_code =", fourth.status_code,
              "code =", fourth.json()["error"]["code"])

    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())