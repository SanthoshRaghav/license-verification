"""Common configuration and explicit provider selection tests."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.config import (
    ConfigurationError,
    DEFAULT_BROWSER_PROVIDER,
    DEFAULT_ENABLE_PROVIDER_CONNECTION_TEST,
    ENABLE_PROVIDER_CONNECTION_TEST_ENV,
    SUPPORTED_PROVIDERS,
    load_config,
)
from backend.providers.selector import (
    UnknownProviderError,
    create_provider,
    supported_providers,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _missing_env_file() -> Path:
    handle, name = tempfile.mkstemp(prefix="lv-missing-", suffix=".env")
    os.close(handle)
    path = Path(name)
    path.unlink()
    return path


class CommonConfigTests(unittest.TestCase):
    def test_default_provider_is_browserless(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = load_config(env_file=_missing_env_file())
        self.assertEqual(settings.browser_provider, DEFAULT_BROWSER_PROVIDER)

    def test_explicit_browserless(self) -> None:
        with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": "browserless"}, clear=True):
            settings = load_config(env_file=_missing_env_file())
        self.assertEqual(settings.browser_provider, "browserless")

    def test_whitespace_is_trimmed(self) -> None:
        with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": "  browserless  "}, clear=True):
            settings = load_config(env_file=_missing_env_file())
        self.assertEqual(settings.browser_provider, "browserless")

    def test_empty_provider_is_rejected(self) -> None:
        with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": "   "}, clear=True):
            with self.assertRaises(ConfigurationError):
                load_config(env_file=_missing_env_file())

    def test_unsupported_provider_is_rejected(self) -> None:
        for name in ("browserbase", "pydoll", "unknown"):
            with self.subTest(name=name):
                with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": name}, clear=True):
                    with self.assertRaises(ConfigurationError):
                        load_config(env_file=_missing_env_file())

    def test_process_environment_precedes_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER=browserless\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": "browserbase"}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_config(env_file=env_file)

    def test_bare_env_file_key_is_rejected_as_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_config(env_file=env_file)

    def test_env_file_used_when_process_environment_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER=browserless\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                settings = load_config(env_file=env_file)
        self.assertEqual(settings.browser_provider, "browserless")

    def test_empty_process_environment_does_not_fall_back_to_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER=browserless\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"BROWSER_PROVIDER": ""}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_config(env_file=env_file)

    def test_empty_env_file_value_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER=\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_config(env_file=env_file)

    def test_default_env_path_is_module_relative(self) -> None:
        from backend import config

        self.assertTrue(config.DEFAULT_ENV_FILE.is_absolute())
        self.assertEqual(config.DEFAULT_ENV_FILE.parent, Path(config.__file__).resolve().parent)
        self.assertEqual(config.DEFAULT_ENV_FILE.name, ".env")

    def test_connection_test_flag_defaults_false_when_absent(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = load_config(env_file=_missing_env_file())
        self.assertFalse(settings.enable_provider_connection_test)
        self.assertFalse(DEFAULT_ENABLE_PROVIDER_CONNECTION_TEST)

    def test_connection_test_flag_accepts_explicit_true_and_false(self) -> None:
        for raw, expected in (("true", True), ("false", False)):
            with self.subTest(raw=raw):
                with tempfile.TemporaryDirectory() as tmp:
                    env_file = Path(tmp) / ".env"
                    env_file.write_text(
                        f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}={raw}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.dict(os.environ, {}, clear=True):
                        settings = load_config(env_file=env_file)
                self.assertEqual(settings.enable_provider_connection_test, expected)

    def test_connection_test_flag_is_case_insensitive_and_trimmed(self) -> None:
        for raw, expected in (("  TrUe  ", True), ("  FaLsE  ", False)):
            with self.subTest(raw=raw):
                with tempfile.TemporaryDirectory() as tmp:
                    env_file = Path(tmp) / ".env"
                    env_file.write_text(
                        f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}={raw}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.dict(os.environ, {}, clear=True):
                        settings = load_config(env_file=env_file)
                self.assertEqual(settings.enable_provider_connection_test, expected)

    def test_empty_or_invalid_connection_test_flag_is_rejected(self) -> None:
        for raw in ("", "   ", "yes", "1", "on"):
            with self.subTest(raw=raw):
                with tempfile.TemporaryDirectory() as tmp:
                    env_file = Path(tmp) / ".env"
                    env_file.write_text(
                        f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}={raw}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.dict(os.environ, {}, clear=True):
                        with self.assertRaises(ConfigurationError) as raised:
                            load_config(env_file=env_file)
                self.assertIn("must be 'true' or 'false'", str(raised.exception))
                self.assertNotIn(raw or "<empty>", str(raised.exception))

    def test_bare_connection_test_flag_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_config(env_file=env_file)

    def test_connection_test_flag_uses_process_environment_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}=true\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {ENABLE_PROVIDER_CONNECTION_TEST_ENV: "false"},
                clear=True,
            ):
                settings = load_config(env_file=env_file)
        self.assertFalse(settings.enable_provider_connection_test)

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}=false\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {ENABLE_PROVIDER_CONNECTION_TEST_ENV: "true"},
                clear=True,
            ):
                settings = load_config(env_file=env_file)
        self.assertTrue(settings.enable_provider_connection_test)

    def test_connection_test_flag_uses_file_when_process_environment_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"{ENABLE_PROVIDER_CONNECTION_TEST_ENV}=true\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                settings = load_config(env_file=env_file)
        self.assertTrue(settings.enable_provider_connection_test)

    def test_common_env_does_not_mutate_process_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("BROWSER_PROVIDER=browserless\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                load_config(env_file=env_file)
                self.assertNotIn("BROWSER_PROVIDER", os.environ)


class SelectorTests(unittest.TestCase):
    def test_supported_providers_are_synchronized(self) -> None:
        self.assertEqual(SUPPORTED_PROVIDERS, supported_providers())
        self.assertEqual(supported_providers(), frozenset({"browserless"}))

    def test_browserless_is_selected_explicitly(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            provider = create_provider("browserless")
        self.assertEqual(provider.name, "browserless")

    def test_unknown_providers_fail_without_fallback(self) -> None:
        for name in ("browserbase", "pydoll", "something-else"):
            with self.subTest(name=name):
                with self.assertRaises(UnknownProviderError):
                    create_provider(name)

    def test_future_provider_packages_do_not_exist(self) -> None:
        self.assertIsNone(importlib.util.find_spec("backend.providers.browserbase"))
        self.assertIsNone(importlib.util.find_spec("backend.providers.pydoll"))

    def test_selector_does_not_import_vendor_code_eagerly(self) -> None:
        code = (
            "import sys; import backend.providers.selector; "
            "print('backend.providers.browserless' in sys.modules, "
            "'playwright' in sys.modules)"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False False")


if __name__ == "__main__":
    unittest.main()
