"""FastAPI integration tests for health, Connection Test API, docs and static serving."""

from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import backend.main as main
from backend.config import Settings
from backend.providers.contract import (
    CleanupOutcome,
    ProbeOutcome,
    ProbeResult,
)
from backend.providers.selector import UnknownProviderError

REPO_ROOT = Path(__file__).resolve().parent.parent
CONNECTION_TEST_PATH = "/api/providers/test-connection"
OLD_PROBE_PATH = "/api/providers/probe"


class FakeProvider:
    def __init__(
        self,
        result: ProbeResult | None = None,
        ready: bool = True,
        error: str | None = None,
        raises: BaseException | None = None,
    ) -> None:
        self._result = result
        self._ready = ready
        self._error = error
        self._raises = raises
        self.probe_calls = 0

    def is_ready(self) -> bool:
        return self._ready

    def config_error(self) -> str | None:
        return self._error

    async def probe(self) -> ProbeResult:
        self.probe_calls += 1
        if self._raises is not None:
            raise self._raises
        assert self._result is not None
        return self._result


def make_result(
    outcome: ProbeOutcome,
    cleanup: CleanupOutcome,
    *,
    title: str | None = None,
    status: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> ProbeResult:
    return ProbeResult(
        provider="browserless",
        outcome=outcome,
        cleanup=cleanup,
        page_title=title,
        http_status=status,
        error_code=error_code,
        error_message=error_message,
    )


def make_client(
    provider: FakeProvider | None = None,
    *,
    enabled: bool,
    provider_factory=None,
) -> TestClient:
    if provider_factory is None:
        if provider is None:
            provider = FakeProvider(ready=True)
        provider_factory = lambda: provider

    app = main.create_app(
        Settings(
            browser_provider="browserless",
            enable_provider_connection_test=enabled,
        ),
        provider_factory=provider_factory,
    )
    return TestClient(app)


class ApiTests(unittest.TestCase):
    def _client(
        self,
        provider: FakeProvider | None = None,
        *,
        enabled: bool,
        provider_factory=None,
    ) -> TestClient:
        client = make_client(
            provider,
            enabled=enabled,
            provider_factory=provider_factory,
        )
        self.addCleanup(client.close)
        return client

    def test_health_exact_keys_in_both_modes_without_probe(self) -> None:
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                provider = FakeProvider(ready=True)
                client = self._client(provider, enabled=enabled)
                response = client.get("/api/health")

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json(),
                    {
                        "status": "ok",
                        "browser_provider": "browserless",
                        "provider_ready": True,
                    },
                )
                self.assertIsInstance(response.json()["provider_ready"], bool)
                self.assertEqual(provider.probe_calls, 0)

    def test_health_ready_true_with_real_valid_local_config_without_network(self) -> None:
        from backend.providers.browserless.adapter import BrowserlessProvider
        from backend.providers.browserless.config import (
            DEFAULT_ENDPOINT,
            BrowserlessConfig,
        )

        provider = BrowserlessProvider(
            config=BrowserlessConfig(
                api_key="dummy-local-key",
                endpoint=DEFAULT_ENDPOINT,
            )
        )
        client = self._client(provider, enabled=False)

        response = client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["provider_ready"], True)

    def test_health_ready_false_without_credentials_in_both_modes(self) -> None:
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                provider = FakeProvider(
                    ready=False,
                    error="BROWSERLESS_API_KEY is not configured.",
                )
                client = self._client(provider, enabled=enabled)
                response = client.get("/api/health")

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["provider_ready"], False)
                self.assertEqual(provider.probe_calls, 0)

    def test_health_survives_unknown_provider_in_both_modes(self) -> None:
        def raising_factory():
            raise UnknownProviderError("unsupported")

        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                client = self._client(
                    enabled=enabled,
                    provider_factory=raising_factory,
                )
                response = client.get("/api/health")

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["provider_ready"], False)

    def test_disabled_connection_test_route_is_absent_and_never_probes(self) -> None:
        provider = FakeProvider(ready=True)
        client = self._client(provider, enabled=False)

        response = client.post(CONNECTION_TEST_PATH)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(provider.probe_calls, 0)

        schema = client.get("/openapi.json").json()
        self.assertNotIn(CONNECTION_TEST_PATH, schema["paths"])

    def test_old_route_is_404_in_both_modes_without_probing(self) -> None:
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                provider = FakeProvider(ready=True)
                client = self._client(provider, enabled=enabled)
                response = client.post(OLD_PROBE_PATH)

                self.assertEqual(response.status_code, 404)
                self.assertEqual(provider.probe_calls, 0)

                schema = client.get("/openapi.json").json()
                self.assertNotIn(OLD_PROBE_PATH, schema["paths"])

    def test_enabled_connection_test_success_contract(self) -> None:
        result = make_result(
            ProbeOutcome.SUCCESS,
            CleanupOutcome.COMPLETED,
            title="Example Domain",
            status=200,
        )
        provider = FakeProvider(result=result)
        client = self._client(provider, enabled=True)

        response = client.post(CONNECTION_TEST_PATH)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "provider": "browserless",
                "outcome": "success",
                "page_title": "Example Domain",
                "http_status": 200,
                "error_code": None,
                "error_message": None,
                "cleanup": "completed",
            },
        )
        self.assertEqual(provider.probe_calls, 1)

    def test_enabled_connection_test_is_documented_without_old_route(self) -> None:
        client = self._client(FakeProvider(ready=True), enabled=True)
        response = client.get("/openapi.json")

        self.assertEqual(response.status_code, 200)
        schema = response.json()
        operation = schema["paths"][CONNECTION_TEST_PATH]["post"]
        self.assertEqual(operation["summary"], "Connection Test API")
        self.assertNotIn("requestBody", operation)
        self.assertNotIn(OLD_PROBE_PATH, schema["paths"])

    def test_status_mapping(self) -> None:
        cases = [
            (ProbeOutcome.SUCCESS, CleanupOutcome.COMPLETED, 200),
            (ProbeOutcome.SUCCESS, CleanupOutcome.NOT_REQUIRED, 200),
            (ProbeOutcome.SUCCESS, CleanupOutcome.UNKNOWN, 502),
            (ProbeOutcome.CONFIGURATION_ERROR, CleanupOutcome.NOT_REQUIRED, 503),
            (ProbeOutcome.AUTHENTICATION_ERROR, CleanupOutcome.UNKNOWN, 502),
            (ProbeOutcome.CONNECTION_ERROR, CleanupOutcome.UNKNOWN, 502),
            (ProbeOutcome.NAVIGATION_ERROR, CleanupOutcome.COMPLETED, 502),
            (ProbeOutcome.TIMEOUT, CleanupOutcome.COMPLETED, 504),
            (ProbeOutcome.CLEANUP_ERROR, CleanupOutcome.FAILED, 502),
            (ProbeOutcome.PROVIDER_ERROR, CleanupOutcome.UNKNOWN, 502),
        ]
        for outcome, cleanup, expected_status in cases:
            with self.subTest(outcome=outcome, cleanup=cleanup):
                provider = FakeProvider(
                    result=make_result(
                        outcome,
                        cleanup,
                        error_code="sanitized",
                        error_message="Sanitized failure.",
                    )
                )
                client = self._client(provider, enabled=True)
                response = client.post(CONNECTION_TEST_PATH)
                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(provider.probe_calls, 1)

    def test_missing_configuration_is_503(self) -> None:
        result = make_result(
            ProbeOutcome.CONFIGURATION_ERROR,
            CleanupOutcome.NOT_REQUIRED,
            error_code="missing_configuration",
            error_message="BROWSERLESS_API_KEY is not configured.",
        )
        provider = FakeProvider(
            result=result,
            ready=False,
            error=result.error_message,
        )
        client = self._client(provider, enabled=True)

        response = client.post(CONNECTION_TEST_PATH)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["outcome"], "configuration_error")
        self.assertEqual(response.json()["cleanup"], "not_required")
        self.assertEqual(provider.probe_calls, 1)

    def test_unknown_provider_connection_test_is_503(self) -> None:
        def raising_factory():
            raise UnknownProviderError("unsupported")

        client = self._client(
            enabled=True,
            provider_factory=raising_factory,
        )
        response = client.post(CONNECTION_TEST_PATH)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error_code"], "provider_unavailable")
        self.assertEqual(response.json()["outcome"], "configuration_error")

    def test_invalid_endpoint_health_false_and_connection_test_503_sanitized(self) -> None:
        from backend.providers.browserless.adapter import BrowserlessProvider
        from backend.providers.browserless.config import BrowserlessConfig

        provider = BrowserlessProvider(
            config=BrowserlessConfig(
                api_key="dummy-key",
                endpoint="wss://unknown-server.example",
                method="cdp",
                error="BROWSERLESS_ENDPOINT is not an approved Browserless host.",
            )
        )
        client = self._client(provider, enabled=True)

        health = client.get("/api/health")
        response = client.post(CONNECTION_TEST_PATH)

        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["provider_ready"], False)
        self.assertEqual(response.status_code, 503)
        body = response.json()
        self.assertEqual(body["outcome"], "configuration_error")
        self.assertEqual(body["cleanup"], "not_required")
        self.assertEqual(body["error_code"], "missing_configuration")
        self.assertNotIn("unknown-server.example", response.text)

    def test_unexpected_exception_is_sanitized(self) -> None:
        secret = "secret-token-value"
        provider = FakeProvider(raises=RuntimeError(f"401 token={secret}"))
        client = self._client(provider, enabled=True)

        response = client.post(CONNECTION_TEST_PATH)

        self.assertEqual(response.status_code, 502)
        self.assertNotIn(secret, response.text)
        self.assertEqual(response.json()["error_code"], "provider_error")
        self.assertEqual(response.json()["cleanup"], "unknown")

    def test_development_docs_are_enabled_in_both_modes(self) -> None:
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                client = self._client(FakeProvider(ready=True), enabled=enabled)
                for path in ("/docs", "/redoc"):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("text/html", response.headers["content-type"])
                self.assertEqual(client.get("/openapi.json").status_code, 200)

    def test_frontend_entry_point_is_served(self) -> None:
        client = self._client(FakeProvider(ready=True), enabled=False)
        response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("<title>License Verification</title>", response.text)
        self.assertIn('href="style.css"', response.text)
        self.assertIn('src="script.js"', response.text)

    def test_static_assets_are_unchanged_bytes(self) -> None:
        client = self._client(FakeProvider(ready=True), enabled=False)
        for name, content_type in (("style.css", "text/css"), ("script.js", "javascript")):
            with self.subTest(name=name):
                response = client.get(f"/{name}")
                self.assertEqual(response.status_code, 200)
                self.assertIn(content_type, response.headers["content-type"])
                self.assertEqual(
                    response.content,
                    (REPO_ROOT / "frontend" / name).read_bytes(),
                )

    def test_unknown_api_route_is_404_not_frontend_html(self) -> None:
        client = self._client(FakeProvider(ready=True), enabled=False)
        response = client.get("/api/unknown")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("<html", response.text.lower())

    def test_backend_and_env_paths_are_not_exposed(self) -> None:
        client = self._client(FakeProvider(ready=True), enabled=False)
        for path in (
            "/backend/main.py",
            "/backend/config.py",
            "/backend/providers/browserless/.env",
            "/backend/providers/browserless/config.py",
        ):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("FastAPI", response.text)
                self.assertNotIn("BROWSERLESS_API_KEY", response.text)


if __name__ == "__main__":
    unittest.main()
