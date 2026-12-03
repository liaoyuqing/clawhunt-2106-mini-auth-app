"""Pydantic request and response models.

The request model enforces the field lengths from the requirement.  Stripping
happens before the length check so a padded value is measured after trimming.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SubmitApplicationRequest(BaseModel):
    """Body of POST /api/mini/auth/applications."""

    model_config = ConfigDict(str_strip_whitespace=False)

    real_name: str = Field(min_length=2, max_length=20)
    enterprise_name: str = Field(min_length=2, max_length=50)
    position: str | None = Field(default=None, max_length=20)
    proof_file_ids: list[uuid.UUID] = Field(min_length=1, max_length=3)
    remark: str | None = Field(default=None, max_length=200)

    @field_validator("real_name", "enterprise_name", mode="before")
    @classmethod
    def _strip_required(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("position", "remark", mode="before")
    @classmethod
    def _strip_optional(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed or None
        return value

    @field_validator("proof_file_ids")
    @classmethod
    def _unique_files(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(value)) != len(value):
            raise ValueError("proof_file_ids must not repeat the same file")
        return value


class DecisionRequest(BaseModel):
    """Body of POST /api/mini/auth/applications/{id}/decide."""

    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=200)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed or None
        return value


class ApplicationResponse(BaseModel):
    """Representation of one authentication application."""

    application_id: uuid.UUID
    mini_user_id: uuid.UUID
    status: str
    auth_status: str
    real_name: str
    enterprise_name: str
    position: str | None = None
    remark: str | None = None
    proof_file_ids: list[uuid.UUID] = Field(default_factory=list)
    rejection_reason: str | None = None
    submitted_at: datetime
    decided_at: datetime | None = None
    withdrawn_at: datetime | None = None


class WithdrawResponse(BaseModel):
    """Result of a withdrawal."""

    application_id: uuid.UUID
    status: str
    auth_status: str
    restored_auth_status: str
    withdrawn_at: datetime


class ErrorResponse(BaseModel):
    """Uniform error envelope."""

    error: dict
