"""Central orchestration controller for the mixed-engine POC."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from dotenv import dotenv_values

from .contract import (
    ActivityCallback,
    ConfigurationError,
    EngineTechnicalError,
    OutcomeStatus,
    PostProcessingResult,
    PostProcessingStatus,
    SecurityVerificationRequired,
    ValidationIssue,
    VerificationOutcome,
    VerificationRecord,
    VerificationStatus,
    WebsiteConfig,
    emit_activity,
)
from .engine_registry import engine_names, get_engine, ordered_engines
from .post_processing.outcome import (
    build_comparison_scope,
    build_comparison_summary,
    build_findings,
    build_source_evidence,
    compared_comparison_fields,
    requires_review,
    resolve_final_outcome,
    supplied_comparison_fields,
)
from .post_processing.pipeline import process_pdf
from .websites import resolve_website_config

logger = logging.getLogger(__name__)

ORCHESTRATION_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = ORCHESTRATION_DIR / ".env"
FORCE_ENGINE_ENV = "FORCE_ENGINE"


@dataclass(frozen=True)
class OrchestrationConfig:
    """Validated batch-level orchestration configuration."""

    force_engine: str | None = None

    @property
    def mode(self) -> str:
        return "forced" if self.force_engine else "default"


def load_orchestration_config(env_file: Path | None = None) -> OrchestrationConfig:
    """Load and validate the execution mode once before batch execution."""
    path = DEFAULT_ENV_FILE if env_file is None else Path(env_file)
    file_values: dict[str, str | None] = {}
    if path.exists():
        try:
            file_values = dict(dotenv_values(path))
        except (OSError, UnicodeDecodeError):
            raise ConfigurationError(
                f"Could not read orchestration configuration: {path.name}."
            ) from None

    if FORCE_ENGINE_ENV in os.environ:
        raw_force_engine: str | None = os.environ[FORCE_ENGINE_ENV]
    else:
        raw_force_engine = file_values.get(FORCE_ENGINE_ENV)

    force_engine = (raw_force_engine or "").strip() or None
    if force_engine is not None and get_engine(force_engine) is None:
        implemented = ", ".join(engine_names())
        raise ConfigurationError(
            f"Unsupported {FORCE_ENGINE_ENV}={force_engine!r}. "
            f"Registered engines: {implemented}."
        )

    return OrchestrationConfig(force_engine=force_engine)


class Orchestrator:
    """Execute records sequentially through configured websites and engines."""

    def __init__(
        self,
        config: OrchestrationConfig,
        activity_callback: ActivityCallback | None = None,
    ) -> None:
        self._config = config
        self._activity = activity_callback

    async def process_batch(
        self,
        records: Sequence[VerificationRecord],
        *,
        should_stop: Callable[[], bool] | None = None,
        on_record: Callable[[VerificationRecord, VerificationOutcome], None] | None = None,
    ) -> list[VerificationOutcome]:
        """Process every record in order without terminating on one failure."""
        batch = tuple(records)
        logger.info(
            "Batch execution started: records=%s mode=%s",
            len(batch),
            self._config.mode,
        )
        emit_activity(
            self._activity,
            "batch_started",
            f"Batch execution started for {len(batch)} records.",
        )
        outcomes: list[VerificationOutcome] = []
        for record in batch:
            if should_stop is not None and should_stop():
                break
            outcome = await self.process_record(record)
            outcomes.append(outcome)
            if on_record is not None:
                on_record(record, outcome)

        logger.info(
            "Batch execution finished: processed=%s total=%s pdf_downloaded=%s "
            "no_match=%s input_validation_errors=%s review_required=%s",
            len(outcomes),
            len(batch),
            sum(1 for outcome in outcomes if outcome.status is OutcomeStatus.PDF_DOWNLOADED),
            sum(1 for outcome in outcomes if outcome.status is OutcomeStatus.NO_MATCH),
            sum(
                1
                for outcome in outcomes
                if outcome.status is OutcomeStatus.INPUT_VALIDATION_ERROR
            ),
            sum(1 for outcome in outcomes if outcome.review_required),
        )
        emit_activity(
            self._activity,
            "batch_finished",
            f"Batch execution finished after {len(outcomes)} of {len(batch)} records.",
        )
        return outcomes

    async def process_record(self, record: VerificationRecord) -> VerificationOutcome:
        """Process one record and always return a normalized outcome."""
        started = time.perf_counter()
        emit_activity(
            self._activity,
            "record_started",
            "Record processing started.",
            source_row_number=record.source_row_number,
        )
        try:
            outcome = await self._process_record(record, started)
        except Exception as exc:
            logger.warning(
                "Record %s: unexpected orchestration failure (%s)",
                record.source_row_number,
                type(exc).__name__,
            )
            outcome = self._outcome(
                record,
                OutcomeStatus.TECHNICAL_FAILURE,
                "Unexpected orchestration failure. Human review required.",
                review_required=True,
                started=started,
            )
        logger.info(
            "Record %s: execution outcome=%s duration=%.2fs",
            record.source_row_number,
            outcome.status.value,
            outcome.duration_seconds,
        )
        emit_activity(
            self._activity,
            "record_outcome",
            f"Record outcome: {outcome.status.value}.",
            source_row_number=record.source_row_number,
        )
        return outcome

    async def _process_record(
        self,
        record: VerificationRecord,
        started: float,
    ) -> VerificationOutcome:
        logger.info("Record %s: processing started", record.source_row_number)
        website = resolve_website_config(record.website_url)
        if website is None:
            emit_activity(
                self._activity,
                "website_unsupported",
                "Website is not configured for orchestration.",
                source_row_number=record.source_row_number,
            )
            return self._outcome(
                record,
                OutcomeStatus.UNSUPPORTED_WEBSITE,
                "The website is not configured for orchestration.",
                review_required=True,
                source_visited=False,
                started=started,
            )

        logger.info(
            "Record %s: website identified=%s",
            record.source_row_number,
            website.website_id,
        )
        emit_activity(
            self._activity,
            "website_resolved",
            f"Website resolved: {website.website_id}.",
            source_row_number=record.source_row_number,
        )

        validation = website.validate_record(record)
        if not validation.valid:
            field_names = ",".join(issue.field for issue in validation.issues)
            logger.info(
                "Record %s: input validation failed fields=%s",
                record.source_row_number,
                field_names,
            )
            emit_activity(
                self._activity,
                "input_validation_failed",
                f"Input validation failed: {field_names}.",
                source_row_number=record.source_row_number,
            )
            return self._outcome(
                record,
                OutcomeStatus.INPUT_VALIDATION_ERROR,
                "Record has invalid source data.",
                website_id=website.website_id,
                website_authority=website.authority,
                official_url=website.approved_url,
                search_criteria=(),
                source_visited=False,
                validation_errors=validation.issues,
                started=started,
            )
        logger.info("Record %s: input validation passed", record.source_row_number)
        emit_activity(
            self._activity,
            "input_validation_passed",
            "Input validation passed.",
            source_row_number=record.source_row_number,
        )
        search_criteria = website.criteria_for(record)

        logger.info(
            "Record %s: execution mode=%s",
            record.source_row_number,
            self._config.mode,
        )

        candidates = self._candidate_engines(website)
        if not candidates:
            message = self._missing_configuration_message(website)
            emit_activity(
                self._activity,
                "engine_configuration_missing",
                "No validated engine configuration is available.",
                source_row_number=record.source_row_number,
            )
            return self._outcome(
                record,
                OutcomeStatus.MISSING_ENGINE_CONFIGURATION,
                message,
                website_id=website.website_id,
                website_authority=website.authority,
                official_url=website.approved_url,
                search_criteria=search_criteria,
                source_visited=False,
                review_required=True,
                started=started,
            )

        attempted: list[str] = []
        last_failure = ""

        for engine_name in candidates:
            engine = get_engine(engine_name)
            settings = website.settings_for(engine_name)
            if engine is None or settings is None:
                if self._config.force_engine:
                    return self._outcome(
                        record,
                        OutcomeStatus.MISSING_ENGINE_CONFIGURATION,
                        self._missing_configuration_message(website),
                        website_id=website.website_id,
                        website_authority=website.authority,
                        official_url=website.approved_url,
                        search_criteria=search_criteria,
                        source_visited=False,
                        review_required=True,
                        started=started,
                    )
                continue

            attempted.append(engine_name)
            logger.info(
                "Record %s: engine selected=%s",
                record.source_row_number,
                engine_name,
            )
            emit_activity(
                self._activity,
                "engine_selected",
                f"Engine selected: {engine_name}.",
                source_row_number=record.source_row_number,
            )

            session_opened = False
            cleanup_completed = False
            try:
                async with engine.open_session(settings) as session:
                    session_opened = True
                    emit_activity(
                        self._activity,
                        "browser_session_opened",
                        "Browser session opened.",
                        source_row_number=record.source_row_number,
                    )
                    result = await website.workflow(
                        record,
                        session,
                        settings,
                        activity=self._activity,
                    )
            except SecurityVerificationRequired as exc:
                logger.warning(
                    "Record %s: security verification required engine=%s",
                    record.source_row_number,
                    engine_name,
                )
                return self._outcome(
                    record,
                    OutcomeStatus.REVIEW_REQUIRED,
                    str(exc),
                    website_id=website.website_id,
                    website_authority=website.authority,
                    official_url=website.approved_url,
                    search_criteria=search_criteria,
                    engine=engine_name,
                    source_visited=None,
                    review_required=True,
                    started=started,
                )
            except EngineTechnicalError as exc:
                last_failure = exc.message
                logger.warning(
                    "Record %s: technical failure engine=%s code=%s",
                    record.source_row_number,
                    engine_name,
                    exc.code,
                )
                if self._config.force_engine:
                    return self._technical_failure(
                        record,
                        website,
                        engine_name,
                        exc.message,
                        search_criteria,
                        started,
                    )
                continue
            except Exception as exc:
                last_failure = "Unexpected engine failure."
                logger.warning(
                    "Record %s: unexpected engine failure engine=%s type=%s",
                    record.source_row_number,
                    engine_name,
                    type(exc).__name__,
                )
                if self._config.force_engine:
                    return self._technical_failure(
                        record,
                        website,
                        engine_name,
                        last_failure,
                        search_criteria,
                        started,
                    )
                continue
            else:
                cleanup_completed = True
            finally:
                if cleanup_completed:
                    emit_activity(
                        self._activity,
                        "browser_cleanup_completed",
                        "Browser cleanup completed.",
                        source_row_number=record.source_row_number,
                    )
                elif session_opened:
                    emit_activity(
                        self._activity,
                        "browser_cleanup_attempted",
                        "Browser cleanup attempted after a failure.",
                        source_row_number=record.source_row_number,
                    )

            logger.info(
                "Record %s: browser cleanup completed engine=%s",
                record.source_row_number,
                engine_name,
            )

            if result.status is OutcomeStatus.TECHNICAL_FAILURE:
                last_failure = result.message
                logger.warning(
                    "Record %s: workflow technical failure engine=%s",
                    record.source_row_number,
                    engine_name,
                )
                if self._config.force_engine:
                    return self._technical_failure(
                        record,
                        website,
                        engine_name,
                        result.message,
                        search_criteria,
                        started,
                        source_visited=result.source_visited,
                        source_retrieved_at=result.source_retrieved_at,
                    )
                continue

            if result.status is OutcomeStatus.PDF_DOWNLOADED:
                logger.info(
                    "Record %s: browser session closed; starting post-processing",
                    record.source_row_number,
                )
                emit_activity(
                    self._activity,
                    "post_processing_started",
                    "Browser closed; post-processing started.",
                    source_row_number=record.source_row_number,
                )
                post_processing = self._run_post_processing(
                    record,
                    website,
                    result.pdf_path,
                )
                verification_status, review_reason, post_review = (
                    self._post_processing_status(post_processing)
                )
                return self._outcome(
                    record,
                    result.status,
                    result.message,
                    website_id=website.website_id,
                    website_authority=website.authority,
                    official_url=website.approved_url,
                    search_criteria=search_criteria,
                    engine=engine_name,
                    pdf_path=result.pdf_path,
                    details=result.details,
                    review_required=post_review,
                    post_processing=post_processing,
                    verification_status=verification_status,
                    review_reason=review_reason,
                    source_visited=result.source_visited,
                    source_retrieved_at=result.source_retrieved_at,
                    started=started,
                )

            review_required = result.status in {
                OutcomeStatus.AMBIGUOUS_RESULT,
                OutcomeStatus.REVIEW_REQUIRED,
                OutcomeStatus.MISSING_ENGINE_CONFIGURATION,
            }
            return self._outcome(
                record,
                result.status,
                result.message,
                website_id=website.website_id,
                website_authority=website.authority,
                official_url=website.approved_url,
                search_criteria=search_criteria,
                engine=engine_name,
                pdf_path=result.pdf_path,
                details=result.details,
                review_required=review_required,
                source_visited=result.source_visited,
                source_retrieved_at=result.source_retrieved_at,
                started=started,
            )

        message = "No eligible engine completed the record. Human review required."
        if last_failure:
            message = f"{message} Last failure: {last_failure}"
        return self._outcome(
            record,
            OutcomeStatus.TECHNICAL_FAILURE,
            message,
            website_id=website.website_id,
            website_authority=website.authority,
            official_url=website.approved_url,
            search_criteria=search_criteria,
            engine=attempted[-1] if attempted else None,
            source_visited=None,
            review_required=True,
            started=started,
        )

    def _candidate_engines(self, website: WebsiteConfig) -> tuple[str, ...]:
        """Return the forced engine or preferred-then-registry candidates."""
        if self._config.force_engine:
            name = self._config.force_engine
            if website.settings_for(name) is None:
                return ()
            return (name,)

        preferred = website.preferred_engine
        if preferred not in engine_names() or website.settings_for(preferred) is None:
            return ()

        candidates = [preferred]
        for registration in ordered_engines():
            name = registration.name
            if name == preferred:
                continue
            if website.settings_for(name) is None:
                continue
            candidates.append(name)
        return tuple(candidates)

    def _missing_configuration_message(self, website: WebsiteConfig) -> str:
        if self._config.force_engine:
            return (
                f"Forced engine {self._config.force_engine!r} does not have "
                f"validated settings for website {website.website_id!r}."
            )
        return (
            f"No validated engine settings are available for website "
            f"{website.website_id!r}."
        )

    def _technical_failure(
        self,
        record: VerificationRecord,
        website: WebsiteConfig,
        engine_name: str,
        reason: str,
        search_criteria: tuple[str, ...],
        started: float,
        *,
        source_visited: bool | None = None,
        source_retrieved_at: str | None = None,
    ) -> VerificationOutcome:
        return self._outcome(
            record,
            OutcomeStatus.TECHNICAL_FAILURE,
            f"Forced engine mode: {reason} No fallback attempted; human review required.",
            website_id=website.website_id,
            website_authority=website.authority,
            official_url=website.approved_url,
            search_criteria=search_criteria,
            engine=engine_name,
            review_required=True,
            source_visited=source_visited,
            source_retrieved_at=source_retrieved_at,
            started=started,
        )

    def _run_post_processing(
        self,
        record: VerificationRecord,
        website: WebsiteConfig,
        pdf_path: Path | None,
    ) -> PostProcessingResult:
        """Run post-processing only after the browser session has closed."""
        if pdf_path is None:
            logger.warning(
                "Record %s: successful PDF artifact path was missing",
                record.source_row_number,
            )
            emit_activity(
                self._activity,
                "post_processing_failed",
                "The successful PDF artifact path was missing.",
                source_row_number=record.source_row_number,
            )
            return PostProcessingResult(
                status=PostProcessingStatus.PDF_EXTRACTION_FAILED,
                message="The successful PDF artifact path was missing.",
                error_code="pdf_missing",
                review_required=True,
            )

        try:
            return process_pdf(
                record,
                website.website_id,
                pdf_path,
                website.extractor,
                website.comparison_fields,
                activity=self._activity,
            )
        except Exception:
            logger.warning(
                "Record %s: post-processing failed unexpectedly",
                record.source_row_number,
            )
            emit_activity(
                self._activity,
                "post_processing_failed",
                "The post-processing pipeline failed unexpectedly.",
                source_row_number=record.source_row_number,
            )
            return PostProcessingResult(
                status=PostProcessingStatus.PIPELINE_FAILED,
                message="The common post-processing pipeline failed unexpectedly.",
                error_code="pipeline_failed",
                review_required=True,
            )

    def _post_processing_status(
        self,
        result: PostProcessingResult,
    ) -> tuple[VerificationStatus, str, bool]:
        if result.status is not PostProcessingStatus.COMPLETED:
            return (
                VerificationStatus.REVIEW_REQUIRED,
                result.message,
                True,
            )
        if result.review_required:
            return (
                VerificationStatus.REVIEW_REQUIRED,
                (
                    "One or more supplied fields require review; the owner has "
                    "not approved a final business comparison policy."
                ),
                True,
            )
        return (
            VerificationStatus.BUSINESS_VERDICT_PENDING,
            (
                "Technical field comparison completed; the owner has not "
                "approved license-status, expiry or name-variation rules for a "
                "final business verdict."
            ),
            False,
        )

    def _outcome(
        self,
        record: VerificationRecord,
        status: OutcomeStatus,
        message: str,
        *,
        website_id: str | None = None,
        website_authority: str = "",
        official_url: str = "",
        search_criteria: tuple[str, ...] = (),
        engine: str | None = None,
        pdf_path: Path | None = None,
        details: dict[str, str] | None = None,
        review_required: bool = False,
        started: float,
        post_processing: PostProcessingResult | None = None,
        verification_status: VerificationStatus = VerificationStatus.NOT_APPLICABLE,
        review_reason: str = "",
        validation_errors: tuple[ValidationIssue, ...] = (),
        source_visited: bool | None = None,
        source_retrieved_at: str | None = None,
    ) -> VerificationOutcome:
        # ``review_required`` is accepted for call-site compatibility; the
        # final verification outcome is authoritative and derives the flag.
        comparisons = post_processing.comparisons if post_processing else ()
        comparison_summary = build_comparison_summary(comparisons)
        comparison_fields_supplied = supplied_comparison_fields(record)
        comparison_fields_compared = compared_comparison_fields(comparisons)
        comparison_scope = build_comparison_scope(
            search_criteria,
            comparison_fields_supplied,
            comparison_summary,
        )
        verification_outcome = resolve_final_outcome(
            status,
            post_processing,
            comparison_summary,
            comparison_scope,
            comparison_fields_supplied,
            comparison_fields_compared,
        )
        final_review_required = requires_review(verification_outcome)
        findings = build_findings(
            status,
            message,
            post_processing,
            validation_errors,
        )
        completed_at = _utc_now()
        pdf_filename = Path(pdf_path).name if pdf_path is not None else None
        source_evidence = build_source_evidence(
            authority=website_authority,
            website_id=website_id or "",
            official_url=official_url,
            submitted_url=record.website_url,
            visited=source_visited,
            retrieved_at=source_retrieved_at,
            completed_at=completed_at,
            post_processing=post_processing,
            pdf_available=pdf_path is not None,
            pdf_filename=pdf_filename,
        )
        return VerificationOutcome(
            status=status,
            message=message,
            source_row_number=record.source_row_number,
            website_id=website_id,
            engine=engine,
            website_url=record.website_url,
            input_record=_input_record(record),
            pdf_path=pdf_path,
            details=details or {},
            review_required=final_review_required,
            duration_seconds=round(time.perf_counter() - started, 3),
            post_processing=post_processing,
            verification_status=verification_status,
            review_reason=review_reason,
            validation_errors=validation_errors,
            verification_outcome=verification_outcome,
            search_criteria=search_criteria,
            comparison_fields_supplied=comparison_fields_supplied,
            comparison_scope=comparison_scope,
            comparison_summary=comparison_summary,
            findings=findings,
            source_evidence=source_evidence,
        )


def _input_record(record: VerificationRecord) -> dict[str, str]:
    """Return the workbook-supplied values for the public result.

    Empty strings are preserved so the UI can distinguish "not supplied" from a
    value. These are input echoes only, never source evidence.
    """
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "full_name": record.full_name,
        "name_on_license": record.name_on_license,
        "license_number": record.license_number,
        "license_type": record.license_type,
        "license_status": record.license_status,
        "original_issue_date": record.original_issue_date,
        "current_issue_date": record.current_issue_date,
        "current_expiration_date": record.current_expiration_date,
        "compact_status": record.compact_status,
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
