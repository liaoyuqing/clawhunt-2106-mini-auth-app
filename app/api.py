"""HTTP layer of the member authentication endpoints.

Routes:

* POST /api/mini/auth/applications               submit an application
* GET  /api/mini/auth/applications/current       latest application of the caller
* POST /api/mini/auth/applications/{id}/withdraw withdraw a submitted application
* POST /api/mini/auth/applications/{id}/decide   staff decision (approve/reject)

Every route resolves the caller from the signed agent token and the tenant
headers, then delegates to the service.  The service raises DomainError; the
handler registered in app.main turns it into the JSON error envelope with the
machine code the mini program branches on.
"""

from __future__ import annotations

import uuid
from typing import Iterator

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.errors import DomainError
from app.identity import (
    IdentityError,
    ORG_HEADER,
    Principal,
    ROLE_MEMBER,
    SITE_HEADER,
    STAFF_ROLES,
    TOKEN_HEADER,
    parse_tenant,
    parse_token,
)
from app.models import MiniUser
from app.schemas import (
    ApplicationResponse,
    DecisionRequest,
    SubmitApplicationRequest,
    WithdrawResponse,
)
from app.services.auth_app import AuthApplicationService

router = APIRouter(prefix="/api/mini/auth/applications", tags=["mini-auth"])


def get_session(request: Request) -> Iterator[Session]:
    """One session per request, closed when the request ends."""
    factory: sessionmaker[Session] = request.app.state.session_factory
    session = factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_clock(request: Request) -> Clock:
    """Clock used by the service (swappable in the test-suite)."""
    return request.app.state.clock


def build_principal(
    request: Request,
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> Principal:
    """Verify the signed agent token and the tenant headers."""
    key = request.app.state.settings.identity_signing_key
    try:
        org_id, site_id = parse_tenant(
            request.headers.get(ORG_HEADER), request.headers.get(SITE_HEADER)
        )
        agent_id, role, mini_user_id = parse_token(
            request.headers.get(TOKEN_HEADER, ""), key, clock.now()
        )
    except IdentityError as exc:
        raise DomainError(exc.status_code, exc.code, exc.message) from exc
    return Principal(
        agent_id=agent_id,
        role=role,
        org_id=org_id,
        site_id=site_id,
        mini_user_id=mini_user_id,
    )


def _require_member(principal: Principal) -> uuid.UUID:
    if principal.role != ROLE_MEMBER or principal.mini_user_id is None:
        raise DomainError(
            403, "MEMBER_ROLE_REQUIRED", "this endpoint requires a member token"
        )
    return principal.mini_user_id


def _require_staff(principal: Principal) -> None:
    if principal.role not in STAFF_ROLES:
        raise DomainError(
            403, "STAFF_ROLE_REQUIRED", "this endpoint requires a staff token"
        )


def _service(
    session: Session, principal: Principal, clock: Clock
) -> AuthApplicationService:
    return AuthApplicationService(
        session=session,
        clock=clock,
        org_id=principal.org_id,
        site_id=principal.site_id,
    )


def _member_auth_status(session: Session, mini_user_id: uuid.UUID) -> str:
    member = session.execute(
        select(MiniUser).where(MiniUser.id == mini_user_id)
    ).scalar_one_or_none()
    return member.auth_status if member is not None else "unverified"


def _to_response(
    application, session: Session, auth_status: str
) -> ApplicationResponse:
    return ApplicationResponse(
        application_id=application.id,
        mini_user_id=application.mini_user_id,
        status=application.status,
        auth_status=auth_status,
        real_name=application.real_name,
        enterprise_name=application.enterprise_name,
        position=application.position,
        remark=application.remark,
        proof_file_ids=[uuid.UUID(value) for value in application.proof_file_ids],
        rejection_reason=application.rejection_reason,
        submitted_at=application.submitted_at,
        decided_at=application.decided_at,
        withdrawn_at=application.withdrawn_at,
    )


@router.post("", status_code=201)
def submit_application(
    payload: SubmitApplicationRequest,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(build_principal),
) -> ApplicationResponse:
    """Submit an enterprise certification application."""
    mini_user_id = _require_member(principal)
    service = _service(session, principal, request.app.state.clock)
    application = service.submit(mini_user_id, payload)
    session.commit()
    return _to_response(application, session, "pending")


@router.get("/current")
def current_application(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(build_principal),
) -> ApplicationResponse:
    """Return the most recent application of the calling member."""
    mini_user_id = _require_member(principal)
    service = _service(session, principal, request.app.state.clock)
    application = service.current_application(mini_user_id)
    return _to_response(
        application, session, _member_auth_status(session, mini_user_id)
    )


@router.post("/{application_id}/withdraw")
def withdraw_application(
    application_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(build_principal),
) -> WithdrawResponse:
    """Withdraw a submitted application; auth_status rolls back."""
    mini_user_id = _require_member(principal)
    service = _service(session, principal, request.app.state.clock)
    application = service.withdraw(mini_user_id, application_id)
    session.commit()
    return WithdrawResponse(
        application_id=application.id,
        status=application.status,
        auth_status=application.status_before_submit,
        restored_auth_status=application.status_before_submit,
        withdrawn_at=application.withdrawn_at,
    )


@router.post("/{application_id}/decide")
def decide_application(
    application_id: uuid.UUID,
    payload: DecisionRequest,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(build_principal),
) -> ApplicationResponse:
    """Staff decision on an application (approve or reject)."""
    _require_staff(principal)
    service = _service(session, principal, request.app.state.clock)
    application = service.decide(application_id, payload)
    session.commit()
    return _to_response(
        application, session, _member_auth_status(session, application.mini_user_id)
    )
