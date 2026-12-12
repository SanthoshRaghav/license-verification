"""Coordinate PDF extraction, website field extraction and comparison."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from ..contract import (
    ActivityCallback,
    ComparisonOutcome,
    PdfExtractionError,
    PostProcessingResult,
    PostProcessingStatus,
    SourceExtractionError,
    SourceFields,
    VerificationRecord,
    emit_activity,
)
from .comparator import compare_fields
from .extractor import extract_pdf_text
from .normalizer import normalize_record, normalize_source_fields

logger = logging.getLogger(__name__)

_REVIEW_OUTCOMES = frozenset(
    {
        ComparisonOutcome.MISMATCH,
        ComparisonOutcome.MISSING_SOURCE,
        ComparisonOutcome.UNCERTAIN,
    }
)


def process_pdf(
    record: VerificationRecord,
    website_id: str,
    pdf_path: str | Path,
    website_extractor: Callable[[str], SourceFields],
    comparison_fields: frozenset[str],
    activity: ActivityCallback | None = None,
) -> PostProcessingResult:
    """Run the common pipeline against one successfully downloaded PDF."""
    row = record.source_row_number

    logger.info("Record %s: PDF extraction started website=%s", row, website_id)
    emit_activity(
        activity,
        "pdf_extraction_started",
        "PDF text extraction started.",
        source_row_number=row,
    )
    try:
        extracted = extract_pdf_text(pdf_path)
    except PdfExtractionError as exc:
        logger.warning("Record %s: PDF extraction failed code=%s", row, exc.code)
        emit_activity(
            activity,
            "post_processing_failed",
            f"PDF extraction failed: {exc.code}.",
            source_row_number=row,
        )
        return PostProcessingResult(
            status=PostProcessingStatus.PDF_EXTRACTION_FAILED,
            message=exc.message,
            error_code=exc.code,
            review_required=True,
        )
    logger.info(
        "Record %s: PDF extraction completed pages=%s characters=%s",
        row,
        extracted.page_count,
        len(extracted.text),
    )
    emit_activity(
        activity,
        "pdf_extraction_completed",
        "PDF text extraction completed.",
        source_row_number=row,
    )

    try:
        source = website_extractor(extracted.text)
        if not isinstance(source, SourceFields):
            raise SourceExtractionError(
                "invalid_source_fields",
                "The website extractor returned an unsupported source model.",
            )
    except SourceExtractionError as exc:
        logger.warning(
            "Record %s: source field extraction failed code=%s",
            row,
            exc.code,
        )
        emit_activity(
            activity,
            "post_processing_failed",
            f"Source field extraction failed: {exc.code}.",
            source_row_number=row,
        )
        return PostProcessingResult(
            status=PostProcessingStatus.SOURCE_EXTRACTION_FAILED,
            message=exc.message,
            error_code=exc.code,
            review_required=True,
            page_count=extracted.page_count,
            text_length=len(extracted.text),
        )
    except Exception:
        logger.warning("Record %s: source field extraction failed unexpectedly", row)
        emit_activity(
            activity,
            "post_processing_failed",
            "Source field extraction failed.",
            source_row_number=row,
        )
        return PostProcessingResult(
            status=PostProcessingStatus.SOURCE_EXTRACTION_FAILED,
            message="The website report fields could not be extracted reliably.",
            error_code="source_extraction_failed",
            review_required=True,
            page_count=extracted.page_count,
            text_length=len(extracted.text),
        )
    logger.info("Record %s: source fields extracted", row)
    emit_activity(
        activity,
        "source_fields_extracted",
        "Website source fields extracted.",
        source_row_number=row,
    )

    try:
        supplied_normalized = normalize_record(record)
        source_normalized = normalize_source_fields(source)
    except Exception:
        logger.warning("Record %s: normalization failed", row)
        emit_activity(
            activity,
            "post_processing_failed",
            "Input/source normalization failed.",
            source_row_number=row,
        )
        return PostProcessingResult(
            status=PostProcessingStatus.COMPARISON_FAILED,
            message="Input and source values could not be normalized.",
            error_code="normalization_failed",
            review_required=True,
            source_fields=source,
            page_count=extracted.page_count,
            text_length=len(extracted.text),
        )
    logger.info("Record %s: normalization completed", row)
    emit_activity(
        activity,
        "normalization_completed",
        "Input and source normalization completed.",
        source_row_number=row,
    )

    try:
        comparisons = compare_fields(
            record,
            source,
            comparison_fields,
            supplied_normalized,
            source_normalized,
        )
    except Exception:
        logger.warning("Record %s: comparison failed", row)
        emit_activity(
            activity,
            "post_processing_failed",
            "Field comparison failed.",
            source_row_number=row,
        )
        return PostProcessingResult(
            status=PostProcessingStatus.COMPARISON_FAILED,
            message="Input and source values could not be compared.",
            error_code="comparison_failed",
            review_required=True,
            source_fields=source,
            page_count=extracted.page_count,
            text_length=len(extracted.text),
        )

    review_required = any(
        comparison.outcome in _REVIEW_OUTCOMES for comparison in comparisons
    )
    logger.info(
        "Record %s: comparison completed fields=%s review_required=%s",
        row,
        len(comparisons),
        review_required,
    )
    emit_activity(
        activity,
        "comparison_completed",
        "Field comparison completed.",
        source_row_number=row,
    )

    status = PostProcessingStatus.COMPLETED
    message = "Post-processing completed."
    if review_required:
        message = "Post-processing completed with fields requiring review."
        logger.info("Record %s: final result review required", row)
        emit_activity(
            activity,
            "post_processing_completed",
            "Post-processing completed with review-required fields.",
            source_row_number=row,
        )
    else:
        logger.info("Record %s: final result ready", row)
        emit_activity(
            activity,
            "post_processing_completed",
            "Post-processing completed.",
            source_row_number=row,
        )

    return PostProcessingResult(
        status=status,
        message=message,
        source_fields=source,
        comparisons=comparisons,
        review_required=review_required,
        page_count=extracted.page_count,
        text_length=len(extracted.text),
    )
