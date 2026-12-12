"""Texas Board of Nursing license-number and name workflow for Pydoll Headful."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ....sites.texas_board.validator import (
    SearchMethod,
    TexasSearchRequest,
    validate_texas_search,
)
from ...contract import (
    ActivityCallback,
    BrowserSession,
    EngineTechnicalError,
    OutcomeStatus,
    SecurityVerificationRequired,
    VerificationRecord,
    WorkflowResult,
    emit_activity,
    normalized_text,
)
from ...engines.pydoll.config import PydollSettings
from .validator import license_type_value as resolve_license_type_value

logger = logging.getLogger(__name__)

WEBSITE_ID = "txbn_boardsofnursing_org"
WEBSITE_URL = "https://txbn.boardsofnursing.org/licenselookup"

NAME_TAB_SELECTOR = "#ancSearchName"
NAME_PANEL_SELECTOR = "#searchName"
NAME_LAST_SELECTOR = "#LicenseSearch_NameSearchInput_LastName"
NAME_FIRST_SELECTOR = "#LicenseSearch_NameSearchInput_FirstName"
NAME_TYPE_SELECTOR = "#LicenseSearch_NameSearchInput_LicenseTypeId"
NUMBER_TAB_SELECTOR = "#ancSearchNumber"
NUMBER_PANEL_SELECTOR = "#searchNumber"
NUMBER_INPUT_SELECTOR = "#LicenseSearch_LicenseSearchInput_LicenseNumber"
NUMBER_TYPE_SELECTOR = "#LicenseSearch_LicenseSearchInput_LicenseTypeId"
SEARCH_BUTTON_SELECTOR = "#btnSearch"
RESULTS_CONTAINER_SELECTOR = "#dvResults"
RESULT_CARD_SELECTOR = "#dvResults > .card"
RESULT_CELL_SELECTOR = "#dvResults > .card table tbody tr td"
REPORT_LINK_SELECTOR = "a[href*='/Home/Report']"
REPORT_READY_SELECTOR = "a[data-bs-target='#infoDownloadReport']"
DOWNLOAD_MODAL_LINK_SELECTOR = "a[data-bs-target='#infoDownloadReport']"
DOWNLOAD_MODAL_SELECTOR = "#infoDownloadReport"
DOWNLOAD_WITH_DOCUMENTS_SELECTOR = "#rbDownloadReportWithDocuments"
DOWNLOAD_FULL_SELECTOR = "#rbDownloadReport"
DOWNLOAD_BUTTON_SELECTOR = "#lbtnDownloadReport"
COOKIE_ACCEPT_SELECTOR = "#onetrust-accept-btn-handler"

NO_MATCH_MARKERS = ("No search results were found",)
SECURITY_MARKERS = (
    "Please complete the security verification step",
    "Security verification failed",
    "Turnstile challenge failed",
)
RESULT_COUNT_PATTERN = re.compile(
    r"Showing\s*(\d+)\s*individuals?",
    flags=re.IGNORECASE,
)


async def run_workflow(
    record: VerificationRecord,
    session: BrowserSession,
    settings: PydollSettings,
    *,
    activity: ActivityCallback | None = None,
) -> WorkflowResult:
    """Execute one Texas license-number or name lookup and download the report PDF."""
    request, early_outcome = _prepare_request(record)
    if early_outcome is not None:
        return early_outcome
    if request is None:
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message="Search input requires review.",
        )

    try:
        license_type_value = resolve_license_type_value(request.license_type)
    except ValueError:
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message="The website does not have a validated option for the supplied license type.",
        )

    try:
        await _open_search_page(session, settings)
        emit_activity(
            activity,
            "website_opened",
            "License lookup page opened.",
            source_row_number=record.source_row_number,
        )
        logger.info("Search mode selected=%s", request.search_method.value)
        emit_activity(
            activity,
            "search_mode_selected",
            f"Search mode selected: {request.search_method.value}.",
            source_row_number=record.source_row_number,
        )

        if request.search_method is SearchMethod.LICENSE_NUMBER_SEARCH:
            await _fill_license_search(session, request, license_type_value, settings)
            cell_matcher: Callable[[list[str]], bool] = lambda cells: _cells_match(
                cells,
                request.license_number,
                request.license_type,
            )
        else:
            await _fill_name_search(session, request, license_type_value, settings)
            cell_matcher = lambda cells: _cells_match_name(
                cells,
                request.first_name,
                request.last_name,
                request.license_type,
            )

        await _submit_search(
            session,
            settings,
            activity,
            record.source_row_number,
        )
        body_text, cards, reported_total, security_message = await _wait_for_result_state(
            session,
            settings.results_timeout_seconds,
            cell_matcher,
        )
        if security_message is not None:
            emit_activity(
                activity,
                "search_result_identified",
                "Search outcome requires review.",
                source_row_number=record.source_row_number,
            )
            return WorkflowResult(
                status=OutcomeStatus.REVIEW_REQUIRED,
                message=security_message,
                source_visited=True,
            )

        early_outcome = await _evaluate_results(
            session,
            request,
            body_text,
            cards,
            reported_total,
        )
        if early_outcome is not None:
            emit_activity(
                activity,
                "search_result_identified",
                f"Search outcome: {early_outcome.status.value}.",
                source_row_number=record.source_row_number,
            )
            return replace(
                early_outcome,
                source_visited=True,
                source_retrieved_at=_utc_now(),
            )

        emit_activity(
            activity,
            "search_result_identified",
            "Search completed with one matching record.",
            source_row_number=record.source_row_number,
        )
        return await _download_report(
            session,
            request,
            settings,
            activity,
            record.source_row_number,
        )
    except (SecurityVerificationRequired, EngineTechnicalError):
        raise
    except Exception:
        raise EngineTechnicalError(
            "workflow",
            "The Texas license workflow failed unexpectedly.",
            code="workflow_failed",
        ) from None


def _prepare_request(
    record: VerificationRecord,
) -> tuple[TexasSearchRequest | None, WorkflowResult | None]:
    """Apply the existing Texas input rule and return an early review if needed."""
    first_name = normalized_text(record.first_name)
    last_name = normalized_text(record.last_name)
    license_number = normalized_text(record.license_number)
    license_type = normalized_text(record.license_type)

    validation = validate_texas_search(
        first_name=first_name,
        last_name=last_name,
        license_number=license_number,
        license_type=license_type,
    )
    if not validation.valid or validation.request is None:
        message = (
            validation.issues[0].message
            if validation.issues
            else "Search input is incomplete."
        )
        return None, WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message=f"Search input requires review: {message}",
        )
    return validation.request, None


async def _open_search_page(session: BrowserSession, settings: PydollSettings) -> None:
    await session.goto(
        WEBSITE_URL,
        timeout=settings.navigation_timeout_seconds,
        handle_security_verification=settings.requires_security_verification,
    )
    await asyncio.sleep(settings.request_pacing_seconds)
    if await session.has_element(COOKIE_ACCEPT_SELECTOR):
        await session.click(COOKIE_ACCEPT_SELECTOR, timeout=settings.element_timeout_seconds)


async def _fill_license_search(
    session: BrowserSession,
    request: TexasSearchRequest,
    license_type_value: str,
    settings: PydollSettings,
) -> None:
    await session.click(NUMBER_TAB_SELECTOR, timeout=settings.element_timeout_seconds)
    await session.wait_for(
        NUMBER_PANEL_SELECTOR,
        timeout=settings.element_timeout_seconds,
        state="visible",
    )
    await session.fill(
        NUMBER_INPUT_SELECTOR,
        request.license_number,
        timeout=settings.element_timeout_seconds,
    )
    await session.select_option(
        NUMBER_TYPE_SELECTOR,
        license_type_value,
        timeout=settings.element_timeout_seconds,
    )

    observed_number = await session.input_value(
        NUMBER_INPUT_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    observed_type = await session.input_value(
        NUMBER_TYPE_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    if observed_number != request.license_number or observed_type != license_type_value:
        raise EngineTechnicalError(
            "form",
            "The license-number search form did not retain the submitted values.",
            code="form_values_not_retained",
        )


async def _fill_name_search(
    session: BrowserSession,
    request: TexasSearchRequest,
    license_type_value: str,
    settings: PydollSettings,
) -> None:
    await session.click(NAME_TAB_SELECTOR, timeout=settings.element_timeout_seconds)
    await session.wait_for(
        NAME_PANEL_SELECTOR,
        timeout=settings.element_timeout_seconds,
        state="visible",
    )
    await session.fill(
        NAME_LAST_SELECTOR,
        request.last_name,
        timeout=settings.element_timeout_seconds,
    )
    await session.fill(
        NAME_FIRST_SELECTOR,
        request.first_name,
        timeout=settings.element_timeout_seconds,
    )
    await session.select_option(
        NAME_TYPE_SELECTOR,
        license_type_value,
        timeout=settings.element_timeout_seconds,
    )

    observed_last = await session.input_value(
        NAME_LAST_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    observed_first = await session.input_value(
        NAME_FIRST_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    observed_type = await session.input_value(
        NAME_TYPE_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    if (
        observed_last != request.last_name
        or observed_first != request.first_name
        or observed_type != license_type_value
    ):
        raise EngineTechnicalError(
            "form",
            "The name search form did not retain the submitted values.",
            code="form_values_not_retained",
        )


async def _submit_search(
    session: BrowserSession,
    settings: PydollSettings,
    activity: ActivityCallback | None,
    source_row_number: int,
) -> None:
    await asyncio.sleep(settings.request_pacing_seconds)
    await session.click(SEARCH_BUTTON_SELECTOR, timeout=settings.element_timeout_seconds)
    emit_activity(
        activity,
        "search_submitted",
        "Search form submitted.",
        source_row_number=source_row_number,
    )
    await session.wait_for(
        RESULTS_CONTAINER_SELECTOR,
        timeout=settings.results_timeout_seconds,
        state="visible",
    )


async def _wait_for_result_state(
    session: BrowserSession,
    timeout: float,
    cell_matcher: Callable[[list[str]], bool],
) -> tuple[str, list[str], int | None, str | None]:
    """Wait for a stable result count, a matching single card, or no-match text."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    body_text = ""
    cards: list[str] = []
    reported_total: int | None = None

    while True:
        body_text = await session.body_text()
        security_message = _security_message(body_text)
        if security_message is not None:
            return body_text, cards, reported_total, security_message

        cards = [
            normalized_text(card)
            for card in await session.texts(
                RESULT_CARD_SELECTOR,
                timeout=0,
            )
        ]
        reported_total = _reported_total(body_text)

        if any(marker in body_text for marker in NO_MATCH_MARKERS):
            return body_text, cards, reported_total, None
        if reported_total == 0:
            return body_text, cards, reported_total, None
        if reported_total is not None and reported_total > 1:
            return body_text, cards, reported_total, None
        if reported_total == 1 and len(cards) == 1:
            cells = [
                normalized_text(cell)
                for cell in await session.texts(
                    RESULT_CELL_SELECTOR,
                    timeout=0,
                )
            ]
            if cell_matcher(cells):
                return body_text, cards, reported_total, None
        if reported_total == 1 and len(cards) > 1:
            return body_text, cards, reported_total, None
        if loop.time() >= deadline:
            return body_text, cards, reported_total, None
        await asyncio.sleep(0.25)


async def _evaluate_results(
    session: BrowserSession,
    request: TexasSearchRequest,
    body_text: str,
    cards: list[str],
    reported_total: int | None,
) -> WorkflowResult | None:
    """Return an outcome for non-success result states, or ``None`` to download."""
    details = {
        "search_method": request.search_method.value,
        "result_count": str(reported_total) if reported_total is not None else "unknown",
    }
    no_match_marker = any(marker in body_text for marker in NO_MATCH_MARKERS)

    if no_match_marker:
        if cards:
            return WorkflowResult(
                status=OutcomeStatus.REVIEW_REQUIRED,
                message="The result page contained conflicting no-match text and rendered records.",
                details=details,
            )
        if reported_total in (None, 0):
            logger.info("Search completed: result_count=0")
            return WorkflowResult(
                status=OutcomeStatus.NO_MATCH,
                message="No matching license record was found.",
                details=details,
            )
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message="The result page contained conflicting no-match text and a reported count.",
            details=details,
        )

    if reported_total == 0:
        if cards:
            return WorkflowResult(
                status=OutcomeStatus.REVIEW_REQUIRED,
                message="The reported result count was zero, but records were rendered.",
                details=details,
            )
        logger.info("Search completed: result_count=0")
        return WorkflowResult(
            status=OutcomeStatus.NO_MATCH,
            message="No matching license record was found.",
            details=details,
        )

    if reported_total is None:
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message="The search completed but the result count could not be confirmed.",
            details=details,
        )

    if reported_total > 1:
        logger.info("Search completed: result_count=%s review_required", reported_total)
        return WorkflowResult(
            status=OutcomeStatus.AMBIGUOUS_RESULT,
            message=(
                f"The search returned {reported_total} records; "
                "human review is required."
            ),
            details=details,
        )

    if len(cards) != 1:
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message=(
                "The reported result count was one, but the rendered result "
                "cards could not be reconciled."
            ),
            details=details,
        )

    cells = [
        normalized_text(cell)
        for cell in await session.texts(
            RESULT_CELL_SELECTOR,
            timeout=0,
        )
    ]
    if request.search_method is SearchMethod.LICENSE_NUMBER_SEARCH:
        matched = _cells_match(cells, request.license_number, request.license_type)
    else:
        matched = _cells_match_name(
            cells,
            request.first_name,
            request.last_name,
            request.license_type,
        )

    if not matched:
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message=(
                "The single returned record could not be confirmed against "
                "the supplied search inputs."
            ),
            details=details,
        )

    logger.info(
        "Search completed: mode=%s result_count=1 matched=true",
        request.search_method.value,
    )
    return None


async def _download_report(
    session: BrowserSession,
    request: TexasSearchRequest,
    settings: PydollSettings,
    activity: ActivityCallback | None,
    source_row_number: int,
) -> WorkflowResult:
    await session.click(REPORT_LINK_SELECTOR, timeout=settings.element_timeout_seconds)
    await session.wait_for(
        REPORT_READY_SELECTOR,
        timeout=settings.results_timeout_seconds,
        state="visible",
    )
    emit_activity(
        activity,
        "report_opened",
        "Report page opened.",
        source_row_number=source_row_number,
    )

    report_text = normalized_text(await session.body_text()).casefold()
    if request.search_method is SearchMethod.LICENSE_NUMBER_SEARCH:
        confirmed = request.license_number.casefold() in report_text
    else:
        confirmed = (
            request.first_name.casefold() in report_text
            and request.last_name.casefold() in report_text
        )
    if not confirmed:
        emit_activity(
            activity,
            "report_confirmation_failed",
            "Report page did not confirm the search inputs.",
            source_row_number=source_row_number,
        )
        return WorkflowResult(
            status=OutcomeStatus.REVIEW_REQUIRED,
            message="The report page did not confirm the requested search inputs.",
            details={"search_method": request.search_method.value},
            source_visited=True,
            source_retrieved_at=_utc_now(),
        )

    await session.click(
        DOWNLOAD_MODAL_LINK_SELECTOR,
        timeout=settings.element_timeout_seconds,
    )
    await session.wait_for(
        DOWNLOAD_MODAL_SELECTOR,
        timeout=settings.element_timeout_seconds,
        state="visible",
    )
    await asyncio.sleep(settings.request_pacing_seconds)

    if await session.has_element(DOWNLOAD_WITH_DOCUMENTS_SELECTOR):
        await session.click(
            DOWNLOAD_WITH_DOCUMENTS_SELECTOR,
            timeout=settings.element_timeout_seconds,
        )
    else:
        await session.click(
            DOWNLOAD_FULL_SELECTOR,
            timeout=settings.element_timeout_seconds,
        )
    await asyncio.sleep(settings.request_pacing_seconds)

    download_dir = settings.downloads_root / WEBSITE_ID / uuid.uuid4().hex
    pdf_path = await session.click_and_download(
        DOWNLOAD_BUTTON_SELECTOR,
        download_dir,
        timeout=settings.download_timeout_seconds,
    )
    size = _validate_pdf(pdf_path)
    logger.info("PDF download completed: %s (%s bytes)", pdf_path, size)
    emit_activity(
        activity,
        "pdf_downloaded",
        "Report PDF downloaded and validated.",
        source_row_number=source_row_number,
    )

    details = {
        "search_method": request.search_method.value,
        "license_type": request.license_type,
        "result_count": "1",
    }
    if request.search_method is SearchMethod.LICENSE_NUMBER_SEARCH:
        details["license_number"] = request.license_number

    return WorkflowResult(
        status=OutcomeStatus.PDF_DOWNLOADED,
        message="The matching license record was found and the report PDF was downloaded.",
        pdf_path=pdf_path,
        details=details,
        source_visited=True,
        source_retrieved_at=_utc_now(),
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _reported_total(body_text: str) -> int | None:
    match = RESULT_COUNT_PATTERN.search(normalized_text(body_text))
    return int(match.group(1)) if match else None


def _cells_match(cells: list[str], license_number: str, license_type: str) -> bool:
    """Confirm the result table cells contain the exact number and type."""
    normalized_cells = [normalized_text(cell) for cell in cells]
    number = (license_number or "").strip()
    license_type_upper = (license_type or "").strip().upper()
    if not number or not license_type_upper:
        return False

    number_found = any(cell == number for cell in normalized_cells)
    type_found = any(cell.upper() == license_type_upper for cell in normalized_cells)
    if number_found and type_found:
        return True
    return _matches_card(" ".join(normalized_cells), number, license_type_upper)


def _cells_match_name(
    cells: list[str],
    first_name: str,
    last_name: str,
    license_type: str,
) -> bool:
    """Confirm exact first name, last name and license type in the result table."""
    normalized_cells = [normalized_text(cell).casefold() for cell in cells]
    first = normalized_text(first_name).casefold()
    last = normalized_text(last_name).casefold()
    license_type_value = normalized_text(license_type).casefold()
    if not first or not last or not license_type_value:
        return False
    return (
        first in normalized_cells
        and last in normalized_cells
        and license_type_value in normalized_cells
    )


def _matches_card(card_text: str, license_number: str, license_type: str) -> bool:
    number = (license_number or "").strip()
    license_type_upper = (license_type or "").strip().upper()
    if not number or not license_type_upper:
        return False

    number_pattern = rf"(?<![\d]){re.escape(number)}(?![\d])"
    # The site's extracted table text can concatenate cells (for example
    # ``RN640336``), so allow a digit after the type while still preventing
    # ``APRN`` from matching ``RN``.
    type_pattern = rf"(?<![A-Z0-9]){re.escape(license_type_upper)}(?![A-Z])"
    return bool(
        re.search(number_pattern, card_text, flags=re.IGNORECASE)
        and re.search(type_pattern, card_text.upper())
    )


def _security_message(body_text: str) -> str | None:
    normalized = normalized_text(body_text)
    for marker in SECURITY_MARKERS:
        if marker in normalized:
            return (
                "The website did not accept the search because its security "
                "verification step was not satisfied."
            )
    return None


def _validate_pdf(path: Path) -> int:
    candidate = Path(path)
    if not candidate.is_file():
        raise EngineTechnicalError(
            "validate_pdf",
            "The downloaded report file does not exist.",
            code="pdf_missing",
        )

    size = candidate.stat().st_size
    if size == 0:
        raise EngineTechnicalError(
            "validate_pdf",
            "The downloaded report file is empty.",
            code="pdf_empty",
        )

    with candidate.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise EngineTechnicalError(
                "validate_pdf",
                "The downloaded file is not a valid PDF.",
                code="pdf_invalid",
            )
    return size
