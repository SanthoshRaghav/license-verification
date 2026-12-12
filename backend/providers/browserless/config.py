"""Browserless-specific configuration.

The provider-local ``.env`` is parsed in isolation with ``dotenv_values`` so
it cannot mutate the process environment or affect other providers. Explicit
process environment variables take precedence over the local file.

Required for readiness: ``BROWSERLESS_API_KEY``.
Optional: ``BROWSERLESS_METHOD`` (default ``cdp``) and
``BROWSERLESS_ENDPOINT`` (documented default below).
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

from .selector import supported_methods

PROVIDER_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = PROVIDER_DIR / ".env"

API_KEY_ENV = "BROWSERLESS_API_KEY"
ENDPOINT_ENV = "BROWSERLESS_ENDPOINT"
METHOD_ENV = "BROWSERLESS_METHOD"
DEFAULT_METHOD = "cdp"

# Documented Browserless regional hosts include production-sfo (US West),
# production-lon (Europe UK) and production-ams (Europe Amsterdam).
# Only the currently approved host is allowed for the CDP connection.
DEFAULT_ENDPOINT = "wss://production-sfo.browserless.io/stealth"
CDP_APPROVED_HOSTS = frozenset({"production-sfo.browserless.io"})
CDP_APPROVED_PATHS = frozenset({"", "/", "/stealth"})
CDP_ALLOWED_PORT = 443

# Finite bounds for browser operations. Values are intentionally code
# constants, not remote capability guesses.
DEFAULT_CONNECT_TIMEOUT_SECONDS = 15.0
DEFAULT_NAVIGATION_TIMEOUT_SECONDS = 20.0
DEFAULT_OVERALL_TIMEOUT_SECONDS = 30.0
DEFAULT_CLEANUP_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class BrowserlessTimeouts:
    """Bounded timeouts shared by diagnostics and browser sessions."""

    connect_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS
    navigation_seconds: float = DEFAULT_NAVIGATION_TIMEOUT_SECONDS
    overall_seconds: float = DEFAULT_OVERALL_TIMEOUT_SECONDS
    cleanup_seconds: float = DEFAULT_CLEANUP_TIMEOUT_SECONDS


def validate_cdp_endpoint(endpoint: str) -> str | None:
    """Validate the CDP WebSocket endpoint before any credential is attached.

    Returns a sanitized error message, or ``None`` when the endpoint is
    approved. The message never contains the untrusted endpoint value.
    """
    if not endpoint or not endpoint.strip():
        return f"{ENDPOINT_ENV} is empty."

    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in endpoint):
        return f"{ENDPOINT_ENV} contains invalid whitespace or control characters."
    if "\\" in endpoint:
        return f"{ENDPOINT_ENV} contains an invalid backslash."
    if "?" in endpoint:
        return f"{ENDPOINT_ENV} must not include a query string."
    if "#" in endpoint:
        return f"{ENDPOINT_ENV} must not include a fragment."

    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return f"{ENDPOINT_ENV} is malformed or has an invalid port."

    if parts.scheme != "wss":
        return f"{ENDPOINT_ENV} must use wss:// for the CDP method."
    if not parts.netloc or not parts.hostname:
        return f"{ENDPOINT_ENV} must include an approved Browserless host."
    if parts.username is not None or parts.password is not None:
        return f"{ENDPOINT_ENV} must not include user information."
    if parts.netloc.endswith(":"):
        return f"{ENDPOINT_ENV} is malformed or has an invalid port."
    if port is not None:
        if port != CDP_ALLOWED_PORT:
            return f"{ENDPOINT_ENV} must use port 443 or the default secure port."
        explicit_port = parts.netloc.rsplit(":", 1)[1]
        if explicit_port != str(CDP_ALLOWED_PORT):
            return f"{ENDPOINT_ENV} must use port 443 or the default secure port."

    hostname = parts.hostname
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        return f"{ENDPOINT_ENV} must use an approved Browserless hostname, not an IP address."

    if hostname not in CDP_APPROVED_HOSTS:
        return f"{ENDPOINT_ENV} is not an approved Browserless host."
    if parts.path not in CDP_APPROVED_PATHS:
        return f"{ENDPOINT_ENV} must use the root path or /stealth."
    if parts.query or parts.fragment:
        return f"{ENDPOINT_ENV} must not include a query string or fragment."
    return None


@dataclass(frozen=True)
class BrowserlessConfig:
    """Validated local Browserless settings."""

    api_key: str | None
    endpoint: str
    error: str | None = None
    method: str = DEFAULT_METHOD

    @property
    def ready(self) -> bool:
        """Local readiness only; no remote validation is performed."""
        return (
            self.api_key is not None
            and self.error is None
            and self.method in supported_methods()
            and (
                self.method != "cdp"
                or validate_cdp_endpoint(self.endpoint) is None
            )
        )


def _read_env_file(path: Path) -> tuple[dict[str, str | None], str | None]:
    try:
        if not path.exists():
            return {}, None
        return dict(dotenv_values(path)), None
    except (OSError, UnicodeDecodeError):
        return {}, "Browserless configuration file could not be read."


def _resolve(
    key: str, file_values: dict[str, str | None]
) -> tuple[bool, str | None]:
    """Resolve one key with process environment taking precedence.

    Returns ``(present, value)`` so an explicitly empty key is not confused
    with an absent one.
    """
    if key in os.environ:
        return True, os.environ[key]
    if key in file_values:
        return True, file_values[key]
    return False, None


def load_browserless_config(env_file: Path | None = None) -> BrowserlessConfig:
    """Load Browserless settings without mutating ``os.environ``.

    ``env_file`` defaults to ``backend/providers/browserless/.env`` next to
    this module, never the current working directory. A missing file is fine;
    the documented endpoint and method defaults still apply.
    """
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    file_values, file_error = _read_env_file(path)
    # An unreadable optional file only blocks readiness when the required key
    # is not already supplied by the higher-precedence process environment.
    if file_error is not None and API_KEY_ENV not in os.environ:
        return BrowserlessConfig(api_key=None, endpoint=DEFAULT_ENDPOINT, error=file_error)

    method_present, raw_method = _resolve(METHOD_ENV, file_values)
    method = DEFAULT_METHOD
    if method_present:
        candidate = (raw_method or "").strip()
        implemented = ", ".join(sorted(supported_methods()))
        if not candidate:
            return BrowserlessConfig(
                api_key=None,
                endpoint=DEFAULT_ENDPOINT,
                method="",
                error=f"{METHOD_ENV} is set but empty. Implemented methods: {implemented}.",
            )
        if candidate not in supported_methods():
            return BrowserlessConfig(
                api_key=None,
                endpoint=DEFAULT_ENDPOINT,
                method=candidate,
                error=(
                    f"Unsupported {METHOD_ENV}={candidate!r}. "
                    f"Implemented methods: {implemented}."
                ),
            )
        method = candidate

    endpoint_present, raw_endpoint = _resolve(ENDPOINT_ENV, file_values)
    endpoint = DEFAULT_ENDPOINT
    if endpoint_present:
        candidate = (raw_endpoint or "").strip()
        if not candidate:
            return BrowserlessConfig(
                api_key=None,
                endpoint=DEFAULT_ENDPOINT,
                method=method,
                error=f"{ENDPOINT_ENV} is set but empty. Use a ws:// or wss:// endpoint.",
            )
        endpoint = candidate

    endpoint_error = validate_cdp_endpoint(endpoint) if method == "cdp" else None
    if endpoint_error is not None:
        return BrowserlessConfig(
            api_key=None,
            endpoint=DEFAULT_ENDPOINT,
            method=method,
            error=endpoint_error,
        )

    key_present, raw_key = _resolve(API_KEY_ENV, file_values)
    if not key_present:
        return BrowserlessConfig(
            api_key=None,
            endpoint=endpoint,
            method=method,
            error=f"{API_KEY_ENV} is not configured.",
        )

    api_key = (raw_key or "").strip()
    if not api_key:
        return BrowserlessConfig(
            api_key=None,
            endpoint=endpoint,
            method=method,
            error=f"{API_KEY_ENV} is set but empty.",
        )

    return BrowserlessConfig(api_key=api_key, endpoint=endpoint, method=method)
