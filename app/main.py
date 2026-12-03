"""FastAPI application factory.

The settings are loaded from the environment at start-up.  A missing variable
raises ConfigError and the process aborts; there is no default value anywhere.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from app.api import router
from app.clock import Clock, SystemClock
from app.config import Settings, load_settings
from app.db import build_engine, build_session_factory
from app.errors import DomainError


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    """Build the ASGI application.

    Parameters
    ----------
    settings:
        Already loaded settings.  When omitted they are read from the
        environment and a missing variable aborts the start-up.
    clock:
        Time source, replaced by a frozen clock in the test-suite.
    session_factory:
        Pre-built session factory; when omitted one is created from the
        configured database URL.
    """
    resolved = settings or load_settings()
    engine = build_engine(resolved.database_url)
    factory = session_factory or build_session_factory(engine)

    app = FastAPI(
        title="Member mini program authentication service",
        version="1.0.0",
        description="Enterprise certification application endpoints of ticket 2106.",
    )
    app.state.settings = resolved
    app.state.clock = clock or SystemClock()
    app.state.session_factory = factory
    app.state.engine = engine

    @app.exception_handler(DomainError)
    async def _domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_payload(),
            headers=exc.headers or None,
        )

    app.include_router(router)
    return app
