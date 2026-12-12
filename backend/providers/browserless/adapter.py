"""Browserless implementation of the common provider contract.

The adapter owns Browserless configuration and delegates the probe to the
explicitly selected Browserless method. It does not import Playwright or any
CDP-specific module directly.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, AsyncContextManager

from ...automation.contract import BrowserAutomationError
from ..contract import CleanupOutcome, ProbeOutcome, ProbeResult
from .config import BrowserlessConfig, load_browserless_config
from .contract import BrowserlessMethod
from .selector import create_method

if TYPE_CHECKING:
    from ...automation.contract import BrowserSession


@asynccontextmanager
async def _unavailable_session(message: str):
    raise BrowserAutomationError(
        operation="connect",
        code="configuration_error",
        message=message,
    )
    yield  # pragma: no cover


class BrowserlessProvider:
    """Provider adapter for Browserless.

    Construction is local-only. No network call happens until :meth:`probe`
    is explicitly invoked by the diagnostic endpoint.
    """

    name = "browserless"

    def __init__(
        self,
        config: BrowserlessConfig | None = None,
        method: BrowserlessMethod | None = None,
    ) -> None:
        self._config = config if config is not None else load_browserless_config()
        self._method = method

    def is_ready(self) -> bool:
        return self._config.ready

    def config_error(self) -> str | None:
        return self._config.error

    def open_session(self) -> AsyncContextManager[BrowserSession]:
        """Open one selected-method browser session or fail sanitized."""
        if not self._config.ready:
            return _unavailable_session(
                self._config.error or "Browserless is not configured."
            )

        method = self._method or create_method(self._config.method, self._config)
        return method.open_session()

    async def probe(self) -> ProbeResult:
        if not self._config.ready:
            return ProbeResult(
                provider=self.name,
                outcome=ProbeOutcome.CONFIGURATION_ERROR,
                cleanup=CleanupOutcome.NOT_REQUIRED,
                error_code="missing_configuration",
                error_message=self._config.error or "Browserless is not configured.",
            )

        method = self._method or create_method(self._config.method, self._config)
        result = await method.probe()
        return ProbeResult(
            provider=self.name,
            outcome=result.outcome,
            cleanup=result.cleanup,
            page_title=result.page_title,
            http_status=result.http_status,
            error_code=result.error_code,
            error_message=result.error_message,
        )
