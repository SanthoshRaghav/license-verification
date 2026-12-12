"""Website configuration packages and the manual website registry."""

from __future__ import annotations

from ..contract import WebsiteConfig
from .txbn_boardsofnursing_org.config import WEBSITE as TEXAS_WEBSITE

# Explicit manual registration. Adding a website later means adding its folder
# and one entry here; there is no discovery or automatic onboarding.
_REGISTERED_WEBSITES: tuple[WebsiteConfig, ...] = (TEXAS_WEBSITE,)


def resolve_website_config(raw_url: str) -> WebsiteConfig | None:
    """Return the manually configured website matching an exact approved URL."""
    for website in _REGISTERED_WEBSITES:
        if website.matches(raw_url):
            return website
    return None
