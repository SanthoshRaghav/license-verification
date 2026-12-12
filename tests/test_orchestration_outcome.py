"""Focused final-outcome, evidence, summary and fallback regression tests."""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.orchestration.contract import (
    ComparisonOutcome,
    ComparisonScope,
    FieldComparison,
    OutcomeStatus,
    PostProcessingResult,
    PostProcessingStatus,
    SourceFields,
    ValidationIssue,
    ValidationResult,
    VerificationOutcomeCode,
    VerificationRecord,
    WebsiteConfig,
    WorkflowResult,
)
from backend.orchestration.orchestrator import (
    OrchestrationConfig,
    Orchestrator,
)
from backend.orchestration.post_processing.outcome import (
    build_comparison_scope,
    build_comparison_summary,
    build_findings,
    resolve_final_outcome,
)
from backend.orchestration.runs import RunState, _public_result
from backend.orchestration.websites import TEXAS_WEBSITE

WORKFLOW_URL = "https://txbn.boardsofnursing.org/licenselookup"


def _record(**overrides) -> VerificationRecord:
    values = {
        "source_row_number": 2,
        "website_url": WORKFLOW_URL,
        "first_name": "",
        "last_name": "",
        "license_number": "640336",
        "license_type": "RN",
    }
    values.update(overrides)
    return VerificationRecord(**values)


def _comparison(field: str, outcome: ComparisonOutcome, supplied="x", source="x"):
    note = ""
    if outcome is ComparisonOutcome.NOT_SUPPLIED:
        note = "Input field was not supplied."
    elif outcome is ComparisonOutcome.MISSING_SOURCE:
        note = "Source report did not provide this field."
    elif outcome is ComparisonOutcome.UNCERTAIN:
        note = "Comparison is ambiguous."
    return FieldComparison(field, supplied, source, outcome, note)


def _pp(
    *,
    status: PostProcessingStatus = PostProcessingStatus.COMPLETED,
    review_required: bool = False,
    comparisons: tuple[FieldComparison, ...] = (),
) -> PostProcessingResult:
    return PostProcessingResult(
        status=status,
        message=(
            "Post-processing completed."
            if status is PostProcessingStatus.COMPLETED
            else "Post-processing failed."
        ),
        source_fields=SourceFields(
            license_number="640336",
            license_type="RN",
            license_status="Delinquent",
        ),
        comparisons=comparisons,
        review_required=review_required,
    )


def _summary(comparisons: tuple[FieldComparison, ...]):
    return build_comparison_summary(comparisons)


class FinalOutcomeResolverTests(unittest.TestCase):
    def _resolve(
        self,
        status: OutcomeStatus,
        post_processing: PostProcessingResult | None,
        comparisons: tuple[FieldComparison, ...],
        scope: ComparisonScope,
        supplied_fields: tuple[str, ...] | None = None,
    ) -> VerificationOutcomeCode:
        if supplied_fields is None:
            supplied_fields = tuple(
                comparison.field
                for comparison in comparisons
                if comparison.outcome is not ComparisonOutcome.NOT_SUPPLIED
            )
        compared_fields = tuple(
            comparison.field
            for comparison in comparisons
            if comparison.outcome is not ComparisonOutcome.NOT_SUPPLIED
        )
        return resolve_final_outcome(
            status,
            post_processing,
            _summary(comparisons),
            scope,
            supplied_fields,
            compared_fields,
        )

    def test_all_supplied_fields_match_with_additional_claims_is_verified(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MATCH, "Delinquent", "Delinquent"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(comparisons=comparisons),
                comparisons,
                ComparisonScope.COMPARISON,
            ),
            VerificationOutcomeCode.VERIFIED,
        )

    def test_search_only_match_is_record_found(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.NOT_SUPPLIED, "", "Delinquent"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(comparisons=comparisons),
                comparisons,
                ComparisonScope.LOOKUP_ONLY,
            ),
            VerificationOutcomeCode.RECORD_FOUND,
        )

    def test_any_mismatch_is_discrepancy_even_with_missing_and_uncertain(self) -> None:
        comparisons = (
            _comparison("license_status", ComparisonOutcome.MISMATCH, "Active", "Delinquent"),
            _comparison("current_issue_date", ComparisonOutcome.MISSING_SOURCE, "01/01/2020", ""),
            _comparison("full_name", ComparisonOutcome.UNCERTAIN, "John Smith", "JOHN WESLEY SMITH"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(review_required=True, comparisons=comparisons),
                comparisons,
                ComparisonScope.COMPARISON,
            ),
            VerificationOutcomeCode.DISCREPANCY_FOUND,
        )

    def test_missing_source_only_is_human_review(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_status", ComparisonOutcome.MISSING_SOURCE, "Active", ""),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(review_required=True, comparisons=comparisons),
                comparisons,
                ComparisonScope.COMPARISON,
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_uncertain_only_is_human_review(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("full_name", ComparisonOutcome.UNCERTAIN, "John Smith", "JOHN WESLEY SMITH"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(review_required=True, comparisons=comparisons),
                comparisons,
                ComparisonScope.COMPARISON,
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_empty_comparison_list_is_never_success(self) -> None:
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(),
                (),
                ComparisonScope.UNKNOWN,
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_all_not_supplied_is_never_success(self) -> None:
        comparisons = (
            _comparison("license_status", ComparisonOutcome.NOT_SUPPLIED, "", "Delinquent"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(comparisons=comparisons),
                comparisons,
                ComparisonScope.UNKNOWN,
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_post_processing_failure_is_human_review(self) -> None:
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(status=PostProcessingStatus.PDF_EXTRACTION_FAILED, review_required=True),
                (),
                ComparisonScope.UNKNOWN,
                ("license_number", "license_type"),
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_incomplete_comparison_list_is_human_review(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
        )
        self.assertEqual(
            self._resolve(
                OutcomeStatus.PDF_DOWNLOADED,
                _pp(comparisons=comparisons),
                comparisons,
                ComparisonScope.COMPARISON,
                ("license_number", "license_type"),
            ),
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )

    def test_early_statuses_map_to_policy_outcomes(self) -> None:
        cases = {
            OutcomeStatus.INPUT_VALIDATION_ERROR: VerificationOutcomeCode.INPUT_ERROR,
            OutcomeStatus.NO_MATCH: VerificationOutcomeCode.NO_MATCHING_RECORD,
            OutcomeStatus.AMBIGUOUS_RESULT: VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
            OutcomeStatus.UNSUPPORTED_WEBSITE: VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
            OutcomeStatus.MISSING_ENGINE_CONFIGURATION: VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
            OutcomeStatus.TECHNICAL_FAILURE: VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
            OutcomeStatus.REVIEW_REQUIRED: VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        }
        for status, expected in cases.items():
            with self.subTest(status=status.value):
                self.assertEqual(
                    self._resolve(status, None, (), ComparisonScope.UNKNOWN),
                    expected,
                )

    def test_comparison_scope_is_unknown_without_search_or_summary(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
        )
        self.assertEqual(
            build_comparison_scope((), ("license_number",), _summary(comparisons)),
            ComparisonScope.UNKNOWN,
        )
        self.assertEqual(
            build_comparison_scope(("license_number",), ("license_number",), None),
            ComparisonScope.UNKNOWN,
        )


class FindingsTests(unittest.TestCase):
    def test_mismatch_and_missing_and_uncertain_are_concise(self) -> None:
        comparisons = (
            _comparison("license_status", ComparisonOutcome.MISMATCH, "Active", "Delinquent"),
            _comparison("current_issue_date", ComparisonOutcome.MISSING_SOURCE, "01/01/2020", ""),
            _comparison("full_name", ComparisonOutcome.UNCERTAIN, "John Smith", "JOHN WESLEY SMITH"),
            _comparison("compact_status", ComparisonOutcome.NOT_SUPPLIED, "", "N/A"),
        )
        findings = build_findings(
            OutcomeStatus.PDF_DOWNLOADED,
            "The matching license record was found and the report PDF was downloaded.",
            _pp(review_required=True, comparisons=comparisons),
            (),
        )
        codes = [finding.code for finding in findings]
        self.assertIn("field_mismatch", codes)
        self.assertIn("source_field_missing", codes)
        self.assertIn("comparison_uncertain", codes)
        self.assertNotIn("not_supplied", codes)
        self.assertFalse(
            any("report PDF was downloaded" in finding.message for finding in findings)
        )
        mismatch = next(f for f in findings if f.code == "field_mismatch")
        self.assertEqual(mismatch.field, "license_status")
        self.assertEqual(mismatch.supplied, "Active")
        self.assertEqual(mismatch.source, "Delinquent")
        self.assertIn("License status discrepancy", mismatch.message)

    def test_no_match_and_input_error_findings(self) -> None:
        no_match = build_findings(
            OutcomeStatus.NO_MATCH,
            "No matching license record was found.",
            None,
            (),
        )
        self.assertEqual(no_match[0].code, "no_matching_record")

        input_error = build_findings(
            OutcomeStatus.INPUT_VALIDATION_ERROR,
            "Record has invalid source data.",
            None,
            (
                ValidationIssue("license_type", "missing_license_type", "License Type is required."),
            ),
        )
        self.assertEqual(input_error[0].code, "input_validation_error")
        self.assertEqual(input_error[0].field, "license_type")
        self.assertIn("required", input_error[0].message)

    def test_post_processing_failure_finding(self) -> None:
        findings = build_findings(
            OutcomeStatus.PDF_DOWNLOADED,
            "PDF downloaded.",
            _pp(status=PostProcessingStatus.PDF_EXTRACTION_FAILED, review_required=True),
            (),
        )
        self.assertEqual(findings[0].code, "post_processing_failed")
        self.assertFalse(any("not supplied" in f.message.lower() for f in findings))


class OutcomeSerializationAndEvidenceTests(unittest.TestCase):
    def _make_outcome(
        self,
        *,
        status: OutcomeStatus = OutcomeStatus.PDF_DOWNLOADED,
        record: VerificationRecord | None = None,
        post_processing: PostProcessingResult | None = None,
        website_id: str = TEXAS_WEBSITE.website_id,
        authority: str = TEXAS_WEBSITE.authority,
        official_url: str = TEXAS_WEBSITE.approved_url,
        search_criteria: tuple[str, ...] = ("license_number", "license_type"),
        source_visited: bool | None = True,
        source_retrieved_at: str | None = "2026-12-12T00:00:00Z",
        pdf_path: Path | None = None,
        validation_errors: tuple[ValidationIssue, ...] = (),
    ):
        return Orchestrator(OrchestrationConfig())._outcome(
            record or _record(),
            status,
            "Synthetic outcome.",
            website_id=website_id,
            website_authority=authority,
            official_url=official_url,
            search_criteria=search_criteria,
            post_processing=post_processing,
            source_visited=source_visited,
            source_retrieved_at=source_retrieved_at,
            pdf_path=pdf_path,
            validation_errors=validation_errors,
            started=time.perf_counter(),
        )

    def test_verified_outcome_preserves_delinquent_source_status(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MATCH, "Delinquent", "Delinquent"),
        )
        outcome = self._make_outcome(
            record=_record(license_status="Delinquent"),
            post_processing=_pp(comparisons=comparisons),
        )
        self.assertEqual(
            outcome.verification_outcome,
            VerificationOutcomeCode.VERIFIED,
        )
        self.assertFalse(outcome.review_required)
        self.assertEqual(
            outcome.post_processing.source_fields.license_status,
            "Delinquent",
        )
        self.assertEqual(outcome.comparison_scope, ComparisonScope.COMPARISON)
        self.assertEqual(outcome.comparison_summary.matched, 3)

    def test_record_found_for_search_only(self) -> None:
        comparisons = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
        )
        outcome = self._make_outcome(
            record=_record(),
            post_processing=_pp(comparisons=comparisons),
        )
        self.assertEqual(outcome.verification_outcome, VerificationOutcomeCode.RECORD_FOUND)
        self.assertEqual(outcome.comparison_scope, ComparisonScope.LOOKUP_ONLY)

    def test_invalid_input_evidence_is_not_visited(self) -> None:
        outcome = self._make_outcome(
            status=OutcomeStatus.INPUT_VALIDATION_ERROR,
            post_processing=None,
            search_criteria=(),
            source_visited=False,
            source_retrieved_at=None,
            validation_errors=(
                ValidationIssue("license_type", "missing_license_type", "License Type is required."),
            ),
        )
        self.assertEqual(outcome.verification_outcome, VerificationOutcomeCode.INPUT_ERROR)
        self.assertFalse(outcome.review_required)
        self.assertEqual(outcome.source_evidence.visited, False)
        self.assertIsNone(outcome.source_evidence.retrieved_at)
        self.assertIsNotNone(outcome.source_evidence.completed_at)
        self.assertEqual(outcome.source_evidence.official_url, TEXAS_WEBSITE.approved_url)
        self.assertEqual(outcome.source_evidence.submitted_url, WORKFLOW_URL)
        self.assertFalse(outcome.source_evidence.source_fields_available)
        self.assertFalse(outcome.source_evidence.pdf_available)
        self.assertEqual(outcome.findings[0].code, "input_validation_error")

    def test_unsupported_website_has_no_official_source(self) -> None:
        outcome = self._make_outcome(
            status=OutcomeStatus.UNSUPPORTED_WEBSITE,
            website_id="",
            authority="",
            official_url="",
            search_criteria=(),
            source_visited=False,
            source_retrieved_at=None,
        )
        self.assertEqual(
            outcome.verification_outcome,
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )
        self.assertTrue(outcome.review_required)
        self.assertEqual(outcome.source_evidence.official_url, "")
        self.assertEqual(outcome.source_evidence.authority, "")
        self.assertFalse(outcome.source_evidence.visited)

    def test_post_processing_failure_never_becomes_verified(self) -> None:
        outcome = self._make_outcome(
            post_processing=_pp(
                status=PostProcessingStatus.PDF_EXTRACTION_FAILED,
                review_required=True,
            ),
            pdf_path=Path("/tmp/evidence.pdf"),
        )
        self.assertEqual(
            outcome.verification_outcome,
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )
        self.assertTrue(outcome.review_required)
        self.assertTrue(outcome.source_evidence.pdf_available)
        self.assertEqual(outcome.findings[0].code, "post_processing_failed")

    def test_public_serializer_strips_paths_and_keeps_evidence(self) -> None:
        outcome = self._make_outcome(
            post_processing=_pp(
                comparisons=(
                    _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
                    _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
                )
            ),
            pdf_path=Path("/tmp/evidence.pdf"),
        )
        payload = _public_result(outcome)
        self.assertNotIn("pdf_path", payload)
        self.assertNotIn("/tmp/", json.dumps(payload))
        self.assertEqual(payload["pdf_filename"], "evidence.pdf")
        self.assertTrue(payload["pdf_available"])
        self.assertEqual(payload["source_evidence"]["pdf_filename"], "evidence.pdf")
        self.assertTrue(payload["source_evidence"]["pdf_available"])


class SummaryCountTests(unittest.TestCase):
    def test_counts_use_unique_completed_outcomes_and_exclusive_categories(self) -> None:
        records = (
            _record(source_row_number=1, license_status="Delinquent"),
            _record(source_row_number=2),
            _record(source_row_number=3, license_status="Active"),
            _record(source_row_number=4, license_status="Active"),
            _record(source_row_number=5),
            _record(source_row_number=6),
        )
        run = RunState(records, OrchestrationConfig())
        comparisons_match = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MATCH, "Delinquent", "Delinquent"),
        )
        comparisons_lookup = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
        )
        comparisons_mismatch = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MISMATCH, "Active", "Delinquent"),
        )
        comparisons_missing = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MISSING_SOURCE, "Active", ""),
        )

        verified = Orchestrator(OrchestrationConfig())._outcome(
            records[0],
            OutcomeStatus.PDF_DOWNLOADED,
            "verified",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            post_processing=_pp(comparisons=comparisons_match),
            started=time.perf_counter(),
        )
        record_found = Orchestrator(OrchestrationConfig())._outcome(
            records[1],
            OutcomeStatus.PDF_DOWNLOADED,
            "lookup",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            post_processing=_pp(comparisons=comparisons_lookup),
            started=time.perf_counter(),
        )
        discrepancy = Orchestrator(OrchestrationConfig())._outcome(
            records[2],
            OutcomeStatus.PDF_DOWNLOADED,
            "discrepancy",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            post_processing=_pp(review_required=True, comparisons=comparisons_mismatch),
            started=time.perf_counter(),
        )
        review = Orchestrator(OrchestrationConfig())._outcome(
            records[3],
            OutcomeStatus.PDF_DOWNLOADED,
            "review",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            post_processing=_pp(review_required=True, comparisons=comparisons_missing),
            started=time.perf_counter(),
        )
        no_match = Orchestrator(OrchestrationConfig())._outcome(
            records[4],
            OutcomeStatus.NO_MATCH,
            "no match",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            source_visited=True,
            source_retrieved_at="2026-12-12T00:00:00Z",
            started=time.perf_counter(),
        )
        input_error = Orchestrator(OrchestrationConfig())._outcome(
            records[5],
            OutcomeStatus.INPUT_VALIDATION_ERROR,
            "input",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            source_visited=False,
            started=time.perf_counter(),
        )

        for record, outcome in zip(
            records,
            (verified, record_found, discrepancy, review, no_match, input_error),
        ):
            run.on_record(record, outcome)

        summary = run.snapshot()
        self.assertEqual(summary["processed_count"], 6)
        self.assertEqual(summary["successful_count"], 2)
        self.assertEqual(summary["discrepancy_count"], 1)
        self.assertEqual(summary["needs_human_review_count"], 1)
        self.assertEqual(summary["review_required_count"], 2)
        self.assertEqual(
            summary["verification_outcome_counts"],
            {
                "VERIFIED": 1,
                "RECORD_FOUND": 1,
                "DISCREPANCY_FOUND": 1,
                "NEEDS_HUMAN_REVIEW": 1,
                "NO_MATCHING_RECORD": 1,
                "INPUT_ERROR": 1,
            },
        )
        self.assertEqual(summary["input_validation_error_count"], 1)
        self.assertEqual(summary["pdf_downloaded_count"], 4)

    def test_representative_outcome_counters_are_mutually_exclusive(self) -> None:
        records = (
            _record(source_row_number=1, license_status="Delinquent"),
            _record(source_row_number=2, license_status="Active"),
            _record(source_row_number=3, current_issue_date="01/01/2020"),
            _record(source_row_number=4),
        )
        run = RunState(records, OrchestrationConfig())
        comparisons_match = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MATCH, "Delinquent", "Delinquent"),
        )
        comparisons_mismatch = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("license_status", ComparisonOutcome.MISMATCH, "Active", "Delinquent"),
        )
        comparisons_missing = (
            _comparison("license_number", ComparisonOutcome.MATCH, "640336", "640336"),
            _comparison("license_type", ComparisonOutcome.MATCH, "RN", "RN"),
            _comparison("current_issue_date", ComparisonOutcome.MISSING_SOURCE, "01/01/2020", ""),
        )

        def pdf_outcome(record, comparisons, *, review=False):
            return Orchestrator(OrchestrationConfig())._outcome(
                record,
                OutcomeStatus.PDF_DOWNLOADED,
                "Synthetic representative outcome.",
                website_id=TEXAS_WEBSITE.website_id,
                website_authority=TEXAS_WEBSITE.authority,
                official_url=TEXAS_WEBSITE.approved_url,
                search_criteria=("license_number", "license_type"),
                post_processing=_pp(
                    review_required=review,
                    comparisons=comparisons,
                ),
                started=time.perf_counter(),
            )

        verified = pdf_outcome(records[0], comparisons_match)
        discrepancy = pdf_outcome(
            records[1],
            comparisons_mismatch,
            review=True,
        )
        review = pdf_outcome(records[2], comparisons_missing, review=True)
        no_match = Orchestrator(OrchestrationConfig())._outcome(
            records[3],
            OutcomeStatus.NO_MATCH,
            "No matching record.",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            source_visited=True,
            started=time.perf_counter(),
        )

        for record, outcome in zip(
            records,
            (verified, discrepancy, review, no_match),
        ):
            run.on_record(record, outcome)

        summary = run.snapshot()
        self.assertEqual(summary["processed_count"], 4)
        self.assertEqual(summary["successful_count"], 1)
        self.assertEqual(summary["discrepancy_count"], 1)
        self.assertEqual(summary["needs_human_review_count"], 1)
        self.assertEqual(summary["review_required_count"], 2)
        self.assertEqual(
            summary["verification_outcome_counts"],
            {
                "VERIFIED": 1,
                "RECORD_FOUND": 0,
                "DISCREPANCY_FOUND": 1,
                "NEEDS_HUMAN_REVIEW": 1,
                "NO_MATCHING_RECORD": 1,
                "INPUT_ERROR": 0,
            },
        )

    def test_failed_summary_does_not_count_unprocessed_as_failures(self) -> None:
        records = (_record(source_row_number=1), _record(source_row_number=2))
        run = RunState(records, OrchestrationConfig())
        outcome = Orchestrator(OrchestrationConfig())._outcome(
            records[0],
            OutcomeStatus.NO_MATCH,
            "No matching record.",
            website_id=TEXAS_WEBSITE.website_id,
            website_authority=TEXAS_WEBSITE.authority,
            official_url=TEXAS_WEBSITE.approved_url,
            search_criteria=("license_number", "license_type"),
            source_visited=True,
            started=time.perf_counter(),
        )
        run.on_record(records[0], outcome)
        run.mark_failed("Synthetic run-level failure.")

        summary = run.snapshot()
        self.assertEqual(summary["status"], "FAILED")
        self.assertEqual(summary["record_count"], 2)
        self.assertEqual(summary["processed_count"], 1)
        self.assertEqual(summary["unprocessed_count"], 1)
        self.assertEqual(summary["successful_count"], 0)
        self.assertEqual(summary["discrepancy_count"], 0)
        self.assertEqual(summary["needs_human_review_count"], 0)
        self.assertEqual(
            summary["verification_outcome_counts"]["NO_MATCHING_RECORD"],
            1,
        )
        self.assertEqual(
            sum(summary["verification_outcome_counts"].values()),
            1,
        )


class _FakeSession:
    def __init__(self, fail: bool) -> None:
        self._fail = fail

    async def __aenter__(self):
        if self._fail:
            from backend.orchestration.contract import EngineTechnicalError

            raise EngineTechnicalError("open", "Simulated engine failure.", "simulated")
        return object()

    async def __aexit__(self, *_args) -> bool:
        return False


class _FakeEngine:
    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.calls = 0

    def open_session(self, _settings):
        self.calls += 1
        return _FakeSession(self.fail)


def _fake_website(workflow, *, valid: bool = True) -> WebsiteConfig:
    return WebsiteConfig(
        website_id="fake_board",
        host="fake.example",
        path="/license",
        approved_url="https://fake.example/license",
        preferred_engine="engine_a",
        compatible_engines=frozenset({"engine_a", "engine_b"}),
        engine_settings={"engine_a": object(), "engine_b": object()},
        workflow=workflow,
        extractor=lambda _text: SourceFields(),
        comparison_fields=frozenset({"license_number", "license_type"}),
        validate_record=(
            (lambda _record: ValidationResult())
            if valid
            else (
                lambda _record: ValidationResult(
                    issues=(
                        ValidationIssue(
                            "license_type",
                            "missing_license_type",
                            "License Type is required.",
                        ),
                    )
                )
            )
        ),
        authority="Fake Board",
        search_criteria=lambda _record: ("license_number", "license_type"),
    )


class AsyncOrchestrationFlowTests(unittest.IsolatedAsyncioTestCase):
    def _patches(self, website, engines, ordered):
        return (
            patch(
                "backend.orchestration.orchestrator.resolve_website_config",
                return_value=website,
            ),
            patch(
                "backend.orchestration.orchestrator.get_engine",
                side_effect=lambda name: engines.get(name),
            ),
            patch(
                "backend.orchestration.orchestrator.engine_names",
                return_value=set(engines),
            ),
            patch(
                "backend.orchestration.orchestrator.ordered_engines",
                return_value=[SimpleNamespace(name=name) for name in ordered],
            ),
        )

    async def test_invalid_input_never_calls_engine(self) -> None:
        website = _fake_website(None, valid=False)
        engines = {"engine_a": _FakeEngine("engine_a"), "engine_b": _FakeEngine("engine_b")}
        patches = self._patches(website, engines, ["engine_a", "engine_b"])
        get_engine_mock = Mock(side_effect=AssertionError("engine must not be called"))
        with patches[0], patch(
            "backend.orchestration.orchestrator.get_engine", get_engine_mock
        ), patches[2], patches[3]:
            outcome = await Orchestrator(OrchestrationConfig()).process_record(_record())
        self.assertEqual(outcome.verification_outcome, VerificationOutcomeCode.INPUT_ERROR)
        self.assertFalse(get_engine_mock.called)
        self.assertFalse(outcome.review_required)

    async def test_no_match_does_not_fall_back(self) -> None:
        async def workflow(*_args, **_kwargs):
            return WorkflowResult(
                OutcomeStatus.NO_MATCH,
                "No matching license record was found.",
                source_visited=True,
                source_retrieved_at="2026-12-12T00:00:00Z",
            )

        engine_a = _FakeEngine("engine_a")
        engine_b = _FakeEngine("engine_b")
        website = _fake_website(workflow)
        patches = self._patches(
            website,
            {"engine_a": engine_a, "engine_b": engine_b},
            ["engine_a", "engine_b"],
        )
        with patches[0], patches[1], patches[2], patches[3]:
            outcome = await Orchestrator(OrchestrationConfig()).process_record(_record())
        self.assertEqual(outcome.verification_outcome, VerificationOutcomeCode.NO_MATCHING_RECORD)
        self.assertFalse(outcome.review_required)
        self.assertTrue(outcome.source_evidence.visited)
        self.assertEqual(
            outcome.source_evidence.retrieved_at,
            "2026-12-12T00:00:00Z",
        )
        self.assertEqual(engine_a.calls, 1)
        self.assertEqual(engine_b.calls, 0)

    async def test_post_processing_failure_does_not_fall_back(self) -> None:
        async def workflow(*_args, **_kwargs):
            return WorkflowResult(
                OutcomeStatus.PDF_DOWNLOADED,
                "PDF downloaded.",
                pdf_path=Path("/tmp/evidence.pdf"),
                source_visited=True,
                source_retrieved_at="2026-12-12T00:00:00Z",
            )

        engine_a = _FakeEngine("engine_a")
        engine_b = _FakeEngine("engine_b")
        website = _fake_website(workflow)
        failed = _pp(
            status=PostProcessingStatus.PDF_EXTRACTION_FAILED,
            review_required=True,
        )
        patches = self._patches(
            website,
            {"engine_a": engine_a, "engine_b": engine_b},
            ["engine_a", "engine_b"],
        )
        with patches[0], patches[1], patches[2], patches[3], patch(
            "backend.orchestration.orchestrator.process_pdf",
            return_value=failed,
        ):
            outcome = await Orchestrator(OrchestrationConfig()).process_record(_record())
        self.assertEqual(
            outcome.verification_outcome,
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )
        self.assertTrue(outcome.review_required)
        self.assertTrue(outcome.source_evidence.visited)
        self.assertTrue(outcome.source_evidence.pdf_available)
        self.assertEqual(engine_a.calls, 1)
        self.assertEqual(engine_b.calls, 0)

    async def test_eligible_technical_failure_still_falls_back(self) -> None:
        async def workflow(*_args, **_kwargs):
            return WorkflowResult(
                OutcomeStatus.NO_MATCH,
                "No matching license record was found.",
                source_visited=True,
                source_retrieved_at="2026-12-12T00:00:00Z",
            )

        engine_a = _FakeEngine("engine_a", fail=True)
        engine_b = _FakeEngine("engine_b")
        website = _fake_website(workflow)
        patches = self._patches(
            website,
            {"engine_a": engine_a, "engine_b": engine_b},
            ["engine_a", "engine_b"],
        )
        with patches[0], patches[1], patches[2], patches[3]:
            outcome = await Orchestrator(OrchestrationConfig()).process_record(_record())
        self.assertEqual(outcome.status, OutcomeStatus.NO_MATCH)
        self.assertEqual(outcome.engine, "engine_b")
        self.assertEqual(engine_a.calls, 1)
        self.assertEqual(engine_b.calls, 1)

    async def test_forced_mode_does_not_fall_back(self) -> None:
        async def workflow(*_args, **_kwargs):
            return WorkflowResult(OutcomeStatus.NO_MATCH, "No match.")

        engine_a = _FakeEngine("engine_a", fail=True)
        engine_b = _FakeEngine("engine_b")
        website = _fake_website(workflow)
        patches = self._patches(
            website,
            {"engine_a": engine_a, "engine_b": engine_b},
            ["engine_a", "engine_b"],
        )
        with patches[0], patches[1], patches[2], patches[3]:
            outcome = await Orchestrator(
                OrchestrationConfig(force_engine="engine_a")
            ).process_record(_record())
        self.assertEqual(outcome.status, OutcomeStatus.TECHNICAL_FAILURE)
        self.assertEqual(
            outcome.verification_outcome,
            VerificationOutcomeCode.NEEDS_HUMAN_REVIEW,
        )
        self.assertEqual(engine_a.calls, 1)
        self.assertEqual(engine_b.calls, 0)


if __name__ == "__main__":
    unittest.main()
