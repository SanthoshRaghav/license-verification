"""Minimal internal contract for Browserless methods.

This module contains no transport or vendor imports. The outer Browserless
adapter normalizes these results into the provider-neutral ``ProbeResult``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, AsyncContextManager, Protocol

from ..contract import CleanupOutcome, ProbeOutcome

if TYPE_CHECKING:
    from ...automation.contract import BrowserSession


@dataclass(frozen=True)
class MethodProbeResult:
    """Result of one Browserless method probe."""

    outcome: ProbeOutcome
    cleanup: CleanupOutcome
    page_title: str | None = None
    http_status: int | None = None
    error_code: str | None = None
    error_message: str | None = None


class BrowserlessMethod(Protocol):
    """One selectable Browserless transport/method."""

    def open_session(self) -> AsyncContextManager[BrowserSession]:
        """Open one method-owned browser session and clean it up on exit."""

    async def probe(self) -> MethodProbeResult:
        """Run the fixed diagnostic and release method-specific resources."""
