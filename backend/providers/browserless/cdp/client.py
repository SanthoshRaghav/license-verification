"""CDP method implementation using Playwright over CDP.

Connection method: Browserless's documented Playwright-over-CDP endpoint,
``wss://<region>.browserless.io?token=...``. The token is appended at
connection time and is never included in results or logs.

Cleanup: ``browser.close()`` is the documented way to terminate the remote
browser and release the Browserless session. It is attempted in ``finally``
with a bounded timeout. If no browser handle was acquired, cleanup is
reported as ``unknown`` rather than falsely claiming a remote release.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.async_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from ...contract import PROBE_TARGET_URL, CleanupOutcome, ProbeOutcome
from ..config import BrowserlessConfig, BrowserlessTimeouts, validate_cdp_endpoint
from ..contract import MethodProbeResult

logger = logging.getLogger(__name__)

PlaywrightFactory = Callable[[], Awaitable[Any]]


async def _default_playwright_factory() -> Any:
    return await async_playwright().start()


def build_connection_url(endpoint: str, api_key: str) -> str:
    """Append the token to the configured endpoint at connection time.

    The result contains a secret and must never be returned or logged.
    """
    parts = urlsplit(endpoint)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() != "token"
    ]
    query.append(("token", api_key))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def classify_exception(
    exc: BaseException, stage: str
) -> tuple[ProbeOutcome, str, str]:
    """Map a transport exception to a sanitized outcome.

    Raw exception text is inspected only to distinguish authentication from
    other connection failures. It is never copied into the returned message.
    """
    if isinstance(exc, (asyncio.TimeoutError, PlaywrightTimeoutError)):
        return ProbeOutcome.TIMEOUT, "timeout", "The probe timed out."

    if stage == "connect":
        text = str(exc).lower()
        auth_markers = ("401", "403", "unauthorized", "forbidden", "invalid token", "authentication")
        if any(marker in text for marker in auth_markers):
            return (
                ProbeOutcome.AUTHENTICATION_ERROR,
                "authentication_failed",
                "Browserless rejected the configured credentials.",
            )
        return (
            ProbeOutcome.CONNECTION_ERROR,
            "connection_failed",
            "Could not connect to Browserless.",
        )

    return (
        ProbeOutcome.NAVIGATION_ERROR,
        "navigation_failed",
        "Could not navigate to the fixed test page.",
    )


class CdpMethod:
    """One bounded Browserless CDP diagnostic session."""

    def __init__(
        self,
        config: BrowserlessConfig,
        timeouts: BrowserlessTimeouts | None = None,
        playwright_factory: PlaywrightFactory | None = None,
    ) -> None:
        self._config = config
        self._timeouts = timeouts or BrowserlessTimeouts()
        self._playwright_factory = playwright_factory or _default_playwright_factory

    async def probe(self) -> MethodProbeResult:
        """Connect, navigate to the fixed target, read title/status and close."""
        # Enforce the same endpoint policy at the connection boundary, before
        # Playwright starts or the API key is attached to any URL.
        endpoint_error = validate_cdp_endpoint(self._config.endpoint)
        if endpoint_error is not None:
            return MethodProbeResult(
                outcome=ProbeOutcome.CONFIGURATION_ERROR,
                cleanup=CleanupOutcome.NOT_REQUIRED,
                error_code="missing_configuration",
                error_message=endpoint_error,
            )

        limits = self._timeouts
        api_key = self._config.api_key or ""

        browser: Any = None
        playwright: Any = None
        stage = "connect"
        page_title: str | None = None
        http_status: int | None = None
        cleanup = CleanupOutcome.NOT_REQUIRED
        outcome = ProbeOutcome.CONNECTION_ERROR
        error_code: str | None = None
        error_message: str | None = None

        async def connect_and_read() -> None:
            nonlocal browser, stage, page_title, http_status
            browser = await playwright.chromium.connect_over_cdp(
                build_connection_url(self._config.endpoint, api_key),
                timeout=limits.connect_seconds * 1000,
            )
            stage = "navigate"
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await context.new_page()
            response = await page.goto(
                PROBE_TARGET_URL,
                wait_until="domcontentloaded",
                timeout=limits.navigation_seconds * 1000,
            )
            http_status = response.status if response is not None else None
            stage = "title"
            page_title = await page.title()

        try:
            playwright = await self._playwright_factory()
            try:
                await asyncio.wait_for(connect_and_read(), timeout=limits.overall_seconds)
                outcome = ProbeOutcome.SUCCESS
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                outcome, error_code, error_message = classify_exception(exc, stage)
            finally:
                if browser is not None:
                    try:
                        await asyncio.wait_for(browser.close(), timeout=limits.cleanup_seconds)
                        cleanup = CleanupOutcome.COMPLETED
                    except Exception:
                        cleanup = CleanupOutcome.FAILED
                elif stage == "connect":
                    cleanup = CleanupOutcome.UNKNOWN
                else:
                    cleanup = CleanupOutcome.NOT_REQUIRED
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            outcome, error_code, error_message = classify_exception(exc, stage)
            if cleanup == CleanupOutcome.NOT_REQUIRED:
                cleanup = CleanupOutcome.UNKNOWN
        finally:
            if playwright is not None:
                try:
                    await asyncio.wait_for(playwright.stop(), timeout=limits.cleanup_seconds)
                except asyncio.CancelledError:
                    raise
                except asyncio.TimeoutError:
                    logger.warning("Local Playwright driver shutdown timed out")
                except Exception:
                    # Never log the raw exception or any credential-bearing data.
                    logger.warning("Local Playwright driver shutdown failed")

        # Cleanup failure must never be hidden behind an otherwise successful
        # probe. If navigation also failed, keep that primary outcome and
        # expose cleanup=failed alongside it.
        if cleanup == CleanupOutcome.FAILED and outcome == ProbeOutcome.SUCCESS:
            outcome = ProbeOutcome.CLEANUP_ERROR
            error_code = "cleanup_failed"
            error_message = "The remote browser session could not be closed."

        return MethodProbeResult(
            outcome=outcome,
            cleanup=cleanup,
            page_title=page_title,
            http_status=http_status,
            error_code=error_code,
            error_message=error_message,
        )
