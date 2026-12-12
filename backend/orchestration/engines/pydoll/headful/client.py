"""Pydoll Headful browser engine implementation.

All Pydoll-specific API usage lives here. Website workflows see only the
common :class:`~backend.orchestration.contract.BrowserSession` interface.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from pydoll.browser.chromium import Chrome
from pydoll.browser.options import ChromiumOptions
from pydoll.constants import PageLoadState
from pydoll.exceptions import DownloadTimeout, WaitTimeout

from ....contract import (
    BrowserSession,
    EngineTechnicalError,
    SecurityVerificationRequired,
)
from ..config import PydollSettings

logger = logging.getLogger(__name__)

_TURNSTILE_TOKEN_SCRIPT = (
    "(() => {"
    " const el = document.querySelector('input[name=\"cf-turnstile-response\"]');"
    " return el && el.value ? el.value : '';"
    "})()"
)


class PydollHeadfulEngine:
    """Launch Chrome Headful through Pydoll and expose a browser session."""

    name = "pydoll"

    @asynccontextmanager
    async def open_session(self, settings: PydollSettings) -> AsyncIterator[BrowserSession]:
        """Open one Headful browser and guarantee cleanup on every exit path."""
        if settings.execution_mode != "headful":
            raise EngineTechnicalError(
                "configure",
                "Pydoll execution_mode must be 'headful' in this phase.",
                code="unsupported_execution_mode",
            )

        options = _build_options(settings)
        browser = Chrome(options=options)
        tab = None
        cleanup_succeeded = False
        try:
            tab = await browser.start()
            yield PydollSession(tab, settings)
        finally:
            if tab is not None:
                try:
                    await tab.close()
                except Exception:
                    logger.warning("Pydoll tab cleanup failed")
            try:
                await browser.stop()
            except Exception:
                logger.warning("Pydoll browser cleanup failed")
            else:
                cleanup_succeeded = True

            if cleanup_succeeded:
                logger.info("Pydoll browser cleanup completed")
            else:
                logger.warning("Pydoll browser cleanup did not complete cleanly")


def _build_options(settings: PydollSettings) -> ChromiumOptions:
    """Build the Headful Chromium options used by this engine."""
    options = ChromiumOptions()
    options.headless = False
    options.start_timeout = int(settings.start_timeout_seconds)
    options.page_load_state = PageLoadState.COMPLETE
    options.block_popups = True
    options.block_notifications = True
    options.password_manager_enabled = False
    options.prompt_for_download = False
    options.allow_automatic_downloads = True
    options.open_pdf_externally = True
    options.add_argument(f"--window-size={settings.window_size}")
    return options


class PydollSession(BrowserSession):
    """Pydoll implementation of the minimal browser contract."""

    def __init__(self, tab: object, settings: PydollSettings) -> None:
        self._tab = tab
        self._settings = settings

    async def goto(
        self,
        url: str,
        *,
        timeout: float,
        handle_security_verification: bool = False,
    ) -> None:
        try:
            await self._tab.go_to(url, timeout=int(timeout))
            if handle_security_verification:
                # The widget often issues a token automatically. Only use the
                # documented Turnstile click helper when it does not.
                try:
                    await self._tab.wait_for_script(
                        _TURNSTILE_TOKEN_SCRIPT,
                        timeout=min(5.0, self._settings.turnstile_timeout_seconds),
                    )
                except WaitTimeout:
                    try:
                        async with self._tab.expect_cloudflare_turnstile(
                            time_to_wait_captcha=self._settings.turnstile_timeout_seconds
                        ):
                            await self._tab.refresh()
                        await self._tab.wait_for_script(
                            _TURNSTILE_TOKEN_SCRIPT,
                            timeout=self._settings.turnstile_timeout_seconds,
                        )
                    except WaitTimeout:
                        raise SecurityVerificationRequired(
                            "The site's security verification was not completed."
                        ) from None
        except SecurityVerificationRequired:
            raise
        except Exception:
            raise EngineTechnicalError(
                "navigate",
                "Could not navigate to the requested page.",
                code="navigation_failed",
            ) from None

    async def click(self, selector: str, *, timeout: float) -> None:
        element = await self._require(selector, timeout)
        try:
            await element.click_using_js()
        except Exception:
            raise EngineTechnicalError(
                "click",
                "Could not click the requested control.",
                code="click_failed",
            ) from None

    async def fill(self, selector: str, value: str, *, timeout: float) -> None:
        element = await self._require(selector, timeout)
        script = (
            "this.value = '';"
            " this.dispatchEvent(new Event('input', {bubbles:true}));"
            " this.dispatchEvent(new Event('change', {bubbles:true}));"
        )
        try:
            await element.execute_script(script, return_by_value=True)
            response = await element.execute_script(
                "this.value = " + json.dumps(value) + ";"
                " this.dispatchEvent(new Event('input', {bubbles:true}));"
                " this.dispatchEvent(new Event('change', {bubbles:true}));"
                " return this.value;",
                return_by_value=True,
            )
        except Exception:
            raise EngineTechnicalError(
                "fill",
                "Could not fill the requested input.",
                code="fill_failed",
            ) from None

        observed = _response_value(response)
        if observed != value:
            raise EngineTechnicalError(
                "fill",
                "The input did not retain the submitted value.",
                code="fill_not_retained",
            )

    async def select_option(self, selector: str, value: str, *, timeout: float) -> None:
        element = await self._require(selector, timeout)
        script = (
            "this.value = " + json.dumps(value) + ";"
            " this.dispatchEvent(new Event('input', {bubbles:true}));"
            " this.dispatchEvent(new Event('change', {bubbles:true}));"
            " return this.value;"
        )
        try:
            response = await element.execute_script(script, return_by_value=True)
        except Exception:
            raise EngineTechnicalError(
                "select_option",
                "Could not select the requested option.",
                code="select_failed",
            ) from None

        if _response_value(response) != value:
            raise EngineTechnicalError(
                "select_option",
                "The dropdown did not retain the selected value.",
                code="select_not_retained",
            )

    async def wait_for(
        self,
        selector: str,
        *,
        timeout: float,
        state: str = "visible",
    ) -> None:
        element = await self._tab.query(selector, timeout=timeout, raise_exc=False)
        if element is None:
            raise EngineTechnicalError(
                "wait",
                "Timed out waiting for a required page element.",
                code="element_timeout",
            )
        if state == "visible":
            try:
                await element.wait_until(is_visible=True, timeout=timeout)
            except Exception:
                raise EngineTechnicalError(
                    "wait",
                    "A required page element did not become visible.",
                    code="element_not_visible",
                ) from None

    async def text(self, selector: str, *, timeout: float) -> str:
        element = await self._require(selector, timeout)
        try:
            return await element.text()
        except Exception:
            raise EngineTechnicalError(
                "read_text",
                "Could not read the requested page text.",
                code="read_failed",
            ) from None

    async def texts(self, selector: str, *, timeout: float) -> list[str]:
        elements = await self._tab.query(
            selector,
            timeout=timeout,
            find_all=True,
            raise_exc=False,
        )
        if not elements:
            return []
        try:
            return [await element.text() for element in elements]
        except Exception:
            raise EngineTechnicalError(
                "read_text",
                "Could not read the requested page text.",
                code="read_failed",
            ) from None

    async def body_text(self) -> str:
        element = await self._tab.query("body", timeout=0, raise_exc=False)
        if element is None:
            raise EngineTechnicalError(
                "read_text",
                "The page body is not available.",
                code="body_unavailable",
            )
        try:
            return await element.text()
        except Exception:
            raise EngineTechnicalError(
                "read_text",
                "Could not read the page body.",
                code="read_failed",
            ) from None

    async def input_value(self, selector: str, *, timeout: float) -> str:
        element = await self._require(selector, timeout)
        try:
            response = await element.execute_script(
                "return this.value;",
                return_by_value=True,
            )
        except Exception:
            raise EngineTechnicalError(
                "read_value",
                "Could not read the requested input value.",
                code="read_value_failed",
            ) from None
        return str(_response_value(response) or "")

    async def has_element(self, selector: str) -> bool:
        element = await self._tab.query(selector, timeout=0, raise_exc=False)
        return element is not None

    async def click_and_download(
        self,
        selector: str,
        destination_dir: Path,
        *,
        timeout: float,
    ) -> Path:
        destination = Path(destination_dir)
        destination.mkdir(parents=True, exist_ok=True)
        try:
            async with self._tab.expect_download(
                keep_file_at=destination,
                timeout=timeout,
            ) as download:
                await self.click(selector, timeout=self._settings.element_timeout_seconds)
                await download.wait_finished(timeout=timeout)
                path = download.file_path
        except DownloadTimeout:
            raise EngineTechnicalError(
                "download",
                "Timed out waiting for the report download.",
                code="download_timeout",
            ) from None
        except EngineTechnicalError:
            raise
        except Exception:
            raise EngineTechnicalError(
                "download",
                "Could not download the report file.",
                code="download_failed",
            ) from None

        if not path:
            raise EngineTechnicalError(
                "download",
                "The browser did not report a downloaded file path.",
                code="download_path_missing",
            )
        return Path(path)

    async def _require(self, selector: str, timeout: float) -> object:
        element = await self._tab.query(selector, timeout=timeout, raise_exc=False)
        if element is None:
            raise EngineTechnicalError(
                "find_element",
                "A required page element was not found.",
                code="element_not_found",
            )
        return element


def _response_value(response: object) -> str | None:
    """Extract the by-value result from a Pydoll script response."""
    if not isinstance(response, dict):
        return None
    result = response.get("result", {}).get("result", {})
    value = result.get("value")
    return value if isinstance(value, str) else None
