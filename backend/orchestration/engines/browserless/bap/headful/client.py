"""Browserless BAP async connection lifecycle and smoke check."""

from __future__ import annotations

import asyncio
import re
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from browserless_bap import BAPError, Browserless, Page

from ..config import BAPConfigurationError, BrowserlessBAPConfig, load_bap_config

CHROMIUM_BQL_PATH = "/chromium/bql"
SMOKE_URL = "https://example.com"


@asynccontextmanager
async def open_bap_page(config: BrowserlessBAPConfig) -> AsyncIterator[Page]:
    """Open one BAP page and close its remote session on every exit path.

    ``Browserless.connect`` is synchronous and opens no socket. Entering the
    page context opens the WebSocket; leaving it closes the page socket.
    Browserless terminates the remote browser when that socket closes unless
    ``reconnect()`` was called. This lifecycle never calls ``reconnect()``.
    """
    browser = Browserless.connect(
        browser_ws_endpoint=config.connection_url(
            CHROMIUM_BQL_PATH,
            {"timeout": str(config.server_session_timeout_ms)},
        ),
        token=config.api_token,
        **config.sdk_options.as_connect_kwargs(),
    )
    stack = AsyncExitStack()
    try:
        # This bounds connection establishment and page operations for one
        # record. Cleanup runs after the timeout and is bounded by the SDK.
        async with asyncio.timeout(config.session_timeout_seconds):
            await stack.enter_async_context(browser)
            page = await stack.enter_async_context(browser.page())
            yield page
    finally:
        active = sys.exception()
        try:
            # SDK Browser/Page close ignores exception information, so aclose
            # is sufficient and avoids passing the original exception twice.
            await stack.aclose()
        except Exception as cleanup_exc:
            # Cancellation and other BaseExceptions must propagate. Only an
            # ordinary cleanup failure is attached to an active failure.
            if active is None:
                raise
            active.add_note(
                f"BAP cleanup failed: {type(cleanup_exc).__name__}: "
                f"{_safe_reason(cleanup_exc)}"
            )


async def run_smoke(env_file: Path | None = None) -> str:
    """Run one harmless BAP navigation and return its page title."""
    config = load_bap_config(env_file)
    async with open_bap_page(config) as page:
        await page.goto(SMOKE_URL)
        title = await page.title()
    return title


def _safe_reason(exc: BaseException) -> str:
    """Return a short failure reason with URL credentials redacted."""
    message = str(exc) or type(exc).__name__
    notes = getattr(exc, "__notes__", ())
    if notes:
        message = f"{message} | {' | '.join(notes)}"
    message = re.sub(r"([?&]token=)[^&\s]+", r"\1<redacted>", message, flags=re.I)
    return re.sub(
        r"(\b[a-z][a-z0-9+.-]*://)[^/@\s]+@",
        r"\1<redacted>@",
        message,
        flags=re.I,
    )


async def _main() -> int:
    try:
        result = await run_smoke()
    except BAPConfigurationError as exc:
        print(f"BAP smoke not run: {exc}")
        return 2
    except BAPError as exc:
        print(f"BAP smoke failed: {type(exc).__name__}: {_safe_reason(exc)}")
        return 1
    except TimeoutError as exc:
        print(f"BAP smoke failed: overall session timed out: {_safe_reason(exc)}")
        return 1
    except Exception as exc:
        print(f"BAP smoke failed: {type(exc).__name__}: {_safe_reason(exc)}")
        return 1
    print(f"BAP smoke OK: title={result!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
