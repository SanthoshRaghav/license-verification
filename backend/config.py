"""Explicit common backend configuration loading.

The local ``.env`` file is resolved relative to this module, never the
current working directory. Values are parsed in isolation with
``dotenv_values`` so the file does not mutate the process environment.
Explicit process environment variables take precedence over the file.

Provider names are owned by the selector registration, so this module and
the selector cannot drift apart. Phase 3 implements only ``browserless``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from .providers.selector import supported_providers

BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"

PROVIDER_ENV_VAR = "BROWSER_PROVIDER"
DEFAULT_BROWSER_PROVIDER = "browserless"
SUPPORTED_PROVIDERS = supported_providers()

ENABLE_PROVIDER_CONNECTION_TEST_ENV = "ENABLE_PROVIDER_CONNECTION_TEST"
DEFAULT_ENABLE_PROVIDER_CONNECTION_TEST = False


class ConfigurationError(RuntimeError):
    """Raised when backend configuration is present but invalid."""


@dataclass(frozen=True)
class Settings:
    """Validated common backend settings."""

    browser_provider: str
    enable_provider_connection_test: bool = DEFAULT_ENABLE_PROVIDER_CONNECTION_TEST


def _parse_bool_setting(key: str, raw: str | None) -> bool:
    """Parse a strict true/false setting without echoing untrusted input."""
    value = (raw or "").strip().lower()
    if value == "true":
        return True
    if value == "false":
        return False
    raise ConfigurationError(f"{key} must be 'true' or 'false'.")


def _read_env_file(path: Path) -> dict[str, str | None]:
    if not path.exists():
        return {}
    try:
        return dict(dotenv_values(path))
    except (OSError, UnicodeDecodeError):
        raise ConfigurationError(
            f"Could not read configuration file: {path.name}."
        ) from None


def load_config(env_file: Path | None = None) -> Settings:
    """Load and validate common settings.

    ``env_file`` defaults to ``backend/.env`` next to this module. A missing
    file is allowed: the documented default provider still applies. Existing
    process environment values take precedence over the file.
    """
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    file_values = _read_env_file(path)

    if PROVIDER_ENV_VAR in os.environ:
        raw: str | None = os.environ[PROVIDER_ENV_VAR]
        present = True
    elif PROVIDER_ENV_VAR in file_values:
        raw = file_values[PROVIDER_ENV_VAR]
        present = True
    else:
        raw = None
        present = False

    if not present:
        provider = DEFAULT_BROWSER_PROVIDER
    else:
        provider = (raw or "").strip()
        if not provider:
            raise ConfigurationError(
                f"{PROVIDER_ENV_VAR} is set but empty. "
                f"Set it to one of: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )
        if provider not in SUPPORTED_PROVIDERS:
            raise ConfigurationError(
                f"Unsupported {PROVIDER_ENV_VAR}={provider!r}. "
                f"Implemented providers: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )

    if ENABLE_PROVIDER_CONNECTION_TEST_ENV in os.environ:
        flag_present = True
        raw_flag: str | None = os.environ[ENABLE_PROVIDER_CONNECTION_TEST_ENV]
    elif ENABLE_PROVIDER_CONNECTION_TEST_ENV in file_values:
        flag_present = True
        raw_flag = file_values[ENABLE_PROVIDER_CONNECTION_TEST_ENV]
    else:
        flag_present = False
        raw_flag = None

    if flag_present:
        enable_connection_test = _parse_bool_setting(
            ENABLE_PROVIDER_CONNECTION_TEST_ENV,
            raw_flag,
        )
    else:
        enable_connection_test = DEFAULT_ENABLE_PROVIDER_CONNECTION_TEST

    return Settings(
        browser_provider=provider,
        enable_provider_connection_test=enable_connection_test,
    )
