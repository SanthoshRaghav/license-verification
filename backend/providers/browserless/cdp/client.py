"""CDP method implementation using Playwright over CDP.

Connection method: Browserless's documented Playwright-over-CDP endpoint,
``wss://<region>.browserless.io?token=...``. The token is appended at
connection time and is never included in results or logs.

Cleanup: ``browser.close()`` is the documented way to terminate the remote
browser and release the Browserless session. It is attempted in ``finally``
with a bounded timeout. If no browser handle was acquired, cleanup is
reported as ``unknown`` rather than falsely claiming a remote release.

The shared connection/cleanup path is used by both the existing diagnostic
probe and the reusable browser-session bridge introduced for website handlers.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)
from playwright.async_api import (
    async_playwright,
)

from ....automation.contract import (
    BrowserAutomationError,
    BrowserSession,
    NavigationResult,
)
from ...contract import PROBE_TARGET_URL, CleanupOutcome, ProbeOutcome
from ..config import BrowserlessConfig, BrowserlessTimeouts, validate_cdp_endpoint
from ..contract import MethodProbeResult

logger = logging.getLogger(__name__)

PlaywrightFactory = Callable[[], Awaitable[Any]]

# Bounded so CAPTCHA solving cannot consume the whole 120000 ms session.
_CAPTCHA_SOLVE_TIMEOUT_SECONDS = 90.0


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
    # temporary- need to remove after testing
    # Official Browserless BaaS guidance for Cloudflare/Turnstile: combine the
    # stealth route with a residential proxy and CAPTCHA solving. The Texas
    # Board site is US-hosted, so the proxy exit is pinned to the US.
    query.append(("proxy", "residential"))
    query.append(("proxyCountry", "us"))
    query.append(("proxyLocaleMatch", "1"))
    # The default Browserless host is Linux; the target site treats a Linux
    # fingerprint as suspicious. Browserless documents emulationOs as the
    # supported fix for platform-based blocks on stealth routes.
    query.append(("emulationOs", "windows"))
    # This plan's maximum session time is 120000 ms; 300000 was rejected with HTTP 400.
    query.append(("solveCaptchas", "true"))
    query.append(("timeout", "120000"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def classify_exception(exc: BaseException, stage: str) -> tuple[ProbeOutcome, str, str]:
    """Map a transport exception to a sanitized outcome.

    Raw exception text is inspected only to distinguish authentication from
    other connection failures. It is never copied into the returned message.
    """
    if isinstance(exc, (asyncio.TimeoutError, PlaywrightTimeoutError)):
        return ProbeOutcome.TIMEOUT, "timeout", "The probe timed out."

    if stage == "connect":
        text = str(exc).lower()
        auth_markers = (
            "401",
            "403",
            "unauthorized",
            "forbidden",
            "invalid token",
            "authentication",
        )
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


class _CdpConnection:
    """Shared Browserless CDP connection and cleanup ownership."""

    def __init__(
        self,
        config: BrowserlessConfig,
        timeouts: BrowserlessTimeouts,
        playwright_factory: PlaywrightFactory,
    ) -> None:
        self._config = config
        self._timeouts = timeouts
        self._playwright_factory = playwright_factory
        self.playwright: Any = None
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None
        self.cdp_session: Any = None
        self.captcha_solved_future: asyncio.Future[Any] | None = None
        self.cleanup = CleanupOutcome.NOT_REQUIRED
        self._closed = False

    async def connect(self) -> None:
        self.cleanup = CleanupOutcome.UNKNOWN
        try:
            self.playwright = await self._playwright_factory()
            self.browser = await self.playwright.chromium.connect_over_cdp(
                build_connection_url(
                    self._config.endpoint,
                    self._config.api_key or "",
                ),
                timeout=self._timeouts.connect_seconds * 1000,
            )
            self.context = (
                self.browser.contexts[0]
                if self.browser.contexts
                else await self.browser.new_context()
            )
            # temporary- need to remove after testing
            # Browserless CAPTCHA events require the existing default page.
            pages = getattr(self.context, "pages", None)
            self.page = pages[0] if pages else await self.context.new_page()
        except asyncio.CancelledError:
            await self.close()
            raise
        except BaseException:
            await self.close()
            raise

    # temporary- need to remove after testing
    async def attach_captcha_listener(self) -> None:
        """Attach the Browserless automatic-CAPTCHA CDP event listener."""
        if self.context is None or self.page is None:
            raise BrowserAutomationError(
                operation="captcha_listener",
                code="session_closed",
                message="Browser session is not available.",
            )
        self.cdp_session = await self.context.new_cdp_session(self.page)
        self.captcha_solved_future = asyncio.get_running_loop().create_future()
        self.cdp_session.on(
            "Browserless.captchaAutoSolved",
            self._on_captcha_solved,
        )

    def _on_captcha_solved(self, event: Any) -> None:
        future = self.captcha_solved_future
        if future is not None and not future.done():
            future.set_result(event)

    def reset_captcha_future(self) -> None:
        self.captcha_solved_future = asyncio.get_running_loop().create_future()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True

        try:
            if self.browser is not None:
                try:
                    await asyncio.wait_for(
                        self.browser.close(),
                        timeout=self._timeouts.cleanup_seconds,
                    )
                    self.cleanup = CleanupOutcome.COMPLETED
                except Exception:
                    self.cleanup = CleanupOutcome.FAILED
            elif self.cleanup != CleanupOutcome.NOT_REQUIRED:
                self.cleanup = CleanupOutcome.UNKNOWN
        finally:
            if self.playwright is not None:
                try:
                    await asyncio.wait_for(
                        self.playwright.stop(),
                        timeout=self._timeouts.cleanup_seconds,
                    )
                except asyncio.CancelledError:
                    raise
                except asyncio.TimeoutError:
                    logger.warning("Local Playwright driver shutdown timed out")
                except Exception:
                    # Never log the raw exception or any credential-bearing data.
                    logger.warning("Local Playwright driver shutdown failed")


class CdpBrowserSession:
    """Provider-neutral browser operations backed by one shared CDP session."""

    def __init__(
        self,
        connection: _CdpConnection,
        timeouts: BrowserlessTimeouts,
    ) -> None:
        self._connection = connection
        self._timeouts = timeouts

    @property
    def cleanup_outcome(self) -> CleanupOutcome:
        return self._connection.cleanup

    def _page(self) -> Any:
        if self._connection.page is None:
            raise BrowserAutomationError(
                operation="session",
                code="session_closed",
                message="Browser session is not available.",
            )
        return self._connection.page

    def _timeout_ms(self) -> float:
        return self._timeouts.navigation_seconds * 1000

    async def goto(
        self,
        url: str,
        *,
        wait_until: str = "domcontentloaded",
    ) -> NavigationResult:
        page = self._page()
        # temporary- need to remove after testing
        self._connection.reset_captcha_future()
        try:
            response = await page.goto(
                url,
                wait_until=wait_until,
                timeout=self._timeout_ms(),
            )
            return NavigationResult(
                requested_url=url,
                final_url=page.url,
                http_status=response.status if response is not None else None,
            )
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="navigate",
                code="timeout",
                message="Navigation timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="navigate",
                code="navigation_failed",
                message="Could not navigate to the requested page.",
            ) from None

    async def title(self) -> str:
        page = self._page()
        try:
            return await asyncio.wait_for(
                page.title(),
                timeout=self._timeouts.navigation_seconds,
            )
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="read",
                code="timeout",
                message="Reading the page title timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="read",
                code="read_failed",
                message="Could not read the page title.",
            ) from None

    async def visible_text(self) -> str:
        page = self._page()
        try:
            return await page.locator("body").inner_text(timeout=self._timeout_ms())
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="read",
                code="timeout",
                message="Reading visible page content timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="read",
                code="read_failed",
                message="Could not read visible page content.",
            ) from None

    async def fill(self, selector: str, value: str) -> None:
        page = self._page()
        try:
            await page.locator(selector).fill(value, timeout=self._timeout_ms())
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="fill",
                code="timeout",
                message="Filling the input timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="fill",
                code="interaction_failed",
                message="Could not fill the requested input.",
            ) from None

    async def read_value(self, selector: str) -> str:
        page = self._page()
        try:
            return await page.locator(selector).input_value(timeout=self._timeout_ms())
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="read_value",
                code="timeout",
                message="Reading the input value timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="read_value",
                code="read_failed",
                message="Could not read the requested input value.",
            ) from None

    async def select_option(
        self,
        selector: str,
        *,
        value: str | None = None,
        label: str | None = None,
    ) -> None:
        if (value is None) == (label is None):
            raise BrowserAutomationError(
                operation="select_option",
                code="invalid_argument",
                message="Specify exactly one of value or label.",
            )

        page = self._page()
        options = {"value": value} if value is not None else {"label": label}
        try:
            await page.locator(selector).select_option(
                timeout=self._timeout_ms(),
                **options,
            )
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="select_option",
                code="timeout",
                message="Selecting the dropdown option timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="select_option",
                code="interaction_failed",
                message="Could not select the requested dropdown option.",
            ) from None

    async def click(self, selector: str) -> None:
        page = self._page()
        try:
            await page.locator(selector).click(timeout=self._timeout_ms())
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="click",
                code="timeout",
                message="Clicking the control timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="click",
                code="interaction_failed",
                message="Could not click the requested control.",
            ) from None

    async def wait_for(self, selector: str, *, state: str = "visible") -> None:
        page = self._page()
        try:
            await page.locator(selector).wait_for(
                state=state,
                timeout=self._timeout_ms(),
            )
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="wait_for",
                code="timeout",
                message="Waiting for the requested element timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="wait_for",
                code="interaction_failed",
                message="Could not wait for the requested element.",
            ) from None

    async def has_element(self, selector: str) -> bool:
        page = self._page()
        try:
            return await page.locator(selector).count() > 0
        except asyncio.CancelledError:
            raise
        except Exception:
            raise BrowserAutomationError(
                operation="has_element",
                code="read_failed",
                message="Could not inspect element presence.",
            ) from None

    async def screenshot(
        self,
        path: str | Path,
        *,
        full_page: bool = True,
    ) -> None:
        page = self._page()
        destination = Path(path)
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            await page.screenshot(
                path=str(destination),
                full_page=full_page,
                timeout=self._timeout_ms(),
            )
        except asyncio.CancelledError:
            raise
        except (asyncio.TimeoutError, PlaywrightTimeoutError):
            raise BrowserAutomationError(
                operation="screenshot",
                code="timeout",
                message="Screenshot capture timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="screenshot",
                code="screenshot_failed",
                message="Could not capture a screenshot.",
            ) from None

    async def solve_captcha(
        self,
        *,
        captcha_type: str | None = None,
        wait: bool = True,
    ) -> dict[str, Any]:
        """Solve the current page's CAPTCHA.

        ``captcha_type=None`` uses Browserless auto-detection, which covers
        embedded Cloudflare Turnstile widgets. Pass ``"cloudflare"`` only for
        Cloudflare's interstitial challenge page, which auto-detection does
        not see. The result must be inspected for ``found`` and ``solved``.
        """
        cdp_session = self._connection.cdp_session
        if cdp_session is None:
            raise BrowserAutomationError(
                operation="captcha",
                code="not_available",
                message="CAPTCHA solver is not available.",
            )

        params: dict[str, Any] = {"wait": wait}
        if captcha_type:
            params["type"] = captcha_type

        try:
            result = await asyncio.wait_for(
                cdp_session.send(
                    "Browserless.solveCaptcha",
                    params,
                ),
                timeout=_CAPTCHA_SOLVE_TIMEOUT_SECONDS,
            )
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            raise BrowserAutomationError(
                operation="captcha",
                code="timeout",
                message="Solving the CAPTCHA timed out.",
            ) from None
        except Exception:
            raise BrowserAutomationError(
                operation="captcha",
                code="solve_failed",
                message="Could not solve the CAPTCHA.",
            ) from None

        if not isinstance(result, dict):
            raise BrowserAutomationError(
                operation="captcha",
                code="invalid_response",
                message="CAPTCHA solver returned an unexpected response.",
            )
        return result

    # temporary- need to remove after testing
    async def wait_for_captcha_solved(
        self,
        timeout_seconds: float = 110.0,
    ) -> bool:
        future = self._connection.captcha_solved_future
        if future is None:
            raise BrowserAutomationError(
                operation="captcha",
                code="not_available",
                message="CAPTCHA auto-solve listener is not available.",
            )
        try:
            event = await asyncio.wait_for(
                asyncio.shield(future),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError:
            return False

        if isinstance(event, dict) and event.get("solved") is False:
            return False
        return True


class CdpMethod:
    """Browserless CDP method: diagnostic probe and reusable sessions."""

    def __init__(
        self,
        config: BrowserlessConfig,
        timeouts: BrowserlessTimeouts | None = None,
        playwright_factory: PlaywrightFactory | None = None,
    ) -> None:
        self._config = config
        self._timeouts = timeouts or BrowserlessTimeouts()
        self._playwright_factory = playwright_factory or _default_playwright_factory

    @asynccontextmanager
    async def open_session(self) -> AsyncIterator[BrowserSession]:
        """Open one session and guarantee browser/driver cleanup on exit."""
        endpoint_error = validate_cdp_endpoint(self._config.endpoint)
        if endpoint_error is not None:
            raise BrowserAutomationError(
                operation="connect",
                code="configuration_error",
                message=endpoint_error,
            )

        connection = _CdpConnection(
            self._config,
            self._timeouts,
            self._playwright_factory,
        )
        try:
            await connection.connect()
            # temporary- need to remove after testing
            await connection.attach_captcha_listener()
        except asyncio.CancelledError:
            await connection.close()
            raise
        except BaseException as exc:
            await connection.close()
            _, code, message = classify_exception(exc, "connect")
            raise BrowserAutomationError(
                operation="connect",
                code=code,
                message=message,
            ) from None

        session = CdpBrowserSession(connection, self._timeouts)
        try:
            yield session
        finally:
            await connection.close()

    async def probe(self) -> MethodProbeResult:
        """Connect, navigate to the fixed target, read title/status and close."""
        endpoint_error = validate_cdp_endpoint(self._config.endpoint)
        if endpoint_error is not None:
            return MethodProbeResult(
                outcome=ProbeOutcome.CONFIGURATION_ERROR,
                cleanup=CleanupOutcome.NOT_REQUIRED,
                error_code="missing_configuration",
                error_message=endpoint_error,
            )

        limits = self._timeouts
        connection = _CdpConnection(
            self._config,
            limits,
            self._playwright_factory,
        )
        stage = "connect"
        page_title: str | None = None
        http_status: int | None = None
        cleanup = CleanupOutcome.NOT_REQUIRED
        outcome = ProbeOutcome.CONNECTION_ERROR
        error_code: str | None = None
        error_message: str | None = None

        async def connect_and_read() -> None:
            nonlocal stage, page_title, http_status
            await connection.connect()
            stage = "navigate"
            page = connection.page
            if page is None:
                raise RuntimeError("Browser page was not available.")
            response = await page.goto(
                PROBE_TARGET_URL,
                wait_until="domcontentloaded",
                timeout=limits.navigation_seconds * 1000,
            )
            http_status = response.status if response is not None else None
            stage = "title"
            page_title = await page.title()

        try:
            try:
                await asyncio.wait_for(
                    connect_and_read(),
                    timeout=limits.overall_seconds,
                )
                outcome = ProbeOutcome.SUCCESS
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                outcome, error_code, error_message = classify_exception(exc, stage)
        finally:
            await connection.close()
            cleanup = connection.cleanup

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
