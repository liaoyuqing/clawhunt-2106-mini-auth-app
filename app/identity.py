"""Request identity: HMAC signed agent token plus tenant headers.

The mini program calls the API with three headers:

* X-Agent-Token - "agent_id|role|ts|sig" (four parts) or
  "agent_id|role|ts|mini_user_id|sig" (five parts).  The signature is
  HMAC_SHA256(IDENTITY_SIGNING_KEY, "agent_id|role|ts") over the pipe joined
  canonical string; the five part form signs the member id as well so a member
  cannot act on behalf of another member.
* X-Org-Id and X-Site-Id - tenant context, mandatory UUIDs.

The signing key is read from the environment only.  A missing key raises
ConfigError at start-up, so the process never starts with a weak key.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

MAX_CLOCK_SKEW_SECONDS = 300
TOKEN_HEADER = "X-Agent-Token"
ORG_HEADER = "X-Org-Id"
SITE_HEADER = "X-Site-Id"

ROLE_MEMBER = "member"
ROLE_STAFF = "staff"
ROLE_ADMIN = "admin"
STAFF_ROLES = (ROLE_STAFF, ROLE_ADMIN)


class IdentityError(Exception):
    """Raised when the signed identity cannot be trusted."""

    def __init__(self, code: str, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class Principal:
    """Verified caller."""

    agent_id: str
    role: str
    org_id: uuid.UUID
    site_id: uuid.UUID
    mini_user_id: uuid.UUID | None = None


def canonical_payload(
    agent_id: str, role: str, ts: str, mini_user_id: uuid.UUID | None = None
) -> str:
    """Build the exact string that gets signed."""
    parts = [agent_id, role, ts]
    if mini_user_id is not None:
        parts.append(str(mini_user_id))
    return "|".join(parts)


def sign_token(
    key: bytes,
    agent_id: str,
    role: str,
    ts: str,
    mini_user_id: uuid.UUID | None = None,
) -> str:
    """Produce a complete X-Agent-Token value."""
    payload = canonical_payload(agent_id, role, ts, mini_user_id)
    signature = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if mini_user_id is None:
        return "|".join([agent_id, role, ts, signature])
    return "|".join([agent_id, role, ts, str(mini_user_id), signature])


def parse_token(
    token: str, key: bytes, now: datetime
) -> tuple[str, str, uuid.UUID | None]:
    """Validate the signed token and return agent id, role and member id."""
    if not token or not token.strip():
        raise IdentityError("AGENT_TOKEN_MISSING", "X-Agent-Token header is required")
    parts = token.strip().split("|")
    if len(parts) == 4:
        agent_id, role, ts, signature = parts
        mini_user_id = None
    elif len(parts) == 5:
        agent_id, role, ts, raw_uid, signature = parts
        try:
            mini_user_id = uuid.UUID(raw_uid)
        except ValueError as exc:
            raise IdentityError(
                "AGENT_TOKEN_INVALID", "agent token carries a malformed member id"
            ) from exc
    else:
        raise IdentityError(
            "AGENT_TOKEN_INVALID", "agent token must have 4 or 5 pipe separated parts"
        )
    try:
        ts_value = int(ts)
    except ValueError as exc:
        raise IdentityError(
            "AGENT_TOKEN_INVALID", "agent token timestamp is not an integer"
        ) from exc
    reference = (
        now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    )
    skew = abs(
        (reference - datetime.fromtimestamp(ts_value, tz=timezone.utc)).total_seconds()
    )
    if skew > MAX_CLOCK_SKEW_SECONDS:
        raise IdentityError(
            "AGENT_TOKEN_EXPIRED", "agent token timestamp is outside the allowed window"
        )
    expected = hmac.new(
        key,
        canonical_payload(agent_id, role, ts, mini_user_id).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise IdentityError("AGENT_TOKEN_INVALID", "agent token signature mismatch")
    return agent_id, role, mini_user_id


def parse_tenant(
    org_raw: str | None, site_raw: str | None
) -> tuple[uuid.UUID, uuid.UUID]:
    """Parse the mandatory tenant headers."""
    missing = [
        name
        for name, value in (("X-Org-Id", org_raw), ("X-Site-Id", site_raw))
        if not (value or "").strip()
    ]
    if missing:
        raise IdentityError(
            "TENANT_CONTEXT_MISSING",
            "missing tenant header(s): " + ", ".join(missing),
            status_code=422,
        )
    try:
        org_id = uuid.UUID(org_raw.strip())
        site_id = uuid.UUID(site_raw.strip())
    except (ValueError, AttributeError) as exc:
        raise IdentityError(
            "TENANT_CONTEXT_INVALID",
            "tenant headers must be UUID values",
            status_code=422,
        ) from exc
    return org_id, site_id
