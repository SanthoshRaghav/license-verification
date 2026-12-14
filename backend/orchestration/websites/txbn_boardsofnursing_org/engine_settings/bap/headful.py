"""BAP Headful overrides for the Texas Board website."""

from __future__ import annotations

# Supported optional timeout keys: connect_timeout_ms, operation_timeout_ms,
# session_timeout_seconds, server_session_timeout_ms.
# Empty overrides inherit the global BAP configuration.
TEXAS_BAP_HEADFUL_OVERRIDES: dict[str, object] = {}
