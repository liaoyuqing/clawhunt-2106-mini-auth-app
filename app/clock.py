"""One injectable clock for the whole service.

The 24 hour submission window is a rolling window over persisted rows, but the
tests still need to travel in time to prove the window slides.  Everything that
needs "now" asks the clock instead of calling datetime.now() directly.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Protocol


class Clock(Protocol):
    """Minimal time source contract."""

    def now(self) -> datetime:
        ...


class SystemClock:
    """Wall clock time source used by the running service."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class FrozenClock:
    """Deterministic clock used by the test-suite."""

    def __init__(self, moment: datetime) -> None:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        self._moment = moment.astimezone(timezone.utc)

    def now(self) -> datetime:
        return self._moment

    def advance(self, **delta: float) -> None:
        """Move the frozen moment forward (or backward with negative values)."""
        self._moment = self._moment + timedelta(**delta)
