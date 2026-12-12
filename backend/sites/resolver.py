"""Offline website URL resolution.

The resolver never fetches or navigates a URL. It performs strict matching
against the approved site URL and returns a row-safe resolution result.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlsplit, urlunsplit

from .texas_board import (
    TEXAS_BOARD_APPROVED_URL,
    TEXAS_BOARD_HOST,
    TEXAS_BOARD_PATH,
    TEXAS_BOARD_WEBSITE_ID,
)

_TEXAS_BOARD_ACCEPTED_PATHS = frozenset(
    {TEXAS_BOARD_PATH, f"{TEXAS_BOARD_PATH}/"}
)


class WebsiteResolutionStatus(str, Enum):
    RESOLVED = "RESOLVED"
    MISSING = "MISSING"
    INVALID = "INVALID"
    UNSUPPORTED = "UNSUPPORTED"


class WebsiteResolutionCode(str, Enum):
    MISSING_WEBSITE_URL = "missing_website_url"
    INVALID_WEBSITE_URL = "invalid_website_url"
    UNSUPPORTED_SITE = "unsupported_site"


@dataclass(frozen=True)
class WebsiteResolution:
    """Result of resolving one row's website URL."""

    source_url: str
    status: WebsiteResolutionStatus
    website_id: str | None = None
    normalized_url: str | None = None
    error_code: WebsiteResolutionCode | None = None
    error_message: str | None = None


def _safe_display_url(value: str) -> str:
    """Return a display-safe URL, stripping credentials where present."""
    text = value.strip()
    if not text:
        return ""
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in text):
        return ""
    if "\\" in text:
        return ""

    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ""

    if not parts.hostname:
        return ""

    host = parts.hostname
    if port is not None:
        host = f"{host}:{port}"
    # Never echo userinfo, query strings or fragments into row output.
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _missing(source_url: str) -> WebsiteResolution:
    return WebsiteResolution(
        source_url=source_url,
        status=WebsiteResolutionStatus.MISSING,
        error_code=WebsiteResolutionCode.MISSING_WEBSITE_URL,
        error_message="Website URL is required.",
    )


def _invalid(source_url: str) -> WebsiteResolution:
    return WebsiteResolution(
        source_url=source_url,
        status=WebsiteResolutionStatus.INVALID,
        error_code=WebsiteResolutionCode.INVALID_WEBSITE_URL,
        error_message="Website URL is malformed or unsafe.",
    )


def _unsupported(source_url: str) -> WebsiteResolution:
    return WebsiteResolution(
        source_url=source_url,
        status=WebsiteResolutionStatus.UNSUPPORTED,
        error_code=WebsiteResolutionCode.UNSUPPORTED_SITE,
        error_message="Website URL does not resolve to a supported licensing site.",
    )


def resolve_website(raw_url: str) -> WebsiteResolution:
    """Resolve a row URL against the approved offline site allowlist.

    The approved Texas URL is accepted with or without one trailing slash.
    Scheme and host case are normalized, surrounding whitespace is trimmed,
    and both accepted forms normalize to the canonical URL without a trailing
    slash. Additional slash variants, explicit ports, queries, fragments,
    arbitrary paths, lookalike hosts, HTTP downgrades and userinfo are not
    treated as Texas.
    """
    text = (raw_url or "").strip()
    source_url = _safe_display_url(text)
    if not text:
        return _missing(source_url)

    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in text):
        return _invalid(source_url)
    if "\\" in text:
        return _invalid(source_url)

    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return _invalid(source_url)

    if parts.scheme.lower() != "https":
        return _invalid(source_url)
    if not parts.netloc or not parts.hostname:
        return _invalid(source_url)
    if parts.username is not None or parts.password is not None:
        return _invalid(source_url)
    if parts.netloc.endswith(":"):
        return _invalid(source_url)

    if (
        parts.hostname.lower() == TEXAS_BOARD_HOST
        and parts.path in _TEXAS_BOARD_ACCEPTED_PATHS
        and port is None
        and not parts.query
        and not parts.fragment
    ):
        return WebsiteResolution(
            source_url=source_url,
            status=WebsiteResolutionStatus.RESOLVED,
            website_id=TEXAS_BOARD_WEBSITE_ID,
            normalized_url=TEXAS_BOARD_APPROVED_URL,
        )

    return _unsupported(source_url)
