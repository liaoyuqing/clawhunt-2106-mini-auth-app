"""Pure unit tests of the helper modules: no database needed."""

from __future__ import annotations

import pytest

from app.clock import FrozenClock
from app.config import ConfigError, load_settings
from app.errors import DomainError
from app.policy import RATE_LIMIT_MAX_ATTEMPTS, RATE_LIMIT_WINDOW_HOURS
from app.sanitize import clean_optional, clean_required, escape_html
from app.schemas import SubmitApplicationRequest


def test_load_settings_requires_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("IDENTITY_SIGNING_KEY", "a-key-that-is-long-enough")
    with pytest.raises(ConfigError):
        load_settings()


def test_load_settings_requires_signing_key(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    monkeypatch.delenv("IDENTITY_SIGNING_KEY", raising=False)
    with pytest.raises(ConfigError):
        load_settings()


def test_load_settings_has_no_default_for_missing_values(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    monkeypatch.delenv("IDENTITY_SIGNING_KEY", raising=False)
    with pytest.raises(ConfigError) as excinfo:
        load_settings()
    assert "IDENTITY_SIGNING_KEY" in str(excinfo.value)


def test_load_settings_reads_both_values_from_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    monkeypatch.setenv("IDENTITY_SIGNING_KEY", "a-key-that-is-long-enough")
    settings = load_settings()
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.identity_signing_key == b"a-key-that-is-long-enough"


def test_load_settings_rejects_a_short_signing_key(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    monkeypatch.setenv("IDENTITY_SIGNING_KEY", "short")
    with pytest.raises(ConfigError):
        load_settings()


def test_load_settings_rejects_a_non_postgres_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./local.db")
    monkeypatch.setenv("IDENTITY_SIGNING_KEY", "a-key-that-is-long-enough")
    with pytest.raises(ConfigError):
        load_settings()


def test_escape_html_covers_the_five_metacharacters():
    assert escape_html("<a href='x'>&") == "&lt;a href=&#x27;x&#x27;&gt;&amp;"


def test_clean_required_strips_and_escapes():
    assert clean_required("  <b>李四</b>  ") == "&lt;b&gt;李四&lt;/b&gt;"


def test_clean_optional_keeps_none_for_a_blank_value():
    assert clean_optional("   ") is None
    assert clean_optional(None) is None
    assert clean_optional(" 说明 ") == "说明"


def test_rate_limit_constants_match_the_requirement():
    assert RATE_LIMIT_MAX_ATTEMPTS == 3
    assert RATE_LIMIT_WINDOW_HOURS == 24


def test_request_model_strips_before_validating_the_length():
    payload = SubmitApplicationRequest(
        real_name="  李四  ",
        enterprise_name="  示例科技有限公司  ",
        proof_file_ids=["0f9a5a5e-6f6f-4a3f-9f3f-2b1c0d9e8f70"],
    )
    assert payload.real_name == "李四"
    assert payload.enterprise_name == "示例科技有限公司"


def test_request_model_rejects_a_repeated_proof_file():
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        SubmitApplicationRequest(
            real_name="李四",
            enterprise_name="示例科技有限公司",
            proof_file_ids=[
                "0f9a5a5e-6f6f-4a3f-9f3f-2b1c0d9e8f70",
                "0f9a5a5e-6f6f-4a3f-9f3f-2b1c0d9e8f70",
            ],
        )


def test_domain_error_payload_carries_the_machine_code():
    error = DomainError(409, "APPLICATION_PENDING", "already pending")
    payload = error.to_payload()
    assert payload["error"]["code"] == "APPLICATION_PENDING"
    assert payload["error"]["message"] == "already pending"


def test_frozen_clock_can_move_forward():
    from datetime import datetime, timezone

    clock = FrozenClock(datetime(2026, 12, 3, tzinfo=timezone.utc))
    start = clock.now()
    clock.advance(hours=2)
    assert (clock.now() - start).total_seconds() == 7200