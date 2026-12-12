"""Minimal common contract for orchestration workflows and browser engines.

The contract deliberately contains only operations required by the current
Pydoll Headful vertical slice. Extend it only when a real integration needs a
new operation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, AsyncContextManager, Callable, Protocol
from urllib.parse import urlsplit


class OutcomeStatus(str, Enum):
    """Normalized outcome for one verification record."""

    PDF_DOWNLOADED = "PDF_DOWNLOADED"
    NO_MATCH = "NO_MATCH"
    INPUT_VALIDATION_ERROR = "INPUT_VALIDATION_ERROR"
    AMBIGUOUS_RESULT = "AMBIGUOUS_RESULT"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    UNSUPPORTED_WEBSITE = "UNSUPPORTED_WEBSITE"
    MISSING_ENGINE_CONFIGURATION = "MISSING_ENGINE_CONFIGURATION"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"


class OrchestrationError(RuntimeError):
    """Base class for sanitized orchestration failures."""


class ConfigurationError(OrchestrationError):
    """Raised before a batch starts when configuration is invalid."""


class EngineTechnicalError(OrchestrationError):
    """Eligible technical failure raised by an engine or its workflow."""

    def __init__(self, operation: str, message: str, code: str = "engine_failure") -> None:
        super().__init__(message)
        self.operation = operation
        self.message = message
        self.code = code


class SecurityVerificationRequired(OrchestrationError):
    """The site's security verification could not be completed."""


class PostProcessingError(OrchestrationError):
    """Base class for sanitized post-processing failures."""


class PdfExtractionError(PostProcessingError):
    """The downloaded PDF could not be read reliably."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SourceExtractionError(PostProcessingError):
    """Website-specific source fields could not be extracted reliably."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PostProcessingStatus(str, Enum):
    """Technical post-processing pipeline status."""

    NOT_APPLICABLE = "NOT_APPLICABLE"
    COMPLETED = "COMPLETED"
    PDF_EXTRACTION_FAILED = "PDF_EXTRACTION_FAILED"
    SOURCE_EXTRACTION_FAILED = "SOURCE_EXTRACTION_FAILED"
    COMPARISON_FAILED = "COMPARISON_FAILED"
    PIPELINE_FAILED = "PIPELINE_FAILED"


class VerificationStatus(str, Enum):
    """Overall backend verification status.

    The owner has not yet approved a business rule for final approval,
    rejection, license standing or name variation, so successful technical
    comparisons remain a pending business verdict.
    """

    NOT_APPLICABLE = "NOT_APPLICABLE"
    BUSINESS_VERDICT_PENDING = "BUSINESS_VERDICT_PENDING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class ComparisonOutcome(str, Enum):
    """Field-level comparison outcome."""

    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    MISSING_SOURCE = "MISSING_SOURCE"
    NOT_SUPPLIED = "NOT_SUPPLIED"
    UNCERTAIN = "UNCERTAIN"


class ComparisonScope(str, Enum):
    """Whether a record supplied only search criteria or additional claims."""

    UNKNOWN = "UNKNOWN"
    LOOKUP_ONLY = "LOOKUP_ONLY"
    COMPARISON = "COMPARISON"


class VerificationOutcomeCode(str, Enum):
    """Authoritative information-verification outcome for one record.

    This is separate from the acquisition ``OutcomeStatus`` and the legacy
    ``VerificationStatus``. It describes whether supplied information matched
    the official source; it is not a licence-standing, eligibility or
    active-status determination.
    """

    VERIFIED = "VERIFIED"
    RECORD_FOUND = "RECORD_FOUND"
    DISCREPANCY_FOUND = "DISCREPANCY_FOUND"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"
    NO_MATCHING_RECORD = "NO_MATCHING_RECORD"
    INPUT_ERROR = "INPUT_ERROR"


@dataclass(frozen=True)
class ActivityEvent:
    """Engine- and transport-neutral activity milestone."""

    stage: str
    message: str
    source_row_number: int | None = None


ActivityCallback = Callable[[ActivityEvent], None]


def emit_activity(
    callback: ActivityCallback | None,
    stage: str,
    message: str,
    *,
    source_row_number: int | None = None,
) -> None:
    """Emit one activity milestone when a callback is configured."""
    if callback is not None:
        callback(
            ActivityEvent(
                stage=stage,
                message=message,
                source_row_number=source_row_number,
            )
        )


@dataclass(frozen=True)
class ValidationIssue:
    """One field-specific input-validation error."""

    field: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "code": self.code,
            "message": self.message,
        }


@dataclass(frozen=True)
class ValidationResult:
    """Website-specific validation result for one incoming record."""

    issues: tuple[ValidationIssue, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.issues

    def as_dict(self) -> dict[str, object]:
        return {
            "valid": self.valid,
            "issues": [issue.as_dict() for issue in self.issues],
        }


@dataclass(frozen=True)
class SourceFields:
    """Source facts extracted from a website report."""

    name_on_license: str = ""
    full_name: str = ""
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""
    license_number: str = ""
    license_type: str = ""
    license_status: str = ""
    original_issue_date: str = ""
    current_issue_date: str = ""
    current_expiration_date: str = ""
    compact_status: str = ""
    ncsbn_id: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "name_on_license": self.name_on_license,
            "full_name": self.full_name,
            "first_name": self.first_name,
            "middle_name": self.middle_name,
            "last_name": self.last_name,
            "license_number": self.license_number,
            "license_type": self.license_type,
            "license_status": self.license_status,
            "original_issue_date": self.original_issue_date,
            "current_issue_date": self.current_issue_date,
            "current_expiration_date": self.current_expiration_date,
            "compact_status": self.compact_status,
            "ncsbn_id": self.ncsbn_id,
        }


@dataclass(frozen=True)
class FieldComparison:
    """One supplied input field compared with its extracted source field."""

    field: str
    supplied: str
    source: str
    outcome: ComparisonOutcome
    note: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "supplied": self.supplied,
            "source": self.source,
            "outcome": self.outcome.value,
            "note": self.note,
        }


@dataclass(frozen=True)
class PostProcessingResult:
    """Structured output from the common post-processing pipeline."""

    status: PostProcessingStatus
    message: str
    source_fields: SourceFields | None = None
    comparisons: tuple[FieldComparison, ...] = ()
    review_required: bool = False
    error_code: str | None = None
    page_count: int = 0
    text_length: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "message": self.message,
            "source_fields": (
                self.source_fields.as_dict() if self.source_fields is not None else None
            ),
            "comparisons": [item.as_dict() for item in self.comparisons],
            "review_required": self.review_required,
            "error_code": self.error_code,
            "page_count": self.page_count,
            "text_length": self.text_length,
        }


@dataclass(frozen=True)
class ComparisonSummary:
    """Counts derived once from a record's field-comparison list."""

    matched: int = 0
    mismatched: int = 0
    not_supplied: int = 0
    missing_source: int = 0
    uncertain: int = 0

    @property
    def compared(self) -> int:
        """Supplied field entries evaluated, including missing/uncertain."""
        return self.matched + self.mismatched + self.missing_source + self.uncertain

    def as_dict(self) -> dict[str, int]:
        return {
            "compared": self.compared,
            "matched": self.matched,
            "mismatched": self.mismatched,
            "not_supplied": self.not_supplied,
            "missing_source": self.missing_source,
            "uncertain": self.uncertain,
        }


@dataclass(frozen=True)
class VerificationFinding:
    """One concise, business-facing finding for a record."""

    code: str
    field: str = ""
    supplied: str = ""
    source: str = ""
    message: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "field": self.field,
            "supplied": self.supplied,
            "source": self.source,
            "message": self.message,
        }


@dataclass(frozen=True)
class SourceEvidence:
    """Verified configuration and observed execution facts for source evidence."""

    authority: str = ""
    website_id: str = ""
    official_url: str = ""
    submitted_url: str = ""
    visited: bool | None = None
    retrieved_at: str | None = None
    completed_at: str | None = None
    source_fields_available: bool = False
    pdf_available: bool = False
    pdf_filename: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "authority": self.authority,
            "website_id": self.website_id,
            "official_url": self.official_url,
            "submitted_url": self.submitted_url,
            "visited": self.visited,
            "retrieved_at": self.retrieved_at,
            "completed_at": self.completed_at,
            "source_fields_available": self.source_fields_available,
            "pdf_available": self.pdf_available,
            "pdf_filename": self.pdf_filename,
        }


@dataclass(frozen=True)
class VerificationRecord:
    """One incoming workbook record."""

    source_row_number: int
    website_url: str
    first_name: str
    last_name: str
    license_number: str
    license_type: str
    full_name: str = ""
    name_on_license: str = ""
    license_status: str = ""
    original_issue_date: str = ""
    current_issue_date: str = ""
    current_expiration_date: str = ""
    compact_status: str = ""


@dataclass(frozen=True)
class WorkflowResult:
    """Result returned by a website workflow."""

    status: OutcomeStatus
    message: str
    pdf_path: Path | None = None
    details: dict[str, str] = field(default_factory=dict)
    source_visited: bool = False
    source_retrieved_at: str | None = None


@dataclass(frozen=True)
class VerificationOutcome:
    """Consistent outcome returned by the orchestrator."""

    status: OutcomeStatus
    message: str
    source_row_number: int
    website_id: str | None = None
    engine: str | None = None
    website_url: str = ""
    input_record: dict[str, str] = field(default_factory=dict)
    pdf_path: Path | None = None
    details: dict[str, str] = field(default_factory=dict)
    review_required: bool = False
    duration_seconds: float = 0.0
    post_processing: PostProcessingResult | None = None
    verification_status: VerificationStatus = VerificationStatus.NOT_APPLICABLE
    review_reason: str = ""
    validation_errors: tuple[ValidationIssue, ...] = ()
    verification_outcome: VerificationOutcomeCode = (
        VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    )
    search_criteria: tuple[str, ...] = ()
    comparison_fields_supplied: tuple[str, ...] = ()
    comparison_scope: ComparisonScope = ComparisonScope.UNKNOWN
    comparison_summary: ComparisonSummary | None = None
    findings: tuple[VerificationFinding, ...] = ()
    source_evidence: SourceEvidence | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation for later API/SSE use.

        ``website_url`` and ``input_record`` echo what the workbook supplied.
        They are not evidence that the website was visited and do not require a
        browser session, so invalid and unsupported rows expose them too.
        """
        return {
            "status": self.status.value,
            "message": self.message,
            "source_row_number": self.source_row_number,
            "website_id": self.website_id,
            "engine": self.engine,
            "website_url": self.website_url,
            "input_record": dict(self.input_record),
            "pdf_path": str(self.pdf_path) if self.pdf_path is not None else None,
            "details": dict(self.details),
            "review_required": self.review_required,
            "duration_seconds": self.duration_seconds,
            "post_processing": (
                self.post_processing.as_dict()
                if self.post_processing is not None
                else None
            ),
            "verification_status": self.verification_status.value,
            "review_reason": self.review_reason,
            "validation_errors": [issue.as_dict() for issue in self.validation_errors],
            "verification_outcome": self.verification_outcome.value,
            "search_criteria": list(self.search_criteria),
            "comparison_fields_supplied": list(self.comparison_fields_supplied),
            "comparison_scope": self.comparison_scope.value,
            "comparison_summary": (
                self.comparison_summary.as_dict()
                if self.comparison_summary is not None
                else None
            ),
            "findings": [finding.as_dict() for finding in self.findings],
            "source_evidence": (
                self.source_evidence.as_dict()
                if self.source_evidence is not None
                else None
            ),
        }


class BrowserSession(Protocol):
    """Browser operations used by website workflows."""

    async def goto(
        self,
        url: str,
        *,
        timeout: float,
        handle_security_verification: bool = False,
    ) -> None:
        """Navigate to a URL and wait for the page to load."""

    async def click(self, selector: str, *, timeout: float) -> None:
        """Click the element identified by the selector."""

    async def fill(self, selector: str, value: str, *, timeout: float) -> None:
        """Replace the value of an input and dispatch change events."""

    async def select_option(self, selector: str, value: str, *, timeout: float) -> None:
        """Select a dropdown option by its HTML value."""

    async def wait_for(
        self,
        selector: str,
        *,
        timeout: float,
        state: str = "visible",
    ) -> None:
        """Wait for an element to be attached or visible."""

    async def text(self, selector: str, *, timeout: float) -> str:
        """Return the visible text of one element."""

    async def texts(self, selector: str, *, timeout: float) -> list[str]:
        """Return the visible text of all matching elements."""

    async def body_text(self) -> str:
        """Return the visible text of the page body."""

    async def input_value(self, selector: str, *, timeout: float) -> str:
        """Return the current value of an input or select."""

    async def has_element(self, selector: str) -> bool:
        """Return whether the selector currently matches an element."""

    async def click_and_download(
        self,
        selector: str,
        destination_dir: Path,
        *,
        timeout: float,
    ) -> Path:
        """Click a download trigger and return the saved file path."""


class Engine(Protocol):
    """Browser engine implementation used by the orchestrator."""

    name: str

    def open_session(self, settings: Any) -> AsyncContextManager[BrowserSession]:
        """Open one browser session and guarantee cleanup on exit."""


class Workflow(Protocol):
    """Website workflow callable with optional activity notifications."""

    async def __call__(
        self,
        record: VerificationRecord,
        session: BrowserSession,
        settings: Any,
        *,
        activity: ActivityCallback | None = None,
    ) -> WorkflowResult:
        """Execute one record inside a browser session."""


@dataclass(frozen=True)
class WebsiteConfig:
    """Manually configured supported website."""

    website_id: str
    host: str
    path: str
    approved_url: str
    preferred_engine: str
    compatible_engines: frozenset[str]
    engine_settings: dict[str, object]
    workflow: Workflow
    extractor: Callable[[str], SourceFields]
    comparison_fields: frozenset[str]
    validate_record: Callable[[VerificationRecord], ValidationResult]
    authority: str = ""
    search_criteria: Callable[[VerificationRecord], tuple[str, ...]] | None = None

    def criteria_for(self, record: VerificationRecord) -> tuple[str, ...]:
        """Return the website's actual search criteria for one record."""
        if self.search_criteria is None:
            return ()
        return tuple(self.search_criteria(record))

    def matches(self, raw_url: str) -> bool:
        """Return whether the URL is the approved HTTPS website URL."""
        text = (raw_url or "").strip()
        if not text:
            return False

        try:
            parts = urlsplit(text)
            port = parts.port
        except ValueError:
            return False

        if parts.scheme.lower() != "https":
            return False
        if parts.hostname != self.host:
            return False
        if port is not None:
            return False
        if parts.username is not None or parts.password is not None:
            return False
        if parts.query or parts.fragment:
            return False

        normalized_path = parts.path.rstrip("/") or "/"
        return normalized_path == self.path

    def settings_for(self, engine_name: str) -> object | None:
        """Return the saved settings for an engine, or ``None``."""
        if engine_name not in self.compatible_engines:
            return None
        return self.engine_settings.get(engine_name)


def normalized_text(value: str) -> str:
    """Collapse whitespace for safe text comparison."""
    return re.sub(r"\s+", " ", value or "").strip()
