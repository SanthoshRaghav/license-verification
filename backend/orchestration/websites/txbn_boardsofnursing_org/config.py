"""Texas Board of Nursing website configuration."""

from __future__ import annotations

from ...contract import WebsiteConfig
from .engine_settings.bap.headful import TEXAS_BAP_HEADFUL_OVERRIDES
from .engine_settings.pydoll.headful import TEXAS_PYDOLL_HEADFUL_SETTINGS
from .extractor import extract_texas_source_fields
from .validator import texas_search_criteria, validate_texas_record
from .workflow import run_workflow

WEBSITE_ID = "txbn_boardsofnursing_org"
WEBSITE_HOST = "txbn.boardsofnursing.org"
WEBSITE_PATH = "/licenselookup"
WEBSITE_URL = f"https://{WEBSITE_HOST}{WEBSITE_PATH}"

WEBSITE = WebsiteConfig(
    website_id=WEBSITE_ID,
    host=WEBSITE_HOST,
    path=WEBSITE_PATH,
    approved_url=WEBSITE_URL,
    preferred_engine="pydoll",
    # BAP settings are retained for future integration, but BAP is not yet a
    # registered or validated compatible engine.
    compatible_engines=frozenset({"pydoll"}),
    engine_settings={
        "pydoll": TEXAS_PYDOLL_HEADFUL_SETTINGS,
        "bap": TEXAS_BAP_HEADFUL_OVERRIDES,
    },
    workflow=run_workflow,
    extractor=extract_texas_source_fields,
    comparison_fields=frozenset(
        {
            "name_on_license",
            "license_type",
            "license_number",
            "license_status",
            "original_issue_date",
            "current_issue_date",
            "current_expiration_date",
            "compact_status",
            "first_name",
            "last_name",
            "full_name",
        }
    ),
    validate_record=validate_texas_record,
    authority="Texas Board of Nursing",
    search_criteria=texas_search_criteria,
)
