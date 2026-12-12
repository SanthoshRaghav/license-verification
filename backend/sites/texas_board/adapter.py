"""Texas Board of Nursing website adapter (Phase 4, Step 2B).

This adapter executes one already-validated :class:`TexasSearchRequest` inside
a caller-owned :class:`BrowserSession`. It does not open or close the provider
session, does not choose a different search method, and does not define
license-verification policy.

Confirmed against the live site on 2026-12-02:

* Tabs are anchors with ``role="tab"``: ``#ancSearchName`` and
  ``#ancSearchNumber``. The active tab is mirrored in the hidden input
  ``#LicenseSearch_CurrentTab`` (``1`` = name, ``2`` = license number).
* Name search fields are ``#LicenseSearch_NameSearchInput_LastName``,
  ``#LicenseSearch_NameSearchInput_FirstName`` and the native select
  ``#LicenseSearch_NameSearchInput_LicenseTypeId``.
* License-number search fields are
  ``#LicenseSearch_LicenseSearchInput_LicenseNumber`` and the native select
  ``#LicenseSearch_LicenseSearchInput_LicenseTypeId``.
* The search control is ``#btnSearch``.
* A completed search renders ``#divTable``. The confirmed no-match state
  renders ``#dvResults`` with text beginning
  ``No search results were found for ...``.

The positive-match row layout has not been observed live, so this adapter does
not parse or invent match/license fields. Any result container that is not the
confirmed no-match state is reported as ``RESULTS_UNCONFIRMED``.

Before submitting, the adapter asks Browserless to solve the form's Cloudflare
Turnstile challenge through ``BrowserSession.solve_captcha``. This uses the
documented ``Browserless.solveCaptcha`` CDP command with ``wait=True`` and
provider auto-detection, which covers embedded Turnstile widgets. The adapter
submits only when the solver reports the challenge solved or when no challenge
is present. A reported unsolved challenge is returned as
``SECURITY_VERIFICATION_REQUIRED`` rather than submitted.
"""

from __future__ import annotations

import tempfile
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from ...automation.contract import BrowserAutomationError, BrowserSession
from . import TEXAS_BOARD_APPROVED_URL
from .validator import SearchMethod, TexasSearchRequest

TEXAS_BOARD_SEARCH_URL = TEXAS_BOARD_APPROVED_URL

NAME_TAB_SELECTOR = "#ancSearchName"
NUMBER_TAB_SELECTOR = "#ancSearchNumber"
NAME_LAST_SELECTOR = "#LicenseSearch_NameSearchInput_LastName"
NAME_FIRST_SELECTOR = "#LicenseSearch_NameSearchInput_FirstName"
NAME_TYPE_SELECTOR = "#LicenseSearch_NameSearchInput_LicenseTypeId"
NUMBER_INPUT_SELECTOR = "#LicenseSearch_LicenseSearchInput_LicenseNumber"
NUMBER_TYPE_SELECTOR = "#LicenseSearch_LicenseSearchInput_LicenseTypeId"
SEARCH_BUTTON_SELECTOR = "#btnSearch"
CURRENT_TAB_SELECTOR = "#LicenseSearch_CurrentTab"
RESULTS_CONTAINER_SELECTOR = "#divTable"

NAME_TAB_VALUE = "1"
NUMBER_TAB_VALUE = "2"

# Confirmed option label -> value mapping for both native license-type selects.
TEXAS_LICENSE_TYPE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("6 month APRN Permit", "10"),
    ("APRN-CNM", "5"),
    ("APRN-CNP", "4"),
    ("APRN-CNS", "3"),
    ("APRN-CRNA", "1"),
    ("LVN/LPN", "6"),
    ("Refresher Permit", "9"),
    ("RN", "2"),
)

_LICENSE_TYPE_VALUES_BY_LABEL = {
    " ".join(label.split()).casefold(): value
    for label, value in TEXAS_LICENSE_TYPE_OPTIONS
}
_LICENSE_TYPE_VALUES = frozenset(value for _, value in TEXAS_LICENSE_TYPE_OPTIONS)

_NO_MATCH_MARKERS = ("No search results were found",)
_SECURITY_MARKERS = (
    "Please complete the security verification step",
    "Security verification failed",
    "Turnstile challenge failed",
)
_RESULTS_HEADER = "Verification Search Results"
_FOOTER_MARKER = "Nursys National Licensure and Disciplinary Database"


class TexasAdapterError(RuntimeError):
    """Adapter-level failure that is not a license outcome."""


class TexasResultState(str, Enum):
    """Observed Texas result states supported by live evidence."""

    NO_MATCH = "NO_MATCH"
    RESULTS_UNCONFIRMED = "RESULTS_UNCONFIRMED"
    SECURITY_VERIFICATION_REQUIRED = "SECURITY_VERIFICATION_REQUIRED"
    UNEXPECTED_PAGE_STATE = "UNEXPECTED_PAGE_STATE"


@dataclass(frozen=True)
class TexasSearchResult:
    """Minimal adapter-level observation returned to the generic coordinator."""

    search_method: SearchMethod
    requested_url: str
    state: TexasResultState
    message: str
    result_text: str
    screenshot_path: str
    screenshot_verified: bool


class TexasBoardAdapter:
    """Execute one validated Texas search inside an existing browser session.

    ``evidence_dir`` is optional. When omitted, screenshots are written under
    the system temporary directory rather than the repository.
    """

    def __init__(self, *, evidence_dir: str | Path | None = None) -> None:
        self._evidence_dir = Path(evidence_dir) if evidence_dir is not None else None

    async def execute(
        self,
        request: TexasSearchRequest,
        session: BrowserSession,
    ) -> TexasSearchResult:
        if not isinstance(request, TexasSearchRequest):
            raise TypeError("request must be a TexasSearchRequest.")

        license_type_value = _resolve_license_type(request.license_type)

        await session.goto(TEXAS_BOARD_SEARCH_URL)

        if request.search_method == SearchMethod.NAME_SEARCH:
            await self._run_name_search(request, session, license_type_value)
        elif request.search_method == SearchMethod.LICENSE_NUMBER_SEARCH:
            await self._run_number_search(request, session, license_type_value)
        else:
            raise TexasAdapterError(
                f"Unsupported Texas search method: {request.search_method!r}."
            )

        # Auto-detect is the documented path for the embedded Turnstile
        # widget. ``type="cloudflare"`` is reserved for the interstitial
        # Cloudflare challenge page.
        captcha_result = await session.solve_captcha(wait=True)
        if _captcha_blocks_submission(captcha_result):
            body_text = " ".join((await session.visible_text()).split())
            screenshot_path = await self._capture_screenshot(
                session,
                request.search_method,
            )
            return TexasSearchResult(
                search_method=request.search_method,
                requested_url=TEXAS_BOARD_SEARCH_URL,
                state=TexasResultState.SECURITY_VERIFICATION_REQUIRED,
                message=(
                    "The site's Cloudflare Turnstile verification could not be "
                    "solved automatically."
                ),
                result_text=_extract_result_text(body_text),
                screenshot_path=str(screenshot_path),
                screenshot_verified=True,
            )

        await session.click(SEARCH_BUTTON_SELECTOR)

        results_present = await self._wait_for_results(session)
        body_text = await session.visible_text()
        state, message, result_text = _classify_result(body_text, results_present)
        screenshot_path = await self._capture_screenshot(
            session,
            request.search_method,
        )

        return TexasSearchResult(
            search_method=request.search_method,
            requested_url=TEXAS_BOARD_SEARCH_URL,
            state=state,
            message=message,
            result_text=result_text,
            screenshot_path=str(screenshot_path),
            screenshot_verified=True,
        )

    async def _run_name_search(
        self,
        request: TexasSearchRequest,
        session: BrowserSession,
        license_type_value: str,
    ) -> None:
        await session.click(NAME_TAB_SELECTOR)
        await _require_tab(session, NAME_TAB_VALUE)
        await _write_and_verify(
            session,
            NAME_LAST_SELECTOR,
            request.last_name,
            "Last Name",
        )
        await _write_and_verify(
            session,
            NAME_FIRST_SELECTOR,
            request.first_name,
            "First Name",
        )
        await session.select_option(NAME_TYPE_SELECTOR, value=license_type_value)
        await _verify_selected_value(
            session,
            NAME_TYPE_SELECTOR,
            license_type_value,
            "License Type",
        )

    async def _run_number_search(
        self,
        request: TexasSearchRequest,
        session: BrowserSession,
        license_type_value: str,
    ) -> None:
        await session.click(NUMBER_TAB_SELECTOR)
        await _require_tab(session, NUMBER_TAB_VALUE)
        await _write_and_verify(
            session,
            NUMBER_INPUT_SELECTOR,
            request.license_number,
            "License Number",
        )
        await session.select_option(NUMBER_TYPE_SELECTOR, value=license_type_value)
        await _verify_selected_value(
            session,
            NUMBER_TYPE_SELECTOR,
            license_type_value,
            "License Type",
        )

    async def _wait_for_results(self, session: BrowserSession) -> bool:
        """Wait for the confirmed results container, bounded by session policy."""
        try:
            await session.wait_for(RESULTS_CONTAINER_SELECTOR, state="attached")
        except BrowserAutomationError as exc:
            if exc.operation != "wait_for":
                raise
            return False
        return True

    async def _capture_screenshot(
        self,
        session: BrowserSession,
        search_method: SearchMethod,
    ) -> Path:
        evidence_dir = (
            self._evidence_dir
            if self._evidence_dir is not None
            else Path(tempfile.gettempdir()) / "license-verification-evidence"
        )
        evidence_dir.mkdir(parents=True, exist_ok=True)
        destination = (
            evidence_dir
            / f"texas_{search_method.value.lower()}_{uuid.uuid4().hex[:12]}.png"
        )
        await session.screenshot(destination)
        if not destination.is_file() or destination.stat().st_size == 0:
            raise TexasAdapterError(
                "Screenshot evidence was not created or is unreadable."
            )
        return destination


async def _write_and_verify(
    session: BrowserSession,
    selector: str,
    value: str,
    field_label: str,
) -> None:
    await session.fill(selector, value)
    observed = await session.read_value(selector)
    if observed != value:
        raise TexasAdapterError(
            f"{field_label} did not retain the submitted value."
        )


async def _verify_selected_value(
    session: BrowserSession,
    selector: str,
    expected_value: str,
    field_label: str,
) -> None:
    observed = await session.read_value(selector)
    if observed != expected_value:
        raise TexasAdapterError(
            f"{field_label} did not retain the selected site option."
        )


async def _require_tab(session: BrowserSession, expected_value: str) -> None:
    observed = await session.read_value(CURRENT_TAB_SELECTOR)
    if observed != expected_value:
        raise TexasAdapterError(
            "The requested Texas search tab was not activated."
        )


def _resolve_license_type(raw_value: str) -> str:
    normalized = " ".join(raw_value.split()).casefold()
    if normalized in _LICENSE_TYPE_VALUES_BY_LABEL:
        return _LICENSE_TYPE_VALUES_BY_LABEL[normalized]

    stripped = raw_value.strip()
    if stripped in _LICENSE_TYPE_VALUES:
        return stripped

    supported = ", ".join(label for label, _ in TEXAS_LICENSE_TYPE_OPTIONS)
    raise TexasAdapterError(
        "Unsupported Texas license type. Confirmed site options are: "
        f"{supported}."
    )


def _captcha_blocks_submission(result: dict[str, Any]) -> bool:
    """Return whether the provider reported an unsolved CAPTCHA.

    The normal Browserless response uses ``found``/``solved``. When CAPTCHA
    solving is unavailable, Browserless returns ``ok: false`` with
    ``captchaFound``. If no CAPTCHA was found at all, the form may already be
    solved, so submission can continue.
    """
    if result.get("ok") is False:
        return True

    found = bool(result.get("found", result.get("captchaFound", False)))
    solved = bool(result.get("solved", False))
    return found and not solved


def _classify_result(
    body_text: str,
    results_present: bool,
) -> tuple[TexasResultState, str, str]:
    normalized = " ".join(body_text.split())
    observed_text = _extract_result_text(normalized)

    for marker in _SECURITY_MARKERS:
        if marker in normalized:
            return (
                TexasResultState.SECURITY_VERIFICATION_REQUIRED,
                "The site did not accept the search because its security "
                "verification step was not satisfied.",
                observed_text,
            )

    for marker in _NO_MATCH_MARKERS:
        if marker in normalized:
            return (
                TexasResultState.NO_MATCH,
                _sentence_containing(normalized, marker),
                observed_text,
            )

    if results_present:
        return (
            TexasResultState.RESULTS_UNCONFIRMED,
            "A results container was present, but the positive-match layout "
            "has not been confirmed.",
            observed_text,
        )

    return (
        TexasResultState.UNEXPECTED_PAGE_STATE,
        "The search result state could not be determined from the page.",
        observed_text,
    )


def _extract_result_text(normalized: str) -> str:
    start = normalized.find(_RESULTS_HEADER)
    if start < 0:
        start = 0
    end = normalized.find(_FOOTER_MARKER, start)
    if end < 0:
        end = min(len(normalized), start + 2000)
    return normalized[start:end].strip()


def _sentence_containing(text: str, marker: str) -> str:
    start = text.find(marker)
    if start < 0:
        return marker
    end = text.find(".", start)
    if end < 0:
        return text[start : start + 300]
    return text[start : end + 1]


__all__ = [
    "NAME_TAB_SELECTOR",
    "NUMBER_TAB_SELECTOR",
    "NAME_LAST_SELECTOR",
    "NAME_FIRST_SELECTOR",
    "NAME_TYPE_SELECTOR",
    "NUMBER_INPUT_SELECTOR",
    "NUMBER_TYPE_SELECTOR",
    "SEARCH_BUTTON_SELECTOR",
    "CURRENT_TAB_SELECTOR",
    "RESULTS_CONTAINER_SELECTOR",
    "TEXAS_LICENSE_TYPE_OPTIONS",
    "TexasAdapterError",
    "TexasBoardAdapter",
    "TexasResultState",
    "TexasSearchResult",
]
