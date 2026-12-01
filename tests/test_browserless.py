"""Browserless configuration, transport and adapter tests (offline)."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from backend.providers.browserless.adapter import BrowserlessProvider
from backend.providers.browserless.cdp.client import (
    CdpMethod,
    build_connection_url,
    classify_exception,
)
from backend.providers.browserless.config import (
    CDP_APPROVED_HOSTS,
    DEFAULT_ENDPOINT,
    DEFAULT_METHOD,
    BrowserlessConfig,
    BrowserlessTimeouts,
    load_browserless_config,
    validate_cdp_endpoint,
)
from backend.providers.browserless.contract import MethodProbeResult
from backend.providers.browserless.selector import (
    UnknownMethodError,
    create_method,
    supported_methods,
)
from backend.providers.contract import CleanupOutcome, ProbeOutcome

DUMMY_KEY = "dummy-test-key"
LOGGER = "backend.providers.browserless.cdp.client"
READY_CONFIG = BrowserlessConfig(api_key=DUMMY_KEY, endpoint=DEFAULT_ENDPOINT)

FAST = BrowserlessTimeouts(
    connect_seconds=0.05,
    navigation_seconds=0.05,
    overall_seconds=0.08,
    cleanup_seconds=0.05,
)


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status


class FakePage:
    def __init__(
        self,
        title: str = "Example Domain",
        status: int = 200,
        goto_error: BaseException | None = None,
        goto_delay: float = 0.0,
        goto_started: asyncio.Event | None = None,
    ) -> None:
        self._title = title
        self._status = status
        self._goto_error = goto_error
        self._goto_delay = goto_delay
        self._goto_started = goto_started

    async def goto(self, url: str, wait_until: str | None = None, timeout: float | None = None) -> FakeResponse:
        if self._goto_started is not None:
            self._goto_started.set()
        if self._goto_delay:
            await asyncio.sleep(self._goto_delay)
        if self._goto_error is not None:
            raise self._goto_error
        return FakeResponse(self._status)

    async def title(self) -> str:
        return self._title


class FakeContext:
    def __init__(self, page: FakePage) -> None:
        self._page = page

    async def new_page(self) -> FakePage:
        return self._page


class FakeBrowser:
    def __init__(
        self,
        page: FakePage | None = None,
        close_error: BaseException | None = None,
        close_delay: float = 0.0,
    ) -> None:
        self.contexts: list[object] = []
        self._page = page or FakePage()
        self._close_error = close_error
        self._close_delay = close_delay
        self.close_calls = 0

    async def new_context(self) -> FakeContext:
        return FakeContext(self._page)

    async def close(self) -> None:
        self.close_calls += 1
        if self._close_delay:
            await asyncio.sleep(self._close_delay)
        if self._close_error is not None:
            raise self._close_error


class FakeChromium:
    def __init__(
        self,
        browser: FakeBrowser | None = None,
        connect_error: BaseException | None = None,
        connect_delay: float = 0.0,
    ) -> None:
        self._browser = browser
        self._connect_error = connect_error
        self._connect_delay = connect_delay
        self.connect_calls = 0

    async def connect_over_cdp(self, url: str, timeout: float | None = None) -> FakeBrowser:
        self.connect_calls += 1
        if self._connect_delay:
            await asyncio.sleep(self._connect_delay)
        if self._connect_error is not None:
            raise self._connect_error
        assert self._browser is not None
        return self._browser


class FakePlaywright:
    def __init__(
        self,
        chromium: FakeChromium,
        stop_error: BaseException | None = None,
        stop_delay: float = 0.0,
    ) -> None:
        self.chromium = chromium
        self._stop_error = stop_error
        self._stop_delay = stop_delay
        self.stop_calls = 0

    async def stop(self) -> None:
        self.stop_calls += 1
        if self._stop_delay:
            await asyncio.sleep(self._stop_delay)
        if self._stop_error is not None:
            raise self._stop_error


def make_cdp_method(
    chromium: FakeChromium,
    timeouts: BrowserlessTimeouts = FAST,
    stop_error: BaseException | None = None,
    stop_delay: float = 0.0,
):
    playwright = FakePlaywright(
        chromium,
        stop_error=stop_error,
        stop_delay=stop_delay,
    )

    async def factory():
        return playwright

    method = CdpMethod(READY_CONFIG, timeouts=timeouts, playwright_factory=factory)
    return method, playwright


def _missing_env_file() -> Path:
    handle, name = tempfile.mkstemp(prefix="lv-missing-provider-", suffix=".env")
    os.close(handle)
    path = Path(name)
    path.unlink()
    return path


class BrowserlessConfigTests(unittest.TestCase):
    def test_missing_key_is_not_ready_with_sanitized_error(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            config = load_browserless_config(env_file=_missing_env_file())
        self.assertFalse(config.ready)
        self.assertIn("BROWSERLESS_API_KEY", config.error or "")
        self.assertEqual(config.endpoint, DEFAULT_ENDPOINT)

    def test_empty_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY=   \n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("empty", (config.error or "").lower())

    def test_bare_key_is_rejected_as_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("empty", (config.error or "").lower())

    def test_process_environment_precedes_provider_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY=file-value\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"BROWSERLESS_API_KEY": "env-value"}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertEqual(config.api_key, "env-value")
        self.assertTrue(config.ready)

    def test_provider_file_does_not_mutate_process_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY=file-value\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
                self.assertEqual(config.api_key, "file-value")
                self.assertNotIn("BROWSERLESS_API_KEY", os.environ)

    def test_default_provider_env_is_module_relative(self) -> None:
        from backend.providers.browserless import config as config_module

        self.assertTrue(config_module.DEFAULT_ENV_FILE.is_absolute())
        self.assertEqual(
            config_module.DEFAULT_ENV_FILE.parent,
            Path(config_module.__file__).resolve().parent,
        )
        self.assertEqual(config_module.DEFAULT_ENV_FILE.name, ".env")

    def test_default_provider_env_is_read_from_another_cwd(self) -> None:
        from backend.providers.browserless import config as config_module

        default = config_module.DEFAULT_ENV_FILE
        if default.exists():
            self.skipTest("a local provider .env already exists; refusing to overwrite it")

        default.write_text("BROWSERLESS_API_KEY=temp-dummy-value\n", encoding="utf-8")
        try:
            old_cwd = os.getcwd()
            with tempfile.TemporaryDirectory() as tmp:
                os.chdir(tmp)
                try:
                    with mock.patch.dict(os.environ, {}, clear=True):
                        config = config_module.load_browserless_config()
                finally:
                    os.chdir(old_cwd)
            self.assertEqual(config.api_key, "temp-dummy-value")
        finally:
            default.unlink(missing_ok=True)

    def test_http_endpoint_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                "BROWSERLESS_ENDPOINT=http://production-sfo.browserless.io\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("must use wss://", config.error or "")

    def test_token_in_endpoint_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                "BROWSERLESS_ENDPOINT=wss://production-sfo.browserless.io?token=leaked\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("query string", config.error or "")
        self.assertNotIn("leaked", config.error or "")

    def test_credentials_in_endpoint_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                "BROWSERLESS_ENDPOINT=wss://user:pass@production-sfo.browserless.io\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("must not include user information", config.error or "")
        self.assertNotIn("pass", config.error or "")

    def test_unreadable_provider_file_is_reported_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY=secret-value\n", encoding="utf-8")
            with mock.patch(
                "backend.providers.browserless.config.dotenv_values",
                side_effect=OSError("permission denied"),
            ):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("could not be read", config.error or "")
        self.assertNotIn("secret-value", config.error or "")

    def test_unreadable_provider_file_does_not_override_process_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSERLESS_API_KEY=file-value\n", encoding="utf-8")
            with mock.patch(
                "backend.providers.browserless.config.dotenv_values",
                side_effect=OSError("permission denied"),
            ):
                with mock.patch.dict(
                    os.environ, {"BROWSERLESS_API_KEY": "env-value"}, clear=True
                ):
                    config = load_browserless_config(env_file=env_file)
        self.assertTrue(config.ready)
        self.assertEqual(config.api_key, "env-value")

    def test_valid_local_configuration_is_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                "BROWSERLESS_ENDPOINT=wss://production-sfo.browserless.io:443\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertTrue(config.ready)
        self.assertEqual(config.endpoint, "wss://production-sfo.browserless.io:443")
        self.assertIsNone(config.error)

    def test_default_method_is_cdp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(f"BROWSERLESS_API_KEY={DUMMY_KEY}\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertEqual(config.method, DEFAULT_METHOD)
        self.assertEqual(config.method, "cdp")
        self.assertTrue(config.ready)

    def test_explicit_cdp_method(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\nBROWSERLESS_METHOD=cdp\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertEqual(config.method, "cdp")
        self.assertTrue(config.ready)

    def test_process_environment_method_precedes_provider_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\nBROWSERLESS_METHOD=bap\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"BROWSERLESS_METHOD": "cdp"},
                clear=True,
            ):
                config = load_browserless_config(env_file=env_file)
        self.assertEqual(config.method, "cdp")
        self.assertTrue(config.ready)

    def test_empty_method_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\nBROWSERLESS_METHOD=\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("empty", (config.error or "").lower())
        self.assertEqual(config.method, "")

    def test_bare_method_key_is_rejected_as_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\nBROWSERLESS_METHOD\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIn("empty", (config.error or "").lower())

    def test_unimplemented_methods_are_rejected_without_fallback(self) -> None:
        for method in ("bap", "browserql", "unknown"):
            with self.subTest(method=method):
                with tempfile.TemporaryDirectory() as tmp:
                    env_file = Path(tmp) / ".env"
                    env_file.write_text(
                        f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                        f"BROWSERLESS_METHOD={method}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.dict(os.environ, {}, clear=True):
                        config = load_browserless_config(env_file=env_file)
                self.assertFalse(config.ready)
                self.assertEqual(config.method, method)
                self.assertIn("Unsupported BROWSERLESS_METHOD", config.error or "")


class CdpEndpointSecurityTests(unittest.TestCase):
    VALID_ENDPOINTS = (
        "wss://production-sfo.browserless.io",
        "wss://production-sfo.browserless.io/",
        "wss://production-sfo.browserless.io:443",
        "wss://production-sfo.browserless.io:443/",
    )

    INVALID_ENDPOINTS = (
        "ws://production-sfo.browserless.io",
        "https://production-sfo.browserless.io",
        "http://production-sfo.browserless.io",
        "wss://unknown-server.example",
        "wss://production-sfo.browserless.io.fake.example",
        "wss://fake-production-sfo.browserless.io",
        "wss://production-sfo.browserless.io@unknown.example",
        "wss://user@production-sfo.browserless.io",
        "wss://production-sfo.browserless.io:8443",
        "wss://production-sfo.browserless.io?token=fake",
        "wss://production-sfo.browserless.io#fragment",
        "wss://production-sfo.browserless.io/unapproved",
        "wss://127.0.0.1",
        "wss://[::1]",
        "malformed URL",
        "",
        "wss://",
        "wss://production-sfo.browserless.io\n",
        "wss://production-sfo.browserless.io\\@unknown.example",
        "wss://production-sfo.browserless.io:abc",
        "wss://production-sfo.browserless.io:",
        "wss://production-sfo.browserless.io:443:443",
        "wss://production-sfo.browserless.io.",
        "wss://production-sfo.browserless.io//",
        "wss://production-sfo.browserless.io?",
        "wss://production-sfo.browserless.io#",
        "wss://production-sfo.browserless.io :443",
    )

    def test_approved_host_list_is_exact(self) -> None:
        self.assertEqual(
            CDP_APPROVED_HOSTS,
            frozenset({"production-sfo.browserless.io"}),
        )

    def test_approved_endpoints_are_accepted(self) -> None:
        for endpoint in self.VALID_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                self.assertIsNone(validate_cdp_endpoint(endpoint))

    def test_rejected_endpoints_are_sanitized(self) -> None:
        for endpoint in self.INVALID_ENDPOINTS:
            with self.subTest(endpoint=endpoint):
                error = validate_cdp_endpoint(endpoint)
                self.assertIsNotNone(error)
                if endpoint:
                    self.assertNotIn(endpoint, error)

    def test_specific_rejection_reasons(self) -> None:
        cases = {
            "ws://production-sfo.browserless.io": "wss://",
            "https://production-sfo.browserless.io": "wss://",
            "wss://unknown-server.example": "not an approved",
            "wss://production-sfo.browserless.io@unknown.example": "user information",
            "wss://production-sfo.browserless.io:8443": "port 443",
            "wss://production-sfo.browserless.io?token=fake": "query string",
            "wss://production-sfo.browserless.io#fragment": "fragment",
            "wss://production-sfo.browserless.io/unapproved": "root path",
            "wss://127.0.0.1": "IP address",
            "wss://production-sfo.browserless.io\n": "whitespace",
            "wss://production-sfo.browserless.io\\@unknown.example": "backslash",
            "wss://production-sfo.browserless.io:abc": "invalid port",
        }
        for endpoint, expected_fragment in cases.items():
            with self.subTest(endpoint=endpoint):
                error = validate_cdp_endpoint(endpoint)
                self.assertIsNotNone(error)
                self.assertIn(expected_fragment, error)

    def test_invalid_endpoint_keeps_config_not_ready(self) -> None:
        for endpoint in (
            "ws://production-sfo.browserless.io",
            "wss://unknown-server.example",
            "wss://production-sfo.browserless.io:8443",
            "wss://production-sfo.browserless.io?token=fake",
            "wss://production-sfo.browserless.io/unapproved",
            "wss://127.0.0.1",
        ):
            with self.subTest(endpoint=endpoint):
                with tempfile.TemporaryDirectory() as tmp:
                    env_file = Path(tmp) / ".env"
                    env_file.write_text(
                        f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                        f"BROWSERLESS_ENDPOINT={endpoint}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.dict(os.environ, {}, clear=True):
                        config = load_browserless_config(env_file=env_file)
                self.assertFalse(config.ready)
                self.assertIsNotNone(config.error)
                self.assertNotIn(endpoint, config.error or "")

    def test_process_environment_endpoint_is_validated_with_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                f"BROWSERLESS_ENDPOINT={DEFAULT_ENDPOINT}\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"BROWSERLESS_ENDPOINT": "ws://production-sfo.browserless.io"},
                clear=True,
            ):
                config = load_browserless_config(env_file=env_file)
        self.assertFalse(config.ready)
        self.assertIsNotNone(config.error)

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BROWSERLESS_API_KEY={DUMMY_KEY}\n"
                "BROWSERLESS_ENDPOINT=ws://production-sfo.browserless.io\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"BROWSERLESS_ENDPOINT": DEFAULT_ENDPOINT},
                clear=True,
            ):
                config = load_browserless_config(env_file=env_file)
        self.assertTrue(config.ready)


class BrowserlessMethodSelectionTests(unittest.TestCase):
    def test_only_cdp_is_registered(self) -> None:
        self.assertEqual(supported_methods(), frozenset({"cdp"}))

    def test_create_method_returns_cdp_implementation(self) -> None:
        method = create_method("cdp", READY_CONFIG)
        self.assertIsInstance(method, CdpMethod)
        self.assertEqual(method._config.method, "cdp")

    def test_unknown_methods_fail_without_fallback(self) -> None:
        for name in ("bap", "browserql", "unknown", ""):
            with self.subTest(name=name):
                with self.assertRaises(UnknownMethodError):
                    create_method(name, READY_CONFIG)

    def test_method_selector_does_not_import_cdp_eagerly(self) -> None:
        code = (
            "import sys; import backend.providers.browserless.selector; "
            "print('backend.providers.browserless.cdp' in sys.modules, "
            "'playwright' in sys.modules)"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False False")

    def test_obsolete_client_module_is_gone(self) -> None:
        self.assertIsNone(importlib.util.find_spec("backend.providers.browserless.client"))
        self.assertFalse(
            (
                Path(__file__).resolve().parent.parent
                / "backend"
                / "providers"
                / "browserless"
                / "client.py"
            ).exists()
        )


class CdpMethodTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_reads_title_status_and_closes_session(self) -> None:
        browser = FakeBrowser(page=FakePage(title="Example Domain", status=200))
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(chromium)

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.SUCCESS)
        self.assertEqual(result.page_title, "Example Domain")
        self.assertEqual(result.http_status, 200)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)
        self.assertEqual(chromium.connect_calls, 1)

    async def test_driver_stop_failure_logs_one_sanitized_warning(self) -> None:
        secret = "stop-secret-marker"
        browser = FakeBrowser(page=FakePage(title="Example Domain", status=200))
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(
            chromium,
            stop_error=RuntimeError(secret),
        )

        with self.assertLogs(LOGGER, level=logging.WARNING) as captured:
            result = await client.probe()

        self.assertEqual(len(captured.records), 1)
        self.assertEqual(captured.records[0].levelno, logging.WARNING)
        self.assertEqual(
            captured.records[0].getMessage(),
            "Local Playwright driver shutdown failed",
        )
        self.assertNotIn(secret, "\n".join(captured.output))
        self.assertEqual(result.outcome, ProbeOutcome.SUCCESS)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_driver_stop_timeout_logs_one_sanitized_warning(self) -> None:
        browser = FakeBrowser(page=FakePage(title="Example Domain", status=200))
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(
            chromium,
            timeouts=FAST,
            stop_delay=1.0,
        )

        started = time.perf_counter()
        with self.assertLogs(LOGGER, level=logging.WARNING) as captured:
            result = await client.probe()
        elapsed = time.perf_counter() - started

        self.assertEqual(len(captured.records), 1)
        self.assertEqual(captured.records[0].levelno, logging.WARNING)
        self.assertEqual(
            captured.records[0].getMessage(),
            "Local Playwright driver shutdown timed out",
        )
        self.assertEqual(result.outcome, ProbeOutcome.SUCCESS)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)
        self.assertLess(elapsed, 1.0)

    async def test_driver_start_failure_does_not_attempt_stop(self) -> None:
        secret = "startup-secret-marker"

        async def failing_factory():
            raise RuntimeError(secret)

        client = CdpMethod(READY_CONFIG, playwright_factory=failing_factory)

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONNECTION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.UNKNOWN)
        self.assertNotIn(secret, result.error_message or "")

    async def test_navigation_and_driver_stop_failures_preserve_primary_result(self) -> None:
        navigation_secret = "navigation-secret-marker"
        stop_secret = "stop-secret-marker"
        browser = FakeBrowser(
            page=FakePage(goto_error=RuntimeError(navigation_secret))
        )
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(
            chromium,
            stop_error=RuntimeError(stop_secret),
        )

        with self.assertLogs(LOGGER, level=logging.WARNING) as captured:
            result = await client.probe()

        self.assertEqual(len(captured.records), 1)
        self.assertEqual(captured.records[0].levelno, logging.WARNING)
        self.assertEqual(
            captured.records[0].getMessage(),
            "Local Playwright driver shutdown failed",
        )
        log_output = "\n".join(captured.output)
        self.assertNotIn(navigation_secret, log_output)
        self.assertNotIn(stop_secret, log_output)
        self.assertEqual(result.outcome, ProbeOutcome.NAVIGATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertNotIn(navigation_secret, result.error_message or "")
        self.assertNotIn(stop_secret, result.error_message or "")
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_cancellation_is_not_swallowed_and_cleanup_is_attempted(self) -> None:
        goto_started = asyncio.Event()
        browser = FakeBrowser(
            page=FakePage(goto_delay=2.0, goto_started=goto_started)
        )
        chromium = FakeChromium(browser=browser)
        timeouts = BrowserlessTimeouts(
            connect_seconds=0.5,
            navigation_seconds=0.5,
            overall_seconds=2.0,
            cleanup_seconds=0.5,
        )
        client, playwright = make_cdp_method(chromium, timeouts=timeouts)

        task = asyncio.create_task(client.probe())
        await asyncio.wait_for(goto_started.wait(), timeout=1.0)
        task.cancel()

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_authentication_failure_is_sanitized(self) -> None:
        secret = "super-secret-token"
        chromium = FakeChromium(connect_error=RuntimeError(f"401 Unauthorized token={secret}"))
        client, playwright = make_cdp_method(chromium)

        result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.AUTHENTICATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.UNKNOWN)
        self.assertNotIn(secret, result.error_message or "")
        self.assertNotIn(secret, result.error_code or "")
        self.assertEqual(playwright.stop_calls, 1)

    async def test_connection_failure_is_sanitized(self) -> None:
        chromium = FakeChromium(connect_error=RuntimeError("connection refused"))
        client, playwright = make_cdp_method(chromium)

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONNECTION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.UNKNOWN)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_navigation_failure_closes_session(self) -> None:
        browser = FakeBrowser(page=FakePage(goto_error=RuntimeError("net::ERR_NAME_NOT_RESOLVED")))
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(chromium)

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.NAVIGATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_connect_timeout_is_bounded_and_marks_cleanup_unknown(self) -> None:
        chromium = FakeChromium(connect_delay=1.0)
        client, playwright = make_cdp_method(chromium, FAST)

        started = time.perf_counter()
        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()
        elapsed = time.perf_counter() - started

        self.assertEqual(result.outcome, ProbeOutcome.TIMEOUT)
        self.assertEqual(result.cleanup, CleanupOutcome.UNKNOWN)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_partial_acquisition_is_cleaned_up_after_timeout(self) -> None:
        browser = FakeBrowser(page=FakePage(goto_delay=1.0))
        chromium = FakeChromium(browser=browser)
        client, _ = make_cdp_method(chromium, FAST)

        started = time.perf_counter()
        result = await client.probe()
        elapsed = time.perf_counter() - started

        self.assertEqual(result.outcome, ProbeOutcome.TIMEOUT)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(browser.close_calls, 1)
        self.assertLess(elapsed, 1.0)

    async def test_cleanup_failure_is_not_reported_as_success(self) -> None:
        browser = FakeBrowser(
            page=FakePage(title="Example Domain", status=200),
            close_error=RuntimeError("close failed"),
        )
        chromium = FakeChromium(browser=browser)
        client, playwright = make_cdp_method(chromium)

        with self.assertNoLogs(LOGGER, level=logging.WARNING):
            result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CLEANUP_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.FAILED)
        self.assertEqual(result.page_title, "Example Domain")
        self.assertEqual(result.http_status, 200)
        self.assertEqual(browser.close_calls, 1)
        self.assertEqual(playwright.stop_calls, 1)

    async def test_bounded_cleanup_timeout_is_reported(self) -> None:
        browser = FakeBrowser(
            page=FakePage(title="Example Domain", status=200),
            close_delay=1.0,
        )
        chromium = FakeChromium(browser=browser)
        client, _ = make_cdp_method(chromium, FAST)

        started = time.perf_counter()
        result = await client.probe()
        elapsed = time.perf_counter() - started

        self.assertEqual(result.outcome, ProbeOutcome.CLEANUP_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.FAILED)
        self.assertLess(elapsed, 1.0)

    async def test_navigation_and_cleanup_failures_are_both_exposed(self) -> None:
        browser = FakeBrowser(
            page=FakePage(goto_error=RuntimeError("navigation failed")),
            close_error=RuntimeError("close failed"),
        )
        chromium = FakeChromium(browser=browser)
        client, _ = make_cdp_method(chromium)

        result = await client.probe()

        self.assertEqual(result.outcome, ProbeOutcome.NAVIGATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.FAILED)

    async def test_invalid_endpoint_is_rejected_before_factory_or_url_build(self) -> None:
        factory_calls = 0

        async def factory():
            nonlocal factory_calls
            factory_calls += 1
            raise AssertionError("factory must not be called")

        config = BrowserlessConfig(
            api_key=DUMMY_KEY,
            endpoint="ws://production-sfo.browserless.io",
            method="cdp",
        )
        method = CdpMethod(config, playwright_factory=factory)

        with mock.patch(
            "backend.providers.browserless.cdp.client.build_connection_url"
        ) as build:
            result = await method.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONFIGURATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.NOT_REQUIRED)
        self.assertEqual(factory_calls, 0)
        build.assert_not_called()
        self.assertIn("wss://", result.error_message or "")

    def test_connection_url_encodes_token_safely_after_validation(self) -> None:
        synthetic_token = "a b&c=d?"
        url = build_connection_url("wss://production-sfo.browserless.io", synthetic_token)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        self.assertEqual(parts.scheme, "wss")
        self.assertEqual(parts.netloc, "production-sfo.browserless.io")
        self.assertEqual(query["token"], [synthetic_token])

    def test_classification_does_not_return_raw_message(self) -> None:
        secret = "hidden-token"
        cases = [
            (RuntimeError(f"401 token={secret}"), "connect", ProbeOutcome.AUTHENTICATION_ERROR),
            (RuntimeError("connection refused"), "connect", ProbeOutcome.CONNECTION_ERROR),
            (RuntimeError("net::ERR_FAILED"), "navigate", ProbeOutcome.NAVIGATION_ERROR),
            (asyncio.TimeoutError(), "navigate", ProbeOutcome.TIMEOUT),
        ]
        for exc, stage, expected in cases:
            with self.subTest(expected=expected):
                outcome, code, message = classify_exception(exc, stage)
                self.assertEqual(outcome, expected)
                self.assertNotIn(secret, code)
                self.assertNotIn(secret, message)


class FakeMethod:
    def __init__(self, result: MethodProbeResult | BaseException) -> None:
        self._result = result
        self.calls = 0

    async def probe(self) -> MethodProbeResult:
        self.calls += 1
        if isinstance(self._result, BaseException):
            raise self._result
        return self._result


class BrowserlessAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_configuration_does_not_call_method(self) -> None:
        fake = FakeMethod(RuntimeError("must not be called"))
        provider = BrowserlessProvider(
            config=BrowserlessConfig(
                api_key=None,
                endpoint=DEFAULT_ENDPOINT,
                error="BROWSERLESS_API_KEY is not configured.",
            ),
            method=fake,
        )

        result = await provider.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONFIGURATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.NOT_REQUIRED)
        self.assertEqual(result.error_code, "missing_configuration")
        self.assertEqual(fake.calls, 0)
        self.assertFalse(provider.is_ready())
        self.assertIn("BROWSERLESS_API_KEY", provider.config_error() or "")

    async def test_success_is_normalized(self) -> None:
        fake = FakeMethod(
            MethodProbeResult(
                outcome=ProbeOutcome.SUCCESS,
                cleanup=CleanupOutcome.COMPLETED,
                page_title="Example Domain",
                http_status=200,
            )
        )
        provider = BrowserlessProvider(config=READY_CONFIG, method=fake)

        result = await provider.probe()

        self.assertEqual(result.provider, "browserless")
        self.assertEqual(result.outcome, ProbeOutcome.SUCCESS)
        self.assertEqual(result.cleanup, CleanupOutcome.COMPLETED)
        self.assertEqual(result.page_title, "Example Domain")
        self.assertEqual(result.http_status, 200)
        self.assertTrue(provider.is_ready())

    async def test_adapter_delegates_to_configured_method_selection(self) -> None:
        fake = FakeMethod(
            MethodProbeResult(
                outcome=ProbeOutcome.SUCCESS,
                cleanup=CleanupOutcome.COMPLETED,
                page_title="Example Domain",
                http_status=200,
            )
        )
        with mock.patch(
            "backend.providers.browserless.adapter.create_method",
            return_value=fake,
        ) as factory:
            provider = BrowserlessProvider(config=READY_CONFIG)
            result = await provider.probe()

        factory.assert_called_once_with("cdp", READY_CONFIG)
        self.assertEqual(result.outcome, ProbeOutcome.SUCCESS)
        self.assertEqual(fake.calls, 1)

    async def test_invalid_method_is_not_ready_and_is_not_probed(self) -> None:
        fake = FakeMethod(RuntimeError("must not be called"))
        provider = BrowserlessProvider(
            config=BrowserlessConfig(
                api_key=DUMMY_KEY,
                endpoint=DEFAULT_ENDPOINT,
                method="bap",
                error=(
                    "Unsupported BROWSERLESS_METHOD='bap'. "
                    "Implemented methods: cdp."
                ),
            ),
            method=fake,
        )

        self.assertFalse(provider.is_ready())
        result = await provider.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONFIGURATION_ERROR)
        self.assertEqual(fake.calls, 0)
        self.assertIn("Unsupported BROWSERLESS_METHOD", result.error_message or "")

    async def test_invalid_endpoint_is_not_ready_and_method_not_called(self) -> None:
        fake = FakeMethod(RuntimeError("must not be called"))
        provider = BrowserlessProvider(
            config=BrowserlessConfig(
                api_key=DUMMY_KEY,
                endpoint="wss://unknown-server.example",
                method="cdp",
                error="BROWSERLESS_ENDPOINT is not an approved Browserless host.",
            ),
            method=fake,
        )

        self.assertFalse(provider.is_ready())
        result = await provider.probe()

        self.assertEqual(result.outcome, ProbeOutcome.CONFIGURATION_ERROR)
        self.assertEqual(result.cleanup, CleanupOutcome.NOT_REQUIRED)
        self.assertEqual(fake.calls, 0)
        self.assertIn("not an approved", result.error_message or "")

    async def test_failures_are_normalized(self) -> None:
        cases = [
            (ProbeOutcome.AUTHENTICATION_ERROR, ProbeOutcome.AUTHENTICATION_ERROR),
            (ProbeOutcome.CONNECTION_ERROR, ProbeOutcome.CONNECTION_ERROR),
            (ProbeOutcome.NAVIGATION_ERROR, ProbeOutcome.NAVIGATION_ERROR),
            (ProbeOutcome.TIMEOUT, ProbeOutcome.TIMEOUT),
            (ProbeOutcome.CLEANUP_ERROR, ProbeOutcome.CLEANUP_ERROR),
        ]
        for client_outcome, provider_outcome in cases:
            with self.subTest(client_outcome=client_outcome):
                fake = FakeMethod(
                    MethodProbeResult(
                        outcome=client_outcome,
                        cleanup=CleanupOutcome.FAILED
                        if client_outcome == ProbeOutcome.CLEANUP_ERROR
                        else CleanupOutcome.UNKNOWN,
                        error_code="sanitized",
                        error_message="Sanitized provider failure.",
                    )
                )
                provider = BrowserlessProvider(config=READY_CONFIG, method=fake)
                result = await provider.probe()
                self.assertEqual(result.outcome, provider_outcome)
                self.assertEqual(fake.calls, 1)


if __name__ == "__main__":
    unittest.main()
