"""Provider-independent browser session contract.

Website handlers receive this interface and must not import Browserless,
Playwright or CDP-specific code.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..providers.contract import CleanupOutcome


class BrowserAutomationError(RuntimeError):
    """Sanitized browser automation failure safe for handler-level reporting."""

    def __init__(self, operation: str, code: str, message: str) -> None:
        super().__init__(message)
        self.operation = operation
        self.code = code
        self.message = message


@dataclass(frozen=True)
class NavigationResult:
    """Observed result of one page navigation."""

    requested_url: str
    final_url: str
    http_status: int | None


class BrowserSession(Protocol):
    """One provider-owned browser session shared across handler operations."""

    @property
    def cleanup_outcome(self) -> CleanupOutcome:
        """Remote browser closure status; local driver state is logged separately."""

    async def goto(
        self,
        url: str,
        *,
        wait_until: str = "domcontentloaded",
    ) -> NavigationResult:
        """Navigate to a caller-approved page."""

    async def title(self) -> str:
        """Return the current page title."""

    async def visible_text(self) -> str:
        """Return the visible body text."""

    async def fill(self, selector: str, value: str) -> None:
        """Fill an input identified by the handler's locator."""

    async def read_value(self, selector: str) -> str:
        """Read the current value of an input."""

    async def select_option(
        self,
        selector: str,
        *,
        value: str | None = None,
        label: str | None = None,
    ) -> None:
        """Select exactly one dropdown value or visible label."""

    async def click(self, selector: str) -> None:
        """Click the element identified by the handler's locator."""

    async def wait_for(self, selector: str, *, state: str = "visible") -> None:
        """Wait for the requested element state using existing navigation bounds."""

    async def has_element(self, selector: str) -> bool:
        """Return whether the selector currently matches an element."""

    async def screenshot(
        self,
        path: str | Path,
        *,
        full_page: bool = True,
    ) -> None:
        """Capture a screenshot to a caller-provided destination."""

    async def solve_captcha(
        self,
        *,
        captcha_type: str | None = None,
        wait: bool = True,
    ) -> dict[str, Any]:
        """Ask the provider to solve the current page's CAPTCHA.

        ``captcha_type=None`` uses provider auto-detection. Returns the
        provider result mapping. Callers must check ``solved``; a technical
        failure is raised as :class:`BrowserAutomationError`.
        """

    # temporary- need to remove after testing
    async def wait_for_captcha_solved(
        self,
        timeout_seconds: float = 110.0,
    ) -> bool:
        """Wait for Browserless automatic CAPTCHA completion before submit.

        Returns ``False`` when the provider reports the challenge was found
        but not solved. The explicit ``solve_captcha`` path is preferred for
        Cloudflare Turnstile.
        """
