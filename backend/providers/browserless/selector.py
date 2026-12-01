"""Explicit Browserless method selection.

Only the selected method's module is imported. There is no discovery,
fallback, parallel execution or automatic switching.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from .contract import BrowserlessMethod

if TYPE_CHECKING:
    from .config import BrowserlessConfig


class UnknownMethodError(ValueError):
    """Raised when no implemented Browserless method matches the name."""


# Explicit registration. Only the CDP method is implemented in this issue.
_METHOD_SPECS: dict[str, tuple[str, str]] = {
    "cdp": ("backend.providers.browserless.cdp.client", "CdpMethod"),
}


def supported_methods() -> frozenset[str]:
    """Return the exact set of Browserless methods implemented in this build."""
    return frozenset(_METHOD_SPECS)


def create_method(name: str, config: BrowserlessConfig) -> BrowserlessMethod:
    """Instantiate exactly one method by name, importing it lazily."""
    normalized = name.strip()
    spec = _METHOD_SPECS.get(normalized)
    if spec is None:
        implemented = ", ".join(sorted(_METHOD_SPECS))
        raise UnknownMethodError(
            f"Unsupported Browserless method {normalized!r}. "
            f"Implemented methods: {implemented}."
        )

    module_name, class_name = spec
    module = importlib.import_module(module_name)
    factory = getattr(module, class_name)
    return factory(config)
