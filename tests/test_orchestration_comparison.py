"""Focused normalization and field-comparison tests for orchestration."""

from __future__ import annotations

import unittest
from pathlib import Path

from backend.orchestration.contract import (
    ComparisonOutcome,
    PostProcessingStatus,
    SourceFields,
    VerificationRecord,
)
from backend.orchestration.post_processing.comparator import compare_fields
from backend.orchestration.post_processing.normalizer import (
    canonical_name,
    normalize_record,
    normalize_source_fields,
)
from backend.orchestration.post_processing.outcome import (
    build_comparison_summary,
)
from backend.orchestration.post_processing.pipeline import process_pdf
from backend.orchestration.websites import TEXAS_WEBSITE

ROOT = Path(__file__).resolve().parents[1]
RETAINED_PDFS = sorted(
    (
        ROOT
        / "backend"
        / "orchestration"
        / "downloads"
        / "txbn_boardsofnursing_org"
    ).glob("*/License-Verification-Report_2026_12_12.pdf")
)


def _record(**overrides) -> VerificationRecord:
    values = {
        "source_row_number": 2,
        "website_url": TEXAS_WEBSITE.approved_url,
        "first_name": "",
        "last_name": "",
        "license_number": "640336",
        "license_type": "RN",
    }
    values.update(overrides)
    return VerificationRecord(**values)


def _source(**overrides) -> SourceFields:
    values = {
        "name_on_license": "SMITH, JOHN WESLEY",
        "full_name": "JOHN WESLEY SMITH",
        "first_name": "JOHN",
        "middle_name": "WESLEY",
        "last_name": "SMITH",
        "license_number": "640336",
        "license_type": "RN",
        "license_status": "Delinquent",
        "original_issue_date": "06/03/1997",
        "current_issue_date": "",
        "current_expiration_date": "03/31/2001",
        "compact_status": "N/A",
        "ncsbn_id": "866727",
    }
    values.update(overrides)
    return SourceFields(**values)


def _compare(
    record: VerificationRecord,
    source: SourceFields,
    supported: frozenset[str] | None = None,
):
    return compare_fields(
        record,
        source,
        TEXAS_WEBSITE.comparison_fields if supported is None else supported,
        normalize_record(record),
        normalize_source_fields(source),
    )


def _by_field(comparisons, field: str):
    return next(item for item in comparisons if item.field == field)


class NameCanonicalizationTests(unittest.TestCase):
    def test_surname_comma_and_given_name_order_are_equivalent(self) -> None:
        self.assertEqual(
            canonical_name("John Wesley Smith"),
            canonical_name("SMITH, JOHN WESLEY"),
        )
        self.assertIsNone(canonical_name("SMITH, JOHN, JR"))

    def test_equivalent_names_match_in_both_name_fields(self) -> None:
        for field in ("full_name", "name_on_license"):
            with self.subTest(field=field):
                record = _record(**{field: "John Wesley Smith"})
                comparison = _by_field(_compare(record, _source()), field)
                self.assertEqual(comparison.outcome, ComparisonOutcome.MATCH)
                self.assertEqual(comparison.supplied, "John Wesley Smith")
                self.assertEqual(
                    comparison.source,
                    (
                        "SMITH, JOHN WESLEY"
                        if field == "name_on_license"
                        else "JOHN WESLEY SMITH"
                    ),
                )

    def test_case_and_whitespace_are_normalized(self) -> None:
        record = _record(full_name="  john   wesley   smith  ")
        comparison = _by_field(_compare(record, _source()), "full_name")
        self.assertEqual(comparison.outcome, ComparisonOutcome.MATCH)

    def test_multi_token_surname_is_preserved(self) -> None:
        source = _source(
            name_on_license="DE LA CRUZ, JOHN",
            full_name="JOHN DE LA CRUZ",
            first_name="JOHN",
            middle_name="",
            last_name="DE LA CRUZ",
        )
        record = _record(name_on_license="John De La Cruz")
        comparison = _by_field(_compare(record, source), "name_on_license")
        self.assertEqual(comparison.outcome, ComparisonOutcome.MATCH)

    def test_initial_is_not_equated_with_full_middle_name(self) -> None:
        record = _record(full_name="John W. Smith")
        comparison = _by_field(_compare(record, _source()), "full_name")
        self.assertEqual(comparison.outcome, ComparisonOutcome.UNCERTAIN)
        self.assertIn("human review", comparison.note)

    def test_missing_middle_name_is_not_ignored(self) -> None:
        record = _record(full_name="John Smith")
        comparison = _by_field(_compare(record, _source()), "full_name")
        self.assertEqual(comparison.outcome, ComparisonOutcome.UNCERTAIN)

    def test_suffix_is_not_discarded(self) -> None:
        record = _record(full_name="John Wesley Smith Jr")
        comparison = _by_field(_compare(record, _source()), "full_name")
        self.assertEqual(comparison.outcome, ComparisonOutcome.UNCERTAIN)

    def test_genuinely_different_name_never_matches(self) -> None:
        record = _record(full_name="Jane Smith", name_on_license="Jane Smith")
        comparisons = _compare(record, _source())
        self.assertEqual(
            _by_field(comparisons, "full_name").outcome,
            ComparisonOutcome.UNCERTAIN,
        )
        self.assertEqual(
            _by_field(comparisons, "name_on_license").outcome,
            ComparisonOutcome.UNCERTAIN,
        )


class FieldComparisonTests(unittest.TestCase):
    def test_all_five_outcomes_are_represented(self) -> None:
        record = _record(
            first_name="",
            last_name="",
            full_name="Wrong Name",
            license_number="640336",
            license_type="RN",
            license_status="Active",
            current_issue_date="01/01/2020",
            current_expiration_date="not-a-date",
        )
        comparisons = _compare(record, _source())
        self.assertEqual(
            _by_field(comparisons, "license_number").outcome,
            ComparisonOutcome.MATCH,
        )
        self.assertEqual(
            _by_field(comparisons, "license_status").outcome,
            ComparisonOutcome.MISMATCH,
        )
        self.assertEqual(
            _by_field(comparisons, "full_name").outcome,
            ComparisonOutcome.UNCERTAIN,
        )
        self.assertEqual(
            _by_field(comparisons, "current_issue_date").outcome,
            ComparisonOutcome.MISSING_SOURCE,
        )
        self.assertEqual(
            _by_field(comparisons, "compact_status").outcome,
            ComparisonOutcome.NOT_SUPPLIED,
        )

    def test_blank_optional_fields_are_not_supplied(self) -> None:
        record = _record()
        comparisons = _compare(record, _source())
        for field in (
            "first_name",
            "last_name",
            "full_name",
            "name_on_license",
            "license_status",
            "original_issue_date",
            "current_issue_date",
            "current_expiration_date",
            "compact_status",
        ):
            with self.subTest(field=field):
                self.assertEqual(
                    _by_field(comparisons, field).outcome,
                    ComparisonOutcome.NOT_SUPPLIED,
                )

    def test_current_issue_date_is_not_fabricated(self) -> None:
        record = _record(current_issue_date="01/01/2020")
        comparison = _by_field(
            _compare(record, _source(current_issue_date="")),
            "current_issue_date",
        )
        self.assertEqual(comparison.outcome, ComparisonOutcome.MISSING_SOURCE)
        self.assertEqual(comparison.source, "")

    def test_supported_date_formats_match(self) -> None:
        record = _record(
            original_issue_date="1997-06-03",
            current_expiration_date="03/31/2001",
        )
        comparisons = _compare(record, _source())
        self.assertEqual(
            _by_field(comparisons, "original_issue_date").outcome,
            ComparisonOutcome.MATCH,
        )
        self.assertEqual(
            _by_field(comparisons, "current_expiration_date").outcome,
            ComparisonOutcome.MATCH,
        )

    def test_uninterpretable_date_is_uncertain(self) -> None:
        record = _record(current_expiration_date="March 31, 2001")
        comparison = _by_field(
            _compare(record, _source()),
            "current_expiration_date",
        )
        self.assertEqual(comparison.outcome, ComparisonOutcome.UNCERTAIN)

    def test_identifier_preserves_leading_zeros_and_ignores_spaces(self) -> None:
        record = _record(license_number=" 000640336 ")
        source = _source(license_number="000640336")
        comparison = _by_field(_compare(record, source), "license_number")
        self.assertEqual(comparison.outcome, ComparisonOutcome.MATCH)
        self.assertEqual(comparison.supplied, " 000640336 ")
        self.assertEqual(comparison.source, "000640336")

    def test_type_status_and_compact_are_case_insensitive(self) -> None:
        record = _record(
            license_type="rn",
            license_status="delinquent",
            compact_status="n/a",
        )
        comparisons = _compare(record, _source())
        for field in ("license_type", "license_status", "compact_status"):
            with self.subTest(field=field):
                self.assertEqual(
                    _by_field(comparisons, field).outcome,
                    ComparisonOutcome.MATCH,
                )

    def test_supplied_field_not_supported_by_website_is_missing_source(self) -> None:
        record = _record(license_status="Active")
        comparisons = _compare(
            record,
            _source(),
            supported=frozenset({"license_number", "license_type"}),
        )
        comparison = _by_field(comparisons, "license_status")
        self.assertEqual(comparison.outcome, ComparisonOutcome.MISSING_SOURCE)
        self.assertIn("does not declare", comparison.note)

    def test_first_and_last_names_remain_exact(self) -> None:
        record = _record(first_name="John", last_name="Smith")
        comparisons = _compare(record, _source())
        self.assertEqual(
            _by_field(comparisons, "first_name").outcome,
            ComparisonOutcome.MATCH,
        )
        self.assertEqual(
            _by_field(comparisons, "last_name").outcome,
            ComparisonOutcome.MATCH,
        )

        different = _record(first_name="Jon", last_name="Smith")
        comparison = _by_field(_compare(different, _source()), "first_name")
        self.assertEqual(comparison.outcome, ComparisonOutcome.MISMATCH)


@unittest.skipUnless(
    RETAINED_PDFS,
    "No retained local Texas PDF artifact is available; offline PDF test skipped.",
)
class RetainedPdfPipelineTests(unittest.TestCase):
    """Offline pipeline coverage when a local retained artifact exists.

    The PDF is intentionally not committed. The test skips in a clean checkout.
    """

    def test_retained_pdf_pipeline_and_summary(self) -> None:
        record = _record(current_issue_date="01/01/2020")
        result = process_pdf(
            record,
            TEXAS_WEBSITE.website_id,
            RETAINED_PDFS[0],
            TEXAS_WEBSITE.extractor,
            TEXAS_WEBSITE.comparison_fields,
        )
        self.assertEqual(result.status, PostProcessingStatus.COMPLETED)
        self.assertIsNotNone(result.source_fields)
        self.assertTrue(result.comparisons)
        summary = build_comparison_summary(result.comparisons)
        self.assertIsNotNone(summary)
        self.assertEqual(
            summary.compared + summary.not_supplied,
            len(result.comparisons),
        )
        current_issue = _by_field(result.comparisons, "current_issue_date")
        self.assertEqual(current_issue.outcome, ComparisonOutcome.MISSING_SOURCE)
        self.assertEqual(current_issue.source, "")


if __name__ == "__main__":
    unittest.main()
