"""Business rules of ticket 2106 as constants.

They are product rules taken from the requirement text, not deployment
configuration, therefore they live in code and not in the environment.
"""

from __future__ import annotations

# Application state machine.
STATUS_SUBMITTED = "submitted"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_WITHDRAWN = "withdrawn"

# mini_users.auth_status values.
AUTH_UNVERIFIED = "unverified"
AUTH_PENDING = "pending"
AUTH_VERIFIED = "verified"
AUTH_REJECTED = "rejected"

# Outbox topics.
TOPIC_SUBMITTED = "member_auth.submitted"
TOPIC_DECIDED = "member_auth.decided"

# Rolling submission window: at most three submissions per mini user.
RATE_LIMIT_WINDOW_HOURS = 24
RATE_LIMIT_MAX_ATTEMPTS = 3

# Proof material rules (platform file service).
ALLOWED_PROOF_CONTENT_TYPES = ("image/jpeg", "image/png")
MAX_PROOF_FILE_BYTES = 5 * 1024 * 1024
MIN_PROOF_FILE_COUNT = 1
MAX_PROOF_FILE_COUNT = 3
