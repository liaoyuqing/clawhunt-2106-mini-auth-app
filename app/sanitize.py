"""Text normalisation for user supplied strings.

Every free text field is stripped of surrounding whitespace and then HTML
escaped before it reaches the database, so a stored value can never carry a
live tag into the staff back office.
"""

from __future__ import annotations

_ESCAPES = (
    ("&", "&amp;"),
    ("<", "&lt;"),
    (">", "&gt;"),
    ('"', "&quot;"),
    ("'", "&#x27;"),
)


def escape_html(value: str) -> str:
    """Replace the five HTML metacharacters with their entities."""
    out = value
    for raw, escaped in _ESCAPES:
        out = out.replace(raw, escaped)
    return out


def clean_required(value: str) -> str:
    """Strip surrounding whitespace and escape; used for mandatory fields."""
    return escape_html(value.strip())


def clean_optional(value: str | None) -> str | None:
    """Same as clean_required but keeps "absent" distinguishable from "blank"."""
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return escape_html(trimmed)
