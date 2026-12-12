"""Provider-neutral diagnostic contract.

This module deliberately contains no vendor imports. A provider adapter
implements :class:`BrowserProvider` and returns :class:`ProbeResult` values
that the API can normalize without knowing the underlying transport.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, AsyncContextManager, Protocol

if TYPE_CHECKING:
    from ..automation.contract import BrowserSession

# Fixed, benign target for the local diagnostic. The public API never accepts
# an arbitrary URL.
PROBE_TARGET_URL = "https://example.com/"


class ProbeOutcome(str, Enum):
    """Normalized probe outcomes across all providers."""

    SUCCESS = "success"
    CONFIGURATION_ERROR = "configuration_error"
    AUTHENTICATION_ERROR = "authentication_error"
    CONNECTION_ERROR = "connection_error"
    NAVIGATION_ERROR = "navigation_error"
    TIMEOUT = "timeout"
    CLEANUP_ERROR = "cleanup_error"
    PROVIDER_ERROR = "provider_error"


class CleanupOutcome(str, Enum):
    """What happened to the remote session during cleanup."""

    NOT_REQUIRED = "not_required"
    COMPLETED = "completed"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProbeResult:
    """Sanitized, provider-neutral diagnostic result."""

    provider: str
    outcome: ProbeOutcome
    cleanup: CleanupOutcome
    page_title: str | None = None
    http_status: int | None = None
    error_code: str | None = None
    error_message: str | None = None


class BrowserProvider(Protocol):
    """Minimal provider interface used by the diagnostic API."""

    name: str

    def is_ready(self) -> bool:
        """Return local readiness without making any remote call.

        True means the adapter is available and its required local
        configuration is present and valid. It is not proof of remote
        connectivity or credential acceptance.
        """

    def config_error(self) -> str | None:
        """Return a sanitized local configuration problem, or ``None``."""

    def open_session(self) -> AsyncContextManager[BrowserSession]:
        """Open one provider-owned browser session and clean it up on exit."""

    async def probe(self) -> ProbeResult:
        """Run the fixed benign probe and release any acquired resources."""
