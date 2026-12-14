"""Browserless BAP configuration and unauthenticated URL construction.

The orchestration ``.env`` file is resolved relative to this module. Values are
read with ``dotenv_values`` so the file does not mutate the process environment.
Explicit process environment variables take precedence.

URL query parameters and SDK connect options are kept separate. The API token
never belongs in the constructed URL; it is passed to the SDK separately.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from dotenv import dotenv_values

ORCHESTRATION_DIR = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ORCHESTRATION_DIR / ".env"

API_TOKEN_ENV = "BROWSERLESS_API_TOKEN"
ENDPOINT_ENV = "BROWSERLESS_ENDPOINT"
OPERATION_TIMEOUT_ENV = "BROWSERLESS_OPERATION_TIMEOUT_MS"
CONNECT_TIMEOUT_ENV = "BROWSERLESS_CONNECT_TIMEOUT_MS"
SESSION_TIMEOUT_ENV = "BROWSERLESS_SESSION_TIMEOUT_SECONDS"
SERVER_SESSION_TIMEOUT_ENV = "BROWSERLESS_SERVER_SESSION_TIMEOUT_MS"

# Approved initial limits. The server-side default stays within the Free
# plan's maximum session duration and leaves cleanup margin.
BAP_DEFAULT_TIMEOUT_MS = 30_000
BAP_DEFAULT_CONNECT_TIMEOUT_MS = 15_000
BAP_DEFAULT_SESSION_TIMEOUT_SECONDS = 60.0
BAP_DEFAULT_SERVER_SESSION_TIMEOUT_MS = 80_000
# SDK cleanup can wait 5s for page tasks plus 5s for WebSocket closure.
BAP_MIN_CLEANUP_MARGIN_MS = 10_000
BAP_DEFAULT_MAX_MESSAGE_SIZE = 256 * 1024**2

_CREDENTIAL_NAMES = frozenset({"auth", "api_key", "apikey", "access_key", "accesskey"})
_CREDENTIAL_MARKERS = ("token", "secret", "password", "authorization", "credential")
_TIMEOUT_OVERRIDE_KEYS = frozenset(
    {
        "connect_timeout_ms",
        "operation_timeout_ms",
        "session_timeout_seconds",
        "server_session_timeout_ms",
    }
)


class BAPConfigurationError(RuntimeError):
    """Raised when explicitly requested Browserless BAP configuration is invalid."""


@dataclass(frozen=True)
class BAPSDKOptions:
    """Browserless SDK connect options, separate from connection URL parameters.

    Only options accepted by ``browserless_bap.Browserless.connect`` in
    browserless-bap 0.5.0 are represented; page methods remain out of scope.
    """

    timeout: float = BAP_DEFAULT_TIMEOUT_MS
    connect_timeout: float | None = BAP_DEFAULT_CONNECT_TIMEOUT_MS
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
    session_timeout_seconds: float = BAP_DEFAULT_SESSION_TIMEOUT_SECONDS
    server_session_timeout_ms: int = BAP_DEFAULT_SERVER_SESSION_TIMEOUT_MS

    def __post_init__(self) -> None:
        for label, value in (
            ("Operation timeout", self.sdk_options.timeout),
            ("Session timeout", self.session_timeout_seconds),
        ):
            if (
                not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise BAPConfigurationError(
                    f"{label} must be a positive finite number."
                )
        connect_timeout = self.sdk_options.connect_timeout
        if connect_timeout is not None and (
            not isinstance(connect_timeout, (int, float))
            or not math.isfinite(connect_timeout)
            or connect_timeout <= 0
        ):
            raise BAPConfigurationError(
                "Connection timeout must be a positive finite number."
            )
        if (
            not isinstance(self.server_session_timeout_ms, int)
            or self.server_session_timeout_ms <= 0
        ):
            raise BAPConfigurationError(
                "Server session timeout must be a positive integer."
            )
        if (
            self.server_session_timeout_ms
            < self.session_timeout_seconds * 1_000 + BAP_MIN_CLEANUP_MARGIN_MS
        ):
            raise BAPConfigurationError(
                "Server session timeout must exceed the per-record session "
                f"timeout by at least {BAP_MIN_CLEANUP_MARGIN_MS} ms."
            )

    def connection_url(
        self,
        endpoint_path: str,
        query_parameters: Mapping[str, str] | None = None,
    ) -> str:
        """Build an unauthenticated connection URL for an explicit endpoint path."""
        return build_connection_url(self.endpoint, endpoint_path, query_parameters)


def resolve_bap_config(
    base: BrowserlessBAPConfig,
    overrides: Mapping[str, object],
) -> BrowserlessBAPConfig:
    """Apply optional website-specific overrides to a global BAP config."""
    unsupported = set(overrides) - _TIMEOUT_OVERRIDE_KEYS
    if unsupported:
        raise BAPConfigurationError(
            "Unsupported BAP override keys: "
            f"{', '.join(sorted(map(str, unsupported)))}. "
            f"Supported keys: {', '.join(sorted(_TIMEOUT_OVERRIDE_KEYS))}."
        )
    for key, value in overrides.items():
        if value is None:
            raise BAPConfigurationError(f"{key} must not be None.")
        if isinstance(value, bool):
            raise BAPConfigurationError(f"{key} must not be a boolean.")

    sdk_options = replace(
        base.sdk_options,
        timeout=overrides.get("operation_timeout_ms", base.sdk_options.timeout),
        connect_timeout=overrides.get(
            "connect_timeout_ms", base.sdk_options.connect_timeout
        ),
    )
    return replace(
        base,
        sdk_options=sdk_options,
        session_timeout_seconds=overrides.get(
            "session_timeout_seconds", base.session_timeout_seconds
        ),
        server_session_timeout_ms=overrides.get(
            "server_session_timeout_ms", base.server_session_timeout_ms
        ),
    )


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

    def timeout_value(key: str, default: float, *, integer: bool = False) -> float:
        if key not in os.environ and key not in file_values:
            return default
        raw = os.environ[key] if key in os.environ else file_values.get(key)
        try:
            value = float((raw or "").strip())
        except ValueError:
            raise BAPConfigurationError(f"{key} must be a positive number.") from None
        if (
            not math.isfinite(value)
            or value <= 0
            or (integer and not value.is_integer())
        ):
            raise BAPConfigurationError(f"{key} must be a positive finite number.")
        return value

    operation_timeout_ms = timeout_value(
        OPERATION_TIMEOUT_ENV, BAP_DEFAULT_TIMEOUT_MS
    )
    connect_timeout_ms = timeout_value(
        CONNECT_TIMEOUT_ENV, BAP_DEFAULT_CONNECT_TIMEOUT_MS
    )
    session_timeout_seconds = timeout_value(
        SESSION_TIMEOUT_ENV, BAP_DEFAULT_SESSION_TIMEOUT_SECONDS
    )
    server_session_timeout_ms = int(
        timeout_value(
            SERVER_SESSION_TIMEOUT_ENV,
            BAP_DEFAULT_SERVER_SESSION_TIMEOUT_MS,
            integer=True,
        )
    )

    return BrowserlessBAPConfig(
        api_token=values[API_TOKEN_ENV],
        endpoint=values[ENDPOINT_ENV],
        sdk_options=BAPSDKOptions(
            timeout=operation_timeout_ms,
            connect_timeout=connect_timeout_ms,
        ),
        session_timeout_seconds=session_timeout_seconds,
        server_session_timeout_ms=server_session_timeout_ms,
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
