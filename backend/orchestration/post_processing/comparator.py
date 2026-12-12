"""Field-level comparison between supplied input and extracted source data."""

from __future__ import annotations

from dataclasses import fields

from ..contract import (
    ComparisonOutcome,
    FieldComparison,
    SourceFields,
    VerificationRecord,
)
from .normalizer import canonical_name, normalize_date

_ROUTING_FIELDS = frozenset({"source_row_number", "website_url"})
_NAME_COMPARISON_FIELDS = frozenset({"full_name", "name_on_license"})


def compare_fields(
    record: VerificationRecord,
    source: SourceFields,
    supported_fields: frozenset[str],
    supplied_normalized: dict[str, str],
    source_normalized: dict[str, str],
) -> tuple[FieldComparison, ...]:
    """Compare only supplied verification fields supported by the website.

    Supported fields that were not supplied are returned as informational
    ``NOT_SUPPLIED`` entries. A supplied field that the website does not declare
    supported becomes ``MISSING_SOURCE`` with an explanatory note and review.
    """
    comparisons: list[FieldComparison] = []

    for field in fields(VerificationRecord):
        field_name = field.name
        if field_name in _ROUTING_FIELDS:
            continue

        supplied_original = getattr(record, field_name)
        source_original = getattr(source, field_name, "")
        supplied = supplied_normalized.get(field_name, "")
        extracted = source_normalized.get(field_name, "")

        if not supplied:
            if field_name in supported_fields:
                comparisons.append(
                    FieldComparison(
                        field=field_name,
                        supplied=supplied_original,
                        source=source_original,
                        outcome=ComparisonOutcome.NOT_SUPPLIED,
                        note="Input field was not supplied.",
                    )
                )
            continue

        if field_name not in supported_fields:
            comparisons.append(
                FieldComparison(
                    field=field_name,
                    supplied=supplied_original,
                    source=source_original,
                    outcome=ComparisonOutcome.MISSING_SOURCE,
                    note="The resolved website does not declare this comparison field.",
                )
            )
            continue

        if not extracted:
            comparisons.append(
                FieldComparison(
                    field=field_name,
                    supplied=supplied_original,
                    source=source_original,
                    outcome=ComparisonOutcome.MISSING_SOURCE,
                    note="Source report did not provide this field.",
                )
            )
            continue

        if field_name.endswith("_date"):
            try:
                supplied_date = normalize_date(supplied_original)
                source_date = normalize_date(source_original)
            except ValueError:
                comparisons.append(
                    FieldComparison(
                        field=field_name,
                        supplied=supplied_original,
                        source=source_original,
                        outcome=ComparisonOutcome.UNCERTAIN,
                        note="Date format could not be interpreted consistently.",
                    )
                )
                continue
            outcome = (
                ComparisonOutcome.MATCH
                if supplied_date == source_date
                else ComparisonOutcome.MISMATCH
            )
            comparisons.append(
                FieldComparison(
                    field=field_name,
                    supplied=supplied_original,
                    source=source_original,
                    outcome=outcome,
                )
            )
            continue

        if field_name in _NAME_COMPARISON_FIELDS:
            supplied_name = canonical_name(supplied_original)
            source_name = canonical_name(source_original)
            if supplied_name is None or source_name is None:
                comparisons.append(
                    FieldComparison(
                        field=field_name,
                        supplied=supplied_original,
                        source=source_original,
                        outcome=ComparisonOutcome.UNCERTAIN,
                        note="Name format could not be compared safely.",
                    )
                )
            elif supplied_name == source_name:
                comparisons.append(
                    FieldComparison(
                        field=field_name,
                        supplied=supplied_original,
                        source=source_original,
                        outcome=ComparisonOutcome.MATCH,
                    )
                )
            else:
                comparisons.append(
                    FieldComparison(
                        field=field_name,
                        supplied=supplied_original,
                        source=source_original,
                        outcome=ComparisonOutcome.UNCERTAIN,
                        note=(
                            "Name tokens do not match exactly; human review "
                            "required."
                        ),
                    )
                )
            continue

        outcome = (
            ComparisonOutcome.MATCH
            if supplied == extracted
            else ComparisonOutcome.MISMATCH
        )
        comparisons.append(
            FieldComparison(
                field=field_name,
                supplied=supplied_original,
                source=source_original,
                outcome=outcome,
            )
        )

    return tuple(comparisons)
