"""Browserless BAP configuration and unauthenticated URL construction.

The orchestration ``.env`` file is resolved relative to this module. Values are
read with ``dotenv_values`` so the file does not mutate the process environment.
Explicit process environment variables take precedence.

URL query parameters and SDK connect options are kept separate. The API token
never belongs in the constructed URL; it is passed to the SDK separately.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from dotenv import dotenv_values

ORCHESTRATION_DIR = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ORCHESTRATION_DIR / ".env"

API_TOKEN_ENV = "BROWSERLESS_API_TOKEN"
ENDPOINT_ENV = "BROWSERLESS_ENDPOINT"

# Mirrors the defaults accepted by browserless_bap.Browserless.connect in
# browserless-bap 0.5.0 without importing the SDK in this module.
BAP_DEFAULT_TIMEOUT_MS = 30_000
BAP_DEFAULT_MAX_MESSAGE_SIZE = 256 * 1024**2

_CREDENTIAL_NAMES = frozenset({"auth", "api_key", "apikey", "access_key", "accesskey"})
_CREDENTIAL_MARKERS = ("token", "secret", "password", "authorization", "credential")


class BAPConfigurationError(RuntimeError):
    """Raised when explicitly requested Browserless BAP configuration is invalid."""


@dataclass(frozen=True)
class BAPSDKOptions:
    """Browserless SDK connect options, separate from connection URL parameters.

    Only options accepted by ``browserless_bap.Browserless.connect`` in
    browserless-bap 0.5.0 are represented; page methods remain out of scope.
    """

    timeout: float = BAP_DEFAULT_TIMEOUT_MS
    connect_timeout: float | None = None
    max_message_size: int | None = BAP_DEFAULT_MAX_MESSAGE_SIZE

    def as_connect_kwargs(self) -> dict[str, float | int | None]:
        """Return keyword arguments accepted by ``Browserless.connect``."""
        return {
            "timeout": self.timeout,
            "connect_timeout": self.connect_timeout,
            "max_message_size": self.max_message_size,
        }


@dataclass(frozen=True)
class BrowserlessBAPConfig:
    """Minimal Browserless BAP settings read from the orchestration environment."""

    api_token: str = field(repr=False)
    endpoint: str = field(repr=False)
    sdk_options: BAPSDKOptions = field(default_factory=BAPSDKOptions)

    def connection_url(
        self,
        endpoint_path: str,
        query_parameters: Mapping[str, str] | None = None,
    ) -> str:
        """Build an unauthenticated connection URL for an explicit endpoint path."""
        return build_connection_url(self.endpoint, endpoint_path, query_parameters)


def load_bap_config(env_file: Path | None = None) -> BrowserlessBAPConfig:
    """Load and validate the BAP token and endpoint when explicitly requested.

    A missing or blank setting raises :class:`BAPConfigurationError` without
    including any configured value.
    """
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    file_values: dict[str, str | None] = {}
    if path.exists():
        try:
            file_values = dict(dotenv_values(path))
        except (OSError, UnicodeDecodeError):
            raise BAPConfigurationError(
                f"Could not read orchestration environment file: {path.name}."
            ) from None

    values: dict[str, str] = {}
    issues: list[str] = []
    for key, description in (
        (API_TOKEN_ENV, "your Browserless API token"),
        (ENDPOINT_ENV, "the Browserless base connection endpoint"),
    ):
        present = key in os.environ or key in file_values
        raw = os.environ[key] if key in os.environ else file_values.get(key)
        value = (raw or "").strip()
        if not present:
            issues.append(
                f"{key} is not configured; set {description} in {path} "
                "or the process environment"
            )
        elif not value:
            issues.append(
                f"{key} is blank; set {description} in {path} "
                "or the process environment"
            )
        else:
            values[key] = value

    if issues:
        raise BAPConfigurationError(
            "Browserless BAP configuration is incomplete: " + "; ".join(issues) + "."
        )
    return BrowserlessBAPConfig(
        api_token=values[API_TOKEN_ENV],
        endpoint=values[ENDPOINT_ENV],
    )


def build_connection_url(
    endpoint: str,
    endpoint_path: str,
    query_parameters: Mapping[str, str] | None = None,
) -> str:
    """Build an unauthenticated Browserless connection URL.

    Existing path and query components are preserved unless explicitly replaced
    or extended. The API token must be passed separately to the SDK.
    """
    text = (endpoint or "").strip()
    if not text:
        raise BAPConfigurationError(f"{ENDPOINT_ENV} is blank.")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in text) or "\\" in text:
        raise BAPConfigurationError(f"{ENDPOINT_ENV} contains invalid characters.")

    try:
        parts = urlsplit(text)
        hostname = parts.hostname
        _ = parts.port
    except ValueError:
        raise BAPConfigurationError(
            f"{ENDPOINT_ENV} is malformed or has an invalid port."
        ) from None

    if parts.scheme.lower() != "wss":
        raise BAPConfigurationError(f"{ENDPOINT_ENV} must use wss://.")
    if not hostname:
        raise BAPConfigurationError(f"{ENDPOINT_ENV} must include a host.")
    if parts.username is not None or parts.password is not None:
        raise BAPConfigurationError(f"{ENDPOINT_ENV} must not include credentials.")
    if parts.netloc.endswith(":"):
        raise BAPConfigurationError(f"{ENDPOINT_ENV} has an invalid port.")
    if parts.fragment:
        raise BAPConfigurationError(f"{ENDPOINT_ENV} must not include a fragment.")

    if not isinstance(endpoint_path, str):
        raise BAPConfigurationError("The endpoint path must be a string.")
    path = endpoint_path.strip()
    if (
        any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in path)
        or "\\" in path
        or "?" in path
        or "#" in path
    ):
        raise BAPConfigurationError("The endpoint path contains invalid characters.")
    if path and not path.startswith("/"):
        raise BAPConfigurationError("The endpoint path must start with '/'.")
    if not path:
        path = parts.path
    elif parts.path not in ("", "/") and parts.path != path:
        raise BAPConfigurationError("The endpoint paths conflict.")
    if not path:
        raise BAPConfigurationError("An endpoint path is required.")

    pairs = list(parse_qsl(parts.query, keep_blank_values=True))
    seen = {_query_key(key, value) for key, value in pairs}
    if query_parameters is None:
        query_parameters = {}
    if not isinstance(query_parameters, Mapping):
        raise BAPConfigurationError("Query parameters must be a mapping of strings.")
    for key, value in query_parameters.items():
        normalized_key = _query_key(key, value)
        if normalized_key in seen:
            raise BAPConfigurationError(
                f"Query parameter {key!r} is already present in the configured "
                "endpoint; remove one to avoid ambiguity."
            )
        seen.add(normalized_key)
        pairs.append((key, value))

    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(pairs), ""))


def _query_key(key: object, value: object) -> str:
    """Validate one query pair and return its normalized comparison key."""
    if not isinstance(key, str) or not isinstance(value, str):
        raise BAPConfigurationError("Query names and values must be strings.")
    if not key or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in key):
        raise BAPConfigurationError("Query names must be non-blank and plain.")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise BAPConfigurationError("Query values must not contain control characters.")

    normalized_key = unquote(key).strip().casefold().replace("-", "_")
    if normalized_key in _CREDENTIAL_NAMES or any(
        marker in normalized_key for marker in _CREDENTIAL_MARKERS
    ):
        raise BAPConfigurationError("Query parameters must not include credentials.")
    return normalized_key
