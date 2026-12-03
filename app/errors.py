"""Domain errors carrying a stable machine code.

The mini program branches on the code, never on the human readable message.
"""

from __future__ import annotations

from typing import Any, Mapping


class DomainError(Exception):
    """Business rule violation translated into an HTTP response."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = dict(headers or {})
        self.extra = dict(extra or {})

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": {"code": self.code, "message": self.message}
        }
        if self.extra:
            payload["error"]["detail"] = self.extra
        return payload
