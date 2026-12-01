"""Explicit backend configuration loading.

The local ``.env`` file is resolved relative to this module, never the
current working directory. Process environment variables take precedence
over values from the file, so deployment settings are never overridden by
a checked-out ``.env``.

Phase 2 recognises exactly one provider name, ``browserless``. Recognition
is configuration only: it does not mean the provider is implemented,
configured with credentials or reachable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"

PROVIDER_ENV_VAR = "BROWSER_PROVIDER"
DEFAULT_BROWSER_PROVIDER = "browserless"
SUPPORTED_PROVIDERS = frozenset({"browserless"})


class ConfigurationError(RuntimeError):
    """Raised when backend configuration is present but invalid."""


@dataclass(frozen=True)
class Settings:
    """Validated backend settings."""

    browser_provider: str


def load_config(env_file: Path | None = None) -> Settings:
    """Load and validate backend settings.

    ``env_file`` defaults to ``backend/.env`` next to this module. A missing
    file is allowed: the documented default provider still applies. Existing
    process environment values are never replaced (``override=False``).
    """
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    load_dotenv(dotenv_path=path, override=False)

    raw = os.environ.get(PROVIDER_ENV_VAR)
    if raw is None:
        provider = DEFAULT_BROWSER_PROVIDER
    else:
        provider = raw.strip()
        if not provider:
            raise ConfigurationError(
                f"{PROVIDER_ENV_VAR} is set but empty. "
                f"Set it to one of: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )
        if provider not in SUPPORTED_PROVIDERS:
            raise ConfigurationError(
                f"Unsupported {PROVIDER_ENV_VAR}={provider!r}. "
                f"Phase 2 supports only: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )

    return Settings(browser_provider=provider)
