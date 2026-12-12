"""Validated Pydoll Headful settings for the Texas Board website."""

from __future__ import annotations

from pathlib import Path

from .....engines.pydoll.config import PydollSettings

ORCHESTRATION_DIR = Path(__file__).resolve().parents[4]

TEXAS_PYDOLL_HEADFUL_SETTINGS = PydollSettings(
    execution_mode="headful",
    start_timeout_seconds=20.0,
    navigation_timeout_seconds=60.0,
    element_timeout_seconds=10.0,
    results_timeout_seconds=30.0,
    download_timeout_seconds=90.0,
    turnstile_timeout_seconds=10.0,
    request_pacing_seconds=0.5,
    requires_security_verification=True,
    downloads_root=ORCHESTRATION_DIR / "downloads",
    window_size="1440,900",
)
