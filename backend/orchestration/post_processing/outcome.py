"""Common final verification outcome, summary, findings and evidence helpers.

This module is deliberately independent of browser engines, website selectors,
FastAPI and SSE. It turns acquisition status plus field-comparison facts into
one authoritative information-verification outcome.
"""

from __future__ import annotations

from dataclasses import fields

from ..contract import (
    ComparisonOutcome,
    ComparisonScope,
    ComparisonSummary,
    FieldComparison,
    OutcomeStatus,
    PostProcessingResult,
    PostProcessingStatus,
    SourceEvidence,
    ValidationIssue,
    VerificationFinding,
    VerificationOutcomeCode,
    VerificationRecord,
)

_ROUTING_FIELDS = frozenset({"source_row_number", "website_url"})
_COMPARABLE_FIELDS = tuple(
    field.name
    for field in fields(VerificationRecord)
    if field.name not in _ROUTING_FIELDS
)
_FIELD_LABELS = {
    "first_name": "First name",
    "last_name": "Last name",
    "full_name": "Full name",
    "name_on_license": "Name on license",
    "license_number": "License number",
    "license_type": "License type",
    "license_status": "License status",
    "original_issue_date": "Original issue date",
    "current_issue_date": "Current issue date",
    "current_expiration_date": "Current expiration date",
    "compact_status": "Compact status",
}

_REVIEW_OUTCOMES = frozenset(
    {
        VerificationOutcomeCode.DISCREPANCY_FOUND,
        VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
    }
)


def supplied_comparison_fields(record: VerificationRecord) -> tuple[str, ...]:
    """Return every non-empty comparable input field, in stable order."""
    return tuple(
        name
        for name in _COMPARABLE_FIELDS
        if str(getattr(record, name, "")).strip()
    )


def compared_comparison_fields(
    comparisons: tuple[FieldComparison, ...],
) -> tuple[str, ...]:
    """Return fields that were actually evaluated as supplied entries."""
    return tuple(
        comparison.field
        for comparison in comparisons
        if comparison.outcome is not ComparisonOutcome.NOT_SUPPLIED
    )


def build_comparison_summary(
    comparisons: tuple[FieldComparison, ...],
) -> ComparisonSummary | None:
    """Count one comparison list once, or return ``None`` when absent."""
    if not comparisons:
        return None

    counts = {
        ComparisonOutcome.MATCH: 0,
        ComparisonOutcome.MISMATCH: 0,
        ComparisonOutcome.NOT_SUPPLIED: 0,
        ComparisonOutcome.MISSING_SOURCE: 0,
        ComparisonOutcome.UNCERTAIN: 0,
    }
    for comparison in comparisons:
        counts[comparison.outcome] += 1

    return ComparisonSummary(
        matched=counts[ComparisonOutcome.MATCH],
        mismatched=counts[ComparisonOutcome.MISMATCH],
        not_supplied=counts[ComparisonOutcome.NOT_SUPPLIED],
        missing_source=counts[ComparisonOutcome.MISSING_SOURCE],
        uncertain=counts[ComparisonOutcome.UNCERTAIN],
    )


def build_comparison_scope(
    search_criteria: tuple[str, ...],
    comparison_fields_supplied: tuple[str, ...],
    comparison_summary: ComparisonSummary | None,
) -> ComparisonScope:
    """Distinguish search-only records from records with additional claims."""
    if comparison_summary is None or not comparison_fields_supplied:
        return ComparisonScope.UNKNOWN
    if not search_criteria:
        return ComparisonScope.UNKNOWN

    supplied = set(comparison_fields_supplied)
    return (
        ComparisonScope.LOOKUP_ONLY
        if supplied.issubset(set(search_criteria))
        else ComparisonScope.COMPARISON
    )


def resolve_final_outcome(
    status: OutcomeStatus,
    post_processing: PostProcessingResult | None,
    comparison_summary: ComparisonSummary | None,
    comparison_scope: ComparisonScope,
    comparison_fields_supplied: tuple[str, ...] = (),
    comparison_fields_compared: tuple[str, ...] = (),
) -> VerificationOutcomeCode:
    """Resolve one authoritative information-verification outcome."""
    if status is OutcomeStatus.INPUT_VALIDATION_ERROR:
        return VerificationOutcomeCode.INPUT_ERROR
    if status is OutcomeStatus.NO_MATCH:
        return VerificationOutcomeCode.NO_MATCHING_RECORD
    if status is OutcomeStatus.PDF_DOWNLOADED:
        return _resolve_pdf_outcome(
            post_processing,
            comparison_summary,
            comparison_scope,
            comparison_fields_supplied,
            comparison_fields_compared,
        )
    return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW


def requires_review(outcome: VerificationOutcomeCode) -> bool:
    """Return whether the final outcome is review-required by policy."""
    return outcome in _REVIEW_OUTCOMES


def build_findings(
    status: OutcomeStatus,
    message: str,
    post_processing: PostProcessingResult | None,
    validation_errors: tuple[ValidationIssue, ...],
) -> tuple[VerificationFinding, ...]:
    """Build concise business findings without NOT_SUPPLIED or PDF noise."""
    findings: list[VerificationFinding] = []
    seen: set[tuple[str, str, str]] = set()

    def add(
        code: str,
        *,
        field: str = "",
        supplied: str = "",
        source: str = "",
        text: str = "",
    ) -> None:
        key = (code, field, text)
        if key in seen:
            return
        seen.add(key)
        findings.append(
            VerificationFinding(
                code=code,
                field=field,
                supplied=supplied,
                source=source,
                message=text,
            )
        )

    if status is OutcomeStatus.INPUT_VALIDATION_ERROR:
        for issue in validation_errors:
            add(
                "input_validation_error",
                field=issue.field,
                text=issue.message or issue.code,
            )
        if not findings:
            add("input_validation_error", text=message or "Input is invalid.")
    elif status is OutcomeStatus.NO_MATCH:
        add(
            "no_matching_record",
            text=message or "No matching license record was found.",
        )
    elif status is OutcomeStatus.AMBIGUOUS_RESULT:
        add(
            "multiple_matches",
            text=message or "Multiple matching records require human review.",
        )
    elif status is OutcomeStatus.UNSUPPORTED_WEBSITE:
        add(
            "unsupported_website",
            text=message or "The website is not configured for orchestration.",
        )
    elif status is OutcomeStatus.MISSING_ENGINE_CONFIGURATION:
        add(
            "missing_engine_configuration",
            text=message or "No validated engine configuration is available.",
        )
    elif status is OutcomeStatus.TECHNICAL_FAILURE:
        add(
            "technical_failure",
            text=message or "A technical failure requires human review.",
        )
    elif status is OutcomeStatus.CONFIGURATION_ERROR:
        add(
            "configuration_error",
            text=message or "An orchestration configuration error occurred.",
        )
    elif status is OutcomeStatus.REVIEW_REQUIRED:
        add(
            "review_required",
            text=message or "Human review is required.",
        )

    if post_processing is not None:
        for comparison in post_processing.comparisons:
            if comparison.outcome is ComparisonOutcome.MISMATCH:
                label = _field_label(comparison.field)
                add(
                    "field_mismatch",
                    field=comparison.field,
                    supplied=comparison.supplied,
                    source=comparison.source,
                    text=(
                        f"{label} discrepancy: submitted "
                        f"{comparison.supplied or '(not supplied)'}; official "
                        f"source {comparison.source or '(not available)'}."
                    ),
                )
            elif comparison.outcome is ComparisonOutcome.MISSING_SOURCE:
                label = _field_label(comparison.field)
                unsupported = "does not declare" in (comparison.note or "").lower()
                add(
                    "source_field_missing",
                    field=comparison.field,
                    supplied=comparison.supplied,
                    source=comparison.source,
                    text=(
                        f"{label} is not supported by the configured website."
                        if unsupported
                        else f"{label} is missing from the official source."
                    ),
                )
            elif comparison.outcome is ComparisonOutcome.UNCERTAIN:
                label = _field_label(comparison.field)
                add(
                    "comparison_uncertain",
                    field=comparison.field,
                    supplied=comparison.supplied,
                    source=comparison.source,
                    text=(
                        f"{label} could not be compared consistently and "
                        "requires human review."
                    ),
                )

        if post_processing.status is not PostProcessingStatus.COMPLETED:
            add(
                "post_processing_failed",
                text=post_processing.message
                or "Post-processing did not complete successfully.",
            )

    if status is OutcomeStatus.PDF_DOWNLOADED and post_processing is None:
        add(
            "post_processing_failed",
            text="Post-processing did not produce a comparison result.",
        )

    if (
        status is OutcomeStatus.PDF_DOWNLOADED
        and post_processing is not None
        and post_processing.review_required
        and not findings
    ):
        add(
            "review_required",
            text="The comparison result requires human review.",
        )

    return tuple(findings)


def build_source_evidence(
    *,
    authority: str,
    website_id: str,
    official_url: str,
    submitted_url: str,
    visited: bool | None,
    retrieved_at: str | None,
    completed_at: str,
    post_processing: PostProcessingResult | None,
    pdf_available: bool,
    pdf_filename: str | None,
) -> SourceEvidence:
    """Build public evidence without paths, screenshots or guessed facts."""
    return SourceEvidence(
        authority=authority,
        website_id=website_id,
        official_url=official_url,
        submitted_url=submitted_url,
        visited=visited,
        retrieved_at=retrieved_at,
        completed_at=completed_at,
        source_fields_available=(
            post_processing is not None
            and post_processing.source_fields is not None
        ),
        pdf_available=pdf_available,
        pdf_filename=pdf_filename,
    )


def _resolve_pdf_outcome(
    post_processing: PostProcessingResult | None,
    comparison_summary: ComparisonSummary | None,
    comparison_scope: ComparisonScope,
    comparison_fields_supplied: tuple[str, ...],
    comparison_fields_compared: tuple[str, ...],
) -> VerificationOutcomeCode:
    if post_processing is None:
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if post_processing.status is not PostProcessingStatus.COMPLETED:
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_summary is None:
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_summary.mismatched > 0:
        return VerificationOutcomeCode.DISCREPANCY_FOUND
    if (
        comparison_summary.missing_source > 0
        or comparison_summary.uncertain > 0
        or post_processing.review_required
    ):
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_summary.compared == 0:
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    # Every supplied comparable field must have an evaluated entry. A list
    # that omits a supplied field is incomplete, not a successful comparison.
    if not set(comparison_fields_supplied).issubset(
        set(comparison_fields_compared)
    ):
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_summary.compared != len(comparison_fields_supplied):
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_summary.matched != comparison_summary.compared:
        return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW
    if comparison_scope is ComparisonScope.COMPARISON:
        return VerificationOutcomeCode.VERIFIED
    if comparison_scope is ComparisonScope.LOOKUP_ONLY:
        return VerificationOutcomeCode.RECORD_FOUND
    return VerificationOutcomeCode.NEEDS_HUMAN_REVIEW


def _field_label(field: str) -> str:
    return _FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
