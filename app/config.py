"""Configuration is loaded from the process environment only.

Every value is mandatory.  A missing or malformed variable raises ConfigError so
the process refuses to start instead of silently falling back to a default.
No credential is ever stored inside this repository.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


class ConfigError(RuntimeError):
    """Raised when a mandatory environment variable is missing or malformed."""


@dataclass(frozen=True)
class Settings:
    """Runtime configuration, entirely environment sourced."""

    database_url: str
    identity_signing_key: bytes


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    required = ("DATABASE_URL", "IDENTITY_SIGNING_KEY")
    missing = [name for name in required if not (source.get(name) or "").strip()]
    if missing:
        raise ConfigError(
            "missing environment variable(s): " + ", ".join(missing)
        )
    database_url = source["DATABASE_URL"].strip()
    scheme = database_url.split("://", 1)[0]
    if scheme not in ("postgresql", "postgresql+psycopg"):
        raise ConfigError("DATABASE_URL must be a PostgreSQL connection URL")
    key = source["IDENTITY_SIGNING_KEY"].strip().encode("utf-8")
    if len(key) < 16:
        raise ConfigError("IDENTITY_SIGNING_KEY must be at least 16 characters")
    return Settings(database_url=database_url, identity_signing_key=key)
