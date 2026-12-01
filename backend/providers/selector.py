"""Explicit provider selection.

Only the selected provider's module is imported. There is no discovery,
fallback, parallel execution or boolean provider flag.
"""

from __future__ import annotations

import importlib

from .contract import BrowserProvider


class UnknownProviderError(ValueError):
    """Raised when no implemented provider matches the configured name."""


# Explicit registration. Adding a provider later means adding its folder and
# one entry here; removing one means removing its entry and selecting another
# implemented provider.
_PROVIDER_SPECS: dict[str, tuple[str, str]] = {
    "browserless": ("backend.providers.browserless.adapter", "BrowserlessProvider"),
}


def supported_providers() -> frozenset[str]:
    """Return the exact set of provider names implemented in this build."""
    return frozenset(_PROVIDER_SPECS)


def create_provider(name: str) -> BrowserProvider:
    """Instantiate exactly one provider by name, importing it lazily."""
    normalized = name.strip()
    spec = _PROVIDER_SPECS.get(normalized)
    if spec is None:
        implemented = ", ".join(sorted(_PROVIDER_SPECS))
        raise UnknownProviderError(
            f"Unsupported provider {normalized!r}. Implemented providers: {implemented}."
        )

    module_name, class_name = spec
    module = importlib.import_module(module_name)
    factory = getattr(module, class_name)
    return factory()
