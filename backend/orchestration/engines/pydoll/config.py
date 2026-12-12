"""Pydoll engine defaults, separate from website settings and secrets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PydollSettings:
    """Settings consumed by the Pydoll Headful engine.

    Website-specific modules set the values that differ per website. Defaults
    here are deliberately conservative and contain no secrets.
    """

    execution_mode: str = "headful"
    start_timeout_seconds: float = 20.0
    navigation_timeout_seconds: float = 60.0
    element_timeout_seconds: float = 10.0
    results_timeout_seconds: float = 30.0
    download_timeout_seconds: float = 90.0
    turnstile_timeout_seconds: float = 10.0
    request_pacing_seconds: float = 0.5
    requires_security_verification: bool = False
    downloads_root: Path = Path(__file__).resolve().parents[2] / "downloads"
    window_size: str = "1440,900"
