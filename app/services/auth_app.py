"""Business logic of the member authentication application flow.

State machine (also documented in README):

    none --submit--> submitted
    submitted --approve--> approved
    submitted --reject--> rejected
    rejected --submit--> submitted        (re-submission after a rejection)
    submitted --withdraw--> withdrawn     (auth_status falls back to the value
                                           captured in status_before_submit)

Every write happens inside one transaction: the application row, the submission
attempt row (rolling 24 hour window), the outbox event and the auth_status
update on mini_users are committed together or not at all.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clock import Clock
from app.errors import DomainError
from app.models import (
    AuthApplication,
    MiniUser,
    OutboxEvent,
    PlatformFile,
    SubmissionAttempt,
)
from app.policy import (
    ALLOWED_PROOF_CONTENT_TYPES,
    AUTH_PENDING,
    AUTH_REJECTED,
    AUTH_UNVERIFIED,
    AUTH_VERIFIED,
    MAX_PROOF_FILE_BYTES,
    RATE_LIMIT_MAX_ATTEMPTS,
    RATE_LIMIT_WINDOW_HOURS,
    STATUS_APPROVED,
    STATUS_REJECTED,
    STATUS_SUBMITTED,
    STATUS_WITHDRAWN,
    TOPIC_DECIDED,
    TOPIC_SUBMITTED,
)
from app.sanitize import clean_optional, clean_required
from app.schemas import DecisionRequest, SubmitApplicationRequest

TOPIC_WITHDRAWN = "member_auth.withdrawn"


class AuthApplicationService:
    """All rules of ticket 2106 for one tenant context."""

    def __init__(
        self,
        session: Session,
        clock: Clock,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
    ) -> None:
        self.session = session
        self.clock = clock
        self.org_id = org_id
        self.site_id = site_id

    # ------------------------------------------------------------------
    # lookups
    # ------------------------------------------------------------------
    def _load_member(self, mini_user_id: uuid.UUID) -> MiniUser:
        stmt = select(MiniUser).where(
            MiniUser.id == mini_user_id,
            MiniUser.org_id == self.org_id,
            MiniUser.site_id == self.site_id,
            MiniUser.deleted_at.is_(None),
        )
        member = self.session.execute(stmt).scalar_one_or_none()
        if member is None:
            raise DomainError(
                404, "MEMBER_NOT_FOUND", "member account does not exist in this tenant"
            )
        return member

    def _load_application(
        self, application_id: uuid.UUID, mini_user_id: uuid.UUID | None
    ) -> AuthApplication:
        stmt = select(AuthApplication).where(
            AuthApplication.id == application_id,
            AuthApplication.org_id == self.org_id,
            AuthApplication.site_id == self.site_id,
            AuthApplication.deleted_at.is_(None),
        )
        if mini_user_id is not None:
            stmt = stmt.where(AuthApplication.mini_user_id == mini_user_id)
        row = self.session.execute(stmt).scalar_one_or_none()
        if row is None:
            raise DomainError(
                404, "APPLICATION_NOT_FOUND", "authentication application not found"
            )
        return row

    def _pending_application(self, mini_user_id: uuid.UUID) -> AuthApplication | None:
        stmt = (
            select(AuthApplication)
            .where(
                AuthApplication.mini_user_id == mini_user_id,
                AuthApplication.org_id == self.org_id,
                AuthApplication.site_id == self.site_id,
                AuthApplication.status == STATUS_SUBMITTED,
                AuthApplication.deleted_at.is_(None),
            )
            .order_by(AuthApplication.submitted_at.desc())
            .limit(1)
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def _window_attempts(
        self, mini_user_id: uuid.UUID, now: datetime
    ) -> list[datetime]:
        window_start = now - timedelta(hours=RATE_LIMIT_WINDOW_HOURS)
        stmt = (
            select(SubmissionAttempt.attempted_at)
            .where(
                SubmissionAttempt.mini_user_id == mini_user_id,
                SubmissionAttempt.org_id == self.org_id,
                SubmissionAttempt.site_id == self.site_id,
                SubmissionAttempt.deleted_at.is_(None),
                SubmissionAttempt.attempted_at > window_start,
            )
            .order_by(SubmissionAttempt.attempted_at.asc())
        )
        return list(self.session.execute(stmt).scalars())

    # ------------------------------------------------------------------
    # proof material
    # ------------------------------------------------------------------
    def _validate_proof_files(
        self, mini_user_id: uuid.UUID, file_ids: list[uuid.UUID]
    ) -> list[PlatformFile]:
        stmt = select(PlatformFile).where(
            PlatformFile.id.in_(file_ids),
            PlatformFile.org_id == self.org_id,
            PlatformFile.site_id == self.site_id,
            PlatformFile.deleted_at.is_(None),
        )
        files = list(self.session.execute(stmt).scalars())
        found = {row.id for row in files}
        for file_id in file_ids:
            if file_id not in found:
                raise DomainError(
                    404, "PROOF_FILE_NOT_FOUND", "proof file does not exist in this tenant"
                )
        for row in files:
            if row.owner_mini_user_id != mini_user_id:
                raise DomainError(
                    403,
                    "PROOF_FILE_FORBIDDEN",
                    "proof file belongs to another member",
                )
            if row.content_type not in ALLOWED_PROOF_CONTENT_TYPES:
                raise DomainError(
                    422,
                    "PROOF_FILE_TYPE_INVALID",
                    "proof file must be a jpg or png image",
                )
            if row.size_bytes > MAX_PROOF_FILE_BYTES:
                raise DomainError(
                    422, "PROOF_FILE_TOO_LARGE", "proof file must not exceed 5MB"
                )
        order = {file_id: index for index, file_id in enumerate(file_ids)}
        return sorted(files, key=lambda row: order[row.id])

    # ------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------
    def submit(
        self, mini_user_id: uuid.UUID, payload: SubmitApplicationRequest
    ) -> AuthApplication:
        """Create an authentication application (HTTP 201 on success)."""
        now = self.clock.now()
        member = self._load_member(mini_user_id)

        if member.auth_status == AUTH_VERIFIED:
            raise DomainError(
                409,
                "ALREADY_VERIFIED",
                "member is already verified and cannot apply again",
            )

        if self._pending_application(mini_user_id) is not None:
            raise DomainError(
                409,
                "APPLICATION_PENDING",
                "an application is already under review",
            )

        attempts = self._window_attempts(mini_user_id, now)
        if len(attempts) >= RATE_LIMIT_MAX_ATTEMPTS:
            oldest = attempts[0]
            free_at = oldest + timedelta(hours=RATE_LIMIT_WINDOW_HOURS)
            retry_after = max(1, math.ceil((free_at - now).total_seconds()))
            raise DomainError(
                429,
                "RATE_LIMITED",
                "at most 3 submissions are allowed within 24 hours",
                headers={"Retry-After": str(retry_after)},
                extra={"retry_after_seconds": retry_after},
            )

        # Ownership and file type are validated before anything is written.
        files = self._validate_proof_files(mini_user_id, payload.proof_file_ids)

        previous_auth_status = member.auth_status
        application = AuthApplication(
            id=uuid.uuid4(),
            org_id=self.org_id,
            site_id=self.site_id,
            mini_user_id=mini_user_id,
            real_name=clean_required(payload.real_name),
            enterprise_name=clean_required(payload.enterprise_name),
            position=clean_optional(payload.position),
            remark=clean_optional(payload.remark),
            proof_file_ids=[str(row.id) for row in files],
            status=STATUS_SUBMITTED,
            status_before_submit=previous_auth_status,
            submitted_at=now,
            created_by=mini_user_id,
            updated_at=now,
        )
        self.session.add(application)

        self.session.add(
            SubmissionAttempt(
                id=uuid.uuid4(),
                org_id=self.org_id,
                site_id=self.site_id,
                mini_user_id=mini_user_id,
                application_id=application.id,
                attempted_at=now,
                created_by=mini_user_id,
                updated_at=now,
            )
        )

        self.session.add(
            OutboxEvent(
                id=uuid.uuid4(),
                org_id=self.org_id,
                site_id=self.site_id,
                topic=TOPIC_SUBMITTED,
                payload={
                    "application_id": str(application.id),
                    "mini_user_id": str(mini_user_id),
                    "org_id": str(self.org_id),
                    "site_id": str(self.site_id),
                    "enterprise_name": application.enterprise_name,
                    "submitted_at": now.isoformat(),
                },
                occurred_at=now,
                created_by=mini_user_id,
                updated_at=now,
            )
        )

        member.auth_status = AUTH_PENDING
        member.updated_at = now
        self.session.flush()
        return application

    def current_application(self, mini_user_id: uuid.UUID) -> AuthApplication:
        stmt = (
            select(AuthApplication)
            .where(
                AuthApplication.mini_user_id == mini_user_id,
                AuthApplication.org_id == self.org_id,
                AuthApplication.site_id == self.site_id,
                AuthApplication.deleted_at.is_(None),
            )
            .order_by(
                AuthApplication.submitted_at.desc(),
                AuthApplication.created_at.desc(),
            )
            .limit(1)
        )
        row = self.session.execute(stmt).scalar_one_or_none()
        if row is None:
            raise DomainError(
                404, "APPLICATION_NOT_FOUND", "member has no authentication application"
            )
        return row

    def withdraw(
        self, mini_user_id: uuid.UUID, application_id: uuid.UUID
    ) -> AuthApplication:
        """Withdraw a submitted application and roll auth_status back."""
        now = self.clock.now()
        application = self._load_application(application_id, mini_user_id)
        if application.status != STATUS_SUBMITTED:
            raise DomainError(
                409,
                "INVALID_STATE",
                "only an application in submitted state can be withdrawn",
            )
        member = self._load_member(mini_user_id)

        restored = application.status_before_submit
        if restored not in (AUTH_UNVERIFIED, AUTH_REJECTED):
            restored = AUTH_UNVERIFIED

        application.status = STATUS_WITHDRAWN
        application.withdrawn_at = now
        application.updated_at = now

        member.auth_status = restored
        member.updated_at = now

        self.session.add(
            OutboxEvent(
                id=uuid.uuid4(),
                org_id=self.org_id,
                site_id=self.site_id,
                topic=TOPIC_WITHDRAWN,
                payload={
                    "application_id": str(application.id),
                    "mini_user_id": str(mini_user_id),
                    "restored_auth_status": restored,
                    "withdrawn_at": now.isoformat(),
                },
                occurred_at=now,
                created_by=mini_user_id,
                updated_at=now,
            )
        )
        self.session.flush()
        return application

    def decide(
        self, application_id: uuid.UUID, payload: DecisionRequest
    ) -> AuthApplication:
        """Staff decision on an application (approve or reject)."""
        now = self.clock.now()
        application = self._load_application(application_id, None)
        if application.status != STATUS_SUBMITTED:
            raise DomainError(
                409,
                "INVALID_STATE",
                "only an application in submitted state can be decided",
            )
        if payload.decision == "reject" and not payload.reason:
            raise DomainError(
                422, "REJECTION_REASON_REQUIRED", "a rejection needs a reason"
            )
        member = self._load_member(application.mini_user_id)

        if payload.decision == "approve":
            application.status = STATUS_APPROVED
            application.rejection_reason = None
            member.auth_status = AUTH_VERIFIED
        else:
            application.status = STATUS_REJECTED
            application.rejection_reason = clean_required(payload.reason)
            member.auth_status = AUTH_REJECTED
        application.decided_at = now
        application.updated_at = now
        member.updated_at = now

        self.session.add(
            OutboxEvent(
                id=uuid.uuid4(),
                org_id=self.org_id,
                site_id=self.site_id,
                topic=TOPIC_DECIDED,
                payload={
                    "application_id": str(application.id),
                    "mini_user_id": str(application.mini_user_id),
                    "decision": payload.decision,
                    "decided_at": now.isoformat(),
                },
                occurred_at=now,
                created_by=application.mini_user_id,
                updated_at=now,
            )
        )
        self.session.flush()
        return application
