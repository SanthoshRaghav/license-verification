"""Minimal Browserless BAP credential and endpoint loading.

The orchestration ``.env`` file is resolved relative to this module, never the
current working directory. Values are parsed in isolation with
``dotenv_values`` so the file does not mutate the process environment. Explicit
process environment variables take precedence over the file.

This module only reads configuration. It does not validate credentials over the
network, construct authenticated URLs, or open a browser session.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

ORCHESTRATION_DIR = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ORCHESTRATION_DIR / ".env"

API_TOKEN_ENV = "BROWSERLESS_API_TOKEN"
ENDPOINT_ENV = "BROWSERLESS_ENDPOINT"


class BAPConfigurationError(RuntimeError):
    """Raised when explicitly requested Browserless BAP configuration is incomplete."""


@dataclass(frozen=True)
class BrowserlessBAPConfig:
    """Minimal Browserless BAP settings read from the orchestration environment."""

    api_token: str = field(repr=False)
    endpoint: str


def _read_env_file(path: Path) -> dict[str, str | None]:
    if not path.exists():
        return {}
    try:
        return dict(dotenv_values(path))
    except (OSError, UnicodeDecodeError):
        raise BAPConfigurationError(
            f"Could not read orchestration environment file: {path.name}."
        ) from None


def _resolve(
    key: str,
    file_values: dict[str, str | None],
) -> tuple[bool, str | None]:
    """Resolve one key with the process environment taking precedence."""
    if key in os.environ:
        return True, os.environ[key]
    if key in file_values:
        return True, file_values[key]
    return False, None


def load_bap_config(env_file: Path | None = None) -> BrowserlessBAPConfig:
    """Load and validate the BAP token and endpoint when explicitly requested.

    A missing or blank setting raises :class:`BAPConfigurationError`. The error
    names the setting and where to configure it without including any value.
    """
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    file_values = _read_env_file(path)

    requirements = (
        (API_TOKEN_ENV, "your Browserless API token"),
        (ENDPOINT_ENV, "the Browserless base connection endpoint"),
    )
    values: dict[str, str] = {}
    issues: list[str] = []
    for key, description in requirements:
        present, raw = _resolve(key, file_values)
        if not present:
            issues.append(
                f"{key} is not configured; set {description} in {path} "
                "or the process environment"
            )
            continue
        value = (raw or "").strip()
        if not value:
            issues.append(
                f"{key} is blank; set {description} in {path} "
                "or the process environment"
            )
            continue
        values[key] = value

    if issues:
        raise BAPConfigurationError(
            "Browserless BAP configuration is incomplete: " + "; ".join(issues) + "."
        )

    return BrowserlessBAPConfig(
        api_token=values[API_TOKEN_ENV],
        endpoint=values[ENDPOINT_ENV],
    )
