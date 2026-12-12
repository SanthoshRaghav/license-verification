"""Global ordered registry of implemented browser engines.

Only Pydoll Headful is registered in this vertical slice. Future engines are
added here without rewriting the orchestration flow.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .contract import Engine
from .engines.pydoll.headful.client import PydollHeadfulEngine


@dataclass(frozen=True)
class EngineRegistration:
    """One implemented engine and its global order."""

    name: str
    factory: Callable[[], Engine]
    enabled: bool = True


_ENGINE_REGISTRY: tuple[EngineRegistration, ...] = (
    EngineRegistration(name="pydoll", factory=PydollHeadfulEngine),
)


def ordered_engines() -> tuple[EngineRegistration, ...]:
    """Return enabled engines in global fallback order."""
    return tuple(registration for registration in _ENGINE_REGISTRY if registration.enabled)


def engine_names() -> tuple[str, ...]:
    """Return all registered engine names, including disabled entries."""
    return tuple(registration.name for registration in _ENGINE_REGISTRY)


def get_engine(name: str) -> Engine | None:
    """Return a fresh engine instance for a registered name, or ``None``."""
    normalized = (name or "").strip()
    for registration in ordered_engines():
        if registration.name == normalized:
            return registration.factory()
    return None
